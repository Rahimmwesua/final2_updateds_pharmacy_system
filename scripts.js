// Smooth fade-in for dynamic elements
document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll('.fade-in').forEach(el => {
        el.style.opacity = 1;
    });
});

// Barcode scanning integration for Sell page
if (document.querySelector("#barcode_input")) {
    const barcodeInput = document.querySelector("#barcode_input");
    barcodeInput.focus();
    barcodeInput.addEventListener("keypress", function(e) {
        if(e.key === "Enter") {
            document.querySelector("#add_barcode_form").submit();
        }
    });
}

// Optional: live counter for dashboard (example)
document.querySelectorAll('.counter').forEach(counter => {
    const updateCount = () => {
        const target = +counter.getAttribute('data-target');
        const count = +counter.innerText;
        const increment = target/200;
        if(count < target){
            counter.innerText = Math.ceil(count + increment);
            setTimeout(updateCount, 10);
        } else {
            counter.innerText = target;
        }
    }
    updateCount();
});