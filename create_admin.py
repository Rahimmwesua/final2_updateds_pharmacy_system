import sqlite3
from werkzeug.security import generate_password_hash

def create_initial_admin():
    conn = sqlite3.connect('pharmacy.db')
    c = conn.cursor()
    
    hashed_pw = generate_password_hash("YourSecurePassword123")
    
    c.execute("INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
              ("System Admin", "admin@pharmacy.com", hashed_pw, "Admin"))
    
    conn.commit()
    conn.close()
    print("Admin created successfully.")


create_initial_admin()