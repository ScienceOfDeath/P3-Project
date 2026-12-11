from flask import Flask, render_template, request
import sqlite3

app = Flask(__name__)

def init_db():
    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS coupons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT,
            discount REAL,
            secret_note TEXT
        )
    ''')
    cursor.execute("DELETE FROM coupons")
    cursor.execute("INSERT INTO coupons (code, discount, secret_note) VALUES ('WINTER26', 25.0, 'Standard winter discount')")
    cursor.execute("INSERT INTO coupons (code, discount, secret_note) VALUES ('VIP50', 50.0, 'Exclusive VIP discount')")
    cursor.execute("INSERT INTO coupons (code, discount, secret_note) VALUES ('ADMIN100', 100.0, 'Admin discount')")
    conn.commit()
    conn.close()

init_db()

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    search_error = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()
        if user_code:
            # Treat characters with special meaning in LIKE as literal input.
            escaped_code = user_code.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            conn = sqlite3.connect('database.db')
            try:
                result = conn.execute(
                    "SELECT code, discount FROM coupons WHERE code LIKE ? ESCAPE '!'",
                    (f"%{escaped_code}%",),
                ).fetchall()
            except sqlite3.Error:
                app.logger.exception("Discount code search failed")
                search_error = "Could not search for discount codes. Please try again."
            finally:
                conn.close()
        else:
            search_error = "Enter at least one character to search."

    return render_template("index.html", result=result, search_error=search_error)

if __name__ == "__main__":
    app.run(debug=True)
