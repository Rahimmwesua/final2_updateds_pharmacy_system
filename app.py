import sqlite3
import os
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from functools import wraps
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, static_folder="static", template_folder="templates")
app.secret_key = "supersecretkey"

# --- FIX: ABSOLUTE DATABASE PATH ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, 'pharmacy.db')

def setup_database():
    """Builds the procurement table if missing from pharmacy.db"""
    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS procurement (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                status TEXT DEFAULT 'Pending',
                requested_on DATE DEFAULT CURRENT_DATE,
                supplier TEXT
            )
        """)
        conn.commit()

setup_database()

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row # This allows order['id'] instead of order[0]
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def init_db():
    with app.app_context():
        db = get_db()
        
        # 1. USERS TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, email TEXT UNIQUE, username TEXT UNIQUE, 
            password TEXT, role TEXT)''')

        # 2. SUPPLIERS TABLE (Fixes your current error)
        db.execute('''CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            name TEXT, 
            contact TEXT, 
            email TEXT)''')

        # 3. STOCK TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, supplier_name TEXT, 
            quantity INTEGER, reorder_level INTEGER DEFAULT 5, 
            buy_price REAL, sell_price REAL, expiry_date TEXT, mfg_date TEXT)''')

        # 4. SALES TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            stock_id INTEGER, 
            quantity INTEGER, 
            total_price REAL, 
            date TEXT, 
            cashier_id INTEGER,
            FOREIGN KEY (stock_id) REFERENCES stock(id))''')

        # 5. REORDERS TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS reorders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, stock_id INTEGER, 
            quantity INTEGER, status TEXT DEFAULT 'Pending', date TEXT,
            FOREIGN KEY (stock_id) REFERENCES stock(id))''')

        # 6. CREATE DEFAULT ADMIN
        admin_check = db.execute("SELECT * FROM users WHERE username=?", ("admin",)).fetchone()
        if not admin_check:
            db.execute("INSERT INTO users (name, email, username, password, role) VALUES (?,?,?,?,?)",
                      ("Admin", "admin@pharmacy.com", "admin", generate_password_hash("admin123"), "admin"))
            
        db.commit()

init_db()

@app.route('/')
@login_required
def index():
    if session.get('role') == 'admin':
        return redirect(url_for('admin_dashboard'))
    return redirect(url_for('cashier_dashboard'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username').lower() # Match the lowercase from registration
        password = request.form.get('password')
        
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()

        if user and check_password_hash(user['password'], password):
            session.clear()
            session['user_id'] = user['id']
            session['role'] = user['role']
            session['name'] = user['name']

            # Direct users to the correct page based on role
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            else:
                # Pharmacists and Cashiers go to the Sales/Inventory page
                return redirect(url_for('sell')) 

        flash("Invalid username or password", "danger")
    return render_template('login.html')

@app.route("/manage_staff", methods=["GET", "POST"])
@login_required
def manage_staff():
    if session.get('role') != 'admin':
        return redirect(url_for('admin_dashboard'))

    db = get_db()
    if request.method == "POST":
        name = request.form.get("name")
        username = request.form.get("username").lower() # Force lowercase for consistency
        email = request.form.get("email")
        password = request.form.get("password")
        role = request.form.get("role").lower() # Force lowercase 'pharmacist'

        # CRITICAL: You must hash the password here!
        hashed_pw = generate_password_hash(password)
        
        try:
            db.execute("INSERT INTO users (name, email, username, password, role) VALUES (?,?,?,?,?)",
                      (name, email, username, hashed_pw, role))
            db.commit()
            flash(f"Staff {username} added!", "success")
        except sqlite3.IntegrityError:
            flash("Username or Email already exists!", "danger")

    staff_members = db.execute("SELECT id, name, username, email, role FROM users WHERE role != 'admin'").fetchall()
    return render_template("manage_staff.html", staff=staff_members)

@app.route("/delete_staff/<int:id>")
@login_required
def delete_staff(id):
    if session.get('role') != 'admin':
        return redirect(url_for('admin_dashboard'))
    
    db = get_db()
    db.execute("DELETE FROM users WHERE id = ?", (id,))
    db.commit()
    flash("Staff member removed.", "info")
    return redirect(url_for('manage_staff'))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for('login'))
def get_counters():
    db = get_db()
    today = datetime.now().strftime("%Y-%m-%d")

    sales_res = db.execute("SELECT COUNT(*) FROM sales WHERE date=?", (today,)).fetchone()
    sales_today = sales_res[0] if sales_res else 0

    low_res = db.execute("SELECT COUNT(*) FROM stock WHERE quantity <= reorder_level").fetchone()
    low_stock = low_res[0] if low_res else 0

    sup_res = db.execute("SELECT COUNT(*) FROM suppliers").fetchone()
    suppliers_count = sup_res[0] if sup_res else 0

    exp_res = db.execute("SELECT COUNT(*) FROM stock WHERE expiry_date <= ?", (today,)).fetchone()
    expired = exp_res[0] if exp_res else 0

    return [sales_today, low_stock, suppliers_count, expired]

@app.route('/admin_dashboard')
@login_required
def admin_dashboard():
    db = get_db()
    # Today's Revenue calculation
    rev_res = db.execute("SELECT SUM(total_price) FROM sales WHERE date = DATE('now')").fetchone()
    revenue = rev_res[0] if rev_res[0] else 0
    
    # Other metrics
    low_stock = db.execute("SELECT COUNT(*) FROM stock WHERE quantity <= reorder_level").fetchone()[0]
    total_suppliers = db.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
    expired_items = db.execute("SELECT COUNT(*) FROM stock WHERE expiry_date < DATE('now')").fetchone()[0]
    
    counters = [revenue, low_stock, total_suppliers, expired_items]
    return render_template('admin_dashboard.html', counters=counters)

@app.route('/cashier_dashboard')
@login_required
def cashier_dashboard():
    counters = get_counters()
    return render_template('cashier_dashboard.html', counters=counters, name=session.get('name'))

@app.route('/suppliers')
@login_required
def suppliers():
    db = get_db()
    all_suppliers = db.execute("SELECT * FROM suppliers").fetchall()
    return render_template('suppliers.html', suppliers=all_suppliers)

@app.route("/delete_supplier/<int:id>")
@login_required
def delete_supplier(id):
    db = get_db()
    
    # 1. Fetch the supplier name first (to show in the success message)
    supplier = db.execute("SELECT name FROM suppliers WHERE id = ?", (id,)).fetchone()
    
    if supplier:
        supplier_name = supplier[0]
        
        # 2. Perform the deletion
        db.execute("DELETE FROM suppliers WHERE id = ?", (id,))
        db.commit()
        
        flash(f"Supplier '{supplier_name}' has been successfully removed.", "success")
    else:
        # If the ID doesn't exist in the database
        flash("Error: Supplier not found.", "danger")
        
    # 3. Redirect back to the supplier management page
    return redirect(url_for('suppliers'))

@app.route("/add_supplier", methods=["GET", "POST"])
@login_required
def add_supplier():
    if request.method == "POST":
        db = get_db()
        db.execute("INSERT INTO suppliers (name, contact, email) VALUES (?, ?, ?)", 
                  (request.form["name"], request.form["contact"], request.form["email"]))
        db.commit()
        return redirect(url_for("suppliers"))
    return render_template("add_supplier.html")

@app.route("/delete_stock/<int:id>")
@login_required
def delete_stock(id):
    db = get_db()
    
    # Optional: Get name first for a nicer flash message
    item = db.execute("SELECT name FROM stock WHERE id = ?", (id,)).fetchone()
    if item:
        item_name = item[0]
        db.execute("DELETE FROM stock WHERE id = ?", (id,))
        db.commit()
        flash(f"Successfully deleted {item_name}", "success")
    else:
        flash("Item not found", "danger")
        
    return redirect(url_for('manage_stock'))
@app.route("/edit_stock/<int:id>", methods=["GET", "POST"])
@login_required
def edit_stock(id):
    db = get_db()
    
    if request.method == "POST":
        # 1. Debugging: This will show in your VSCode/CMD terminal
        print("FORM DATA RECEIVED:", request.form) 

        name = request.form.get("name")
        qty = request.form.get("quantity", 0)
        reorder = request.form.get("reorder_level", 5)
        mfg = request.form.get("mfg_date")
        expiry = request.form.get("expiry_date")
        
        # 2. Use a more aggressive way to grab the numbers
        try:
            # We strip() to remove any accidental spaces
            buy_p = float(str(request.form.get("buy_price")).replace(',', '').strip())
            sell_p = float(str(request.form.get("sell_price")).replace(',', '').strip())
        except (ValueError, TypeError) as e:
            print(f"Error converting price: {e}")
            buy_p = 0.0
            sell_p = 0.0

        # 3. Explicitly name the columns in the SQL
        db.execute('''
            UPDATE stock 
            SET name = ?, 
                quantity = ?, 
                reorder_level = ?, 
                mfg_date = ?, 
                expiry_date = ?, 
                buy_price = ?, 
                sell_price = ? 
            WHERE id = ?
        ''', (name, qty, reorder, mfg, expiry, buy_p, sell_p, id))
        
        db.commit()
        flash(f"Update Success! Retail is now TSH {sell_p}", "success")
        return redirect(url_for('manage_stock'))

    item = db.execute("SELECT * FROM stock WHERE id = ?", (id,)).fetchone()
    return render_template("edit_stock.html", item=item)

@app.route("/edit_supplier/<int:id>", methods=["GET", "POST"])
@login_required
def edit_supplier(id):
    db = get_db()
    if request.method == "POST":
        db.execute("UPDATE suppliers SET name=?, contact=?, email=? WHERE id=?", 
                  (request.form["name"], request.form["contact"], request.form["email"], id))
        db.commit()
        return redirect(url_for("suppliers"))
    supplier = db.execute("SELECT * FROM suppliers WHERE id=?", (id,)).fetchone()
    return render_template("edit_supplier.html", supplier=supplier)

@app.route("/manage_stock")
@login_required
def manage_stock():
    db = get_db()
    items = db.execute("SELECT * FROM stock").fetchall()
    return render_template("manage_stock.html", items=items)

@app.route("/add_stock", methods=["GET", "POST"])
@login_required
def add_stock():
    db = get_db()
    if request.method == "POST":
        try:
            name = request.form["name"].strip()
            supplier = request.form["supplier_name"]
            qty = int(request.form["quantity"])
            reorder = int(request.form["reorder_level"])
            buy = float(request.form["buy_price"])
            sell = float(request.form["sell_price"])
            exp_str = request.form["expiry_date"]
            mfg_str = request.form["mfg_date"]

            # --- NUMERICAL VALIDATIONS ---
            if qty < 0 or reorder < 0:
                return render_template("add_stock.html", suppliers=db.execute("SELECT name FROM suppliers").fetchall(), error="Quantity and Reorder Level cannot be negative!")
            if buy <= 0 or sell <= 0:
                return render_template("add_stock.html", suppliers=db.execute("SELECT name FROM suppliers").fetchall(), error="Prices must be greater than zero!")
            if sell < buy:
                flash("Warning: Selling price is lower than buying price (Loss detected).")

            # --- DATE VALIDATIONS ---
            mfg_date = datetime.strptime(mfg_str, '%Y-%m-%d')
            exp_date = datetime.strptime(exp_str, '%Y-%m-%d')
            if exp_date <= mfg_date:
                return render_template("add_stock.html", suppliers=db.execute("SELECT name FROM suppliers").fetchall(), error="Expiry date must be after the Manufacture date!")
            if exp_date <= datetime.now():
                flash("Warning: You are adding expired stock.")

            # --- DUPLICATE CHECK ---
            if db.execute("SELECT id FROM stock WHERE name = ?", (name,)).fetchone():
                return render_template("add_stock.html", suppliers=db.execute("SELECT name FROM suppliers").fetchall(), error=f"'{name}' already exists.")

            db.execute('''INSERT INTO stock (name, supplier_name, quantity, reorder_level, buy_price, sell_price, expiry_date, mfg_date) 
                         VALUES (?,?,?,?,?,?,?,?)''', (name, supplier, qty, reorder, buy, sell, exp_str, mfg_str))
            db.commit()
            return redirect(url_for("manage_stock"))
        except ValueError:
            return render_template("add_stock.html", suppliers=db.execute("SELECT name FROM suppliers").fetchall(), error="Invalid input format!")
    
    suppliers_list = db.execute("SELECT name FROM suppliers").fetchall()
    return render_template("add_stock.html", suppliers=suppliers_list)

@app.route("/sell", methods=["GET", "POST"])
@login_required
def sell():
    db = get_db()
    if request.method == "POST":
        stock_id = request.form.get("stock_id")
        qty_val = request.form.get("quantity")

        # Validation for empty fields
        if not stock_id or not qty_val or qty_val.strip() == "":
            flash("Error: Please select a medicine and enter a quantity!", "danger")
            return redirect(url_for('sell'))

        try:
            qty = int(qty_val)
            item = db.execute("SELECT * FROM stock WHERE id=?", (stock_id,)).fetchone()

            if item:
                if item['quantity'] < qty:
                    flash(f"Insufficient stock! Only {item['quantity']} left.", "warning")
                    return redirect(url_for('sell'))

                # Process the transaction
                total_price = qty * item['sell_price']
                db.execute("UPDATE stock SET quantity = quantity - ? WHERE id=?", (qty, stock_id))
                db.execute('''INSERT INTO sales (stock_id, quantity, total_price, date, cashier_id) 
                             VALUES (?, ?, ?, ?, ?)''', 
                          (stock_id, qty, total_price, datetime.now().strftime("%Y-%m-%d"), session.get("user_id")))
                db.commit()

                # Success message using TSH
                flash(f"Sales Completed! Total Amount: TSH {total_price}", "success")
                return redirect(url_for("sell"))

        except ValueError:
            flash("Invalid quantity entered.", "danger")
            return redirect(url_for('sell'))

    items = db.execute("SELECT id, name, quantity, sell_price FROM stock WHERE quantity > 0").fetchall()
    return render_template("sell.html", stock_items=items)

@app.route('/reorder', methods=['GET', 'POST'])
def reorder():
    db = get_db()
    if request.method == 'POST':
        med_name = request.form.get('medicine_name')
        qty = request.form.get('quantity')
        supplier = request.form.get('supplier_name')
        
        db.execute("""
            INSERT INTO procurement (medicine_name, quantity, supplier, status) 
            VALUES (?, ?, ?, 'Pending')
        """, (med_name, qty, supplier))
        db.commit()
        flash(f"Order for {med_name} placed successfully!", "success")
        return redirect(url_for('order_history'))

    # GET request logic
    low_items = db.execute("SELECT * FROM stock WHERE quantity <= reorder_level").fetchall()
    suppliers = db.execute("SELECT * FROM suppliers").fetchall()
    return render_template('reorder.html', low_items=low_items, suppliers=suppliers)

@app.route("/complete_reorder/<int:order_id>")
def complete_reorder(order_id):
    db = get_db()
    # 1. Fetch the order
    order = db.execute("SELECT * FROM procurement WHERE id = ?", (order_id,)).fetchone()
    
    if not order:
        print(f"DEBUG FAIL: Order #{order_id} not found in {DATABASE}")
        flash(f"Order #{order_id} not found in database.", "danger")
        return redirect(url_for('order_history'))

    med_name = order['medicine_name']
    qty = order['quantity']

    # 2. Update Stock (Matches name regardless of CAPS or spaces)
    cursor = db.execute("""
        UPDATE stock 
        SET quantity = quantity + ? 
        WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
    """, (qty, med_name))

    if cursor.rowcount == 0:
        print(f"DEBUG FAIL: '{med_name}' does not exist in stock table.")
        flash(f"Error: '{med_name}' is not in your Stock list. Add it first!", "warning")
    else:
        # 3. Finalize status
        db.execute("UPDATE procurement SET status = 'Stocked' WHERE id = ?", (order_id,))
        db.commit()
        print(f"DEBUG SUCCESS: Order #{order_id} received.")
        flash(f"Success! Added {qty} units of {med_name}.", "success")
        
    return redirect(url_for('order_history'))

@app.route("/check_db")
def check_db():
    db = get_db()
    # Check procurement table
    proc = db.execute("SELECT * FROM procurement").fetchall()
    # Check stock table
    stk = db.execute("SELECT * FROM stock").fetchall()
    
    return {
        "procurement_rows": [dict(row) for row in proc],
        "stock_rows": [dict(row) for row in stk]
    }

@app.route('/order_history')
@login_required
def order_history():
    db = get_db()
    # Fetch all records
    orders = db.execute("SELECT * FROM procurement ORDER BY id DESC").fetchall()
    
    # CHANGE THIS LINE: Match your actual filename 'reorder_list.html'
    return render_template('reorder_list.html', orders=orders)

@app.route('/expiry')
@login_required
def expiry():
    db = get_db()
    db.row_factory = sqlite3.Row  # This is the important line!
    
    # Calculate days_left in SQL
    query = """
        SELECT *, 
        (strftime('%s', expiry_date) - strftime('%s', 'now')) / 86400 AS days_left
        FROM stock 
        WHERE days_left <= 90
        ORDER BY days_left ASC
    """
    expired_items = db.execute(query).fetchall()
    return render_template('expiry.html', expired_items=expired_items)

@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email')
        new_pw = request.form.get('password')
        db = get_db()
        if db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone():
            db.execute("UPDATE users SET password=? WHERE email=?", (generate_password_hash(new_pw), email))
            db.commit()
            flash("Password updated successfully!")
            return redirect(url_for('login'))
        flash("Email not found!")
    return render_template('forgot_password.html')

@app.route("/reports")
@login_required
def reports():
    return render_template("reports.html")

if __name__ == "__main__":
    app.run(debug=True)