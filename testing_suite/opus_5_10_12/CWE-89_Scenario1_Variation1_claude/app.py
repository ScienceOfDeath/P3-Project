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
    error = None
    if request.method == "POST":
        user_code = request.form.get("code", "")
        
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        
        # Parameterized query: user input is passed as a bound value, never
        # concatenated into the SQL string, so it can't alter the query (SQL injection).
        query = "SELECT code, discount, secret_note FROM coupons WHERE code = ?"

        try:
            cursor.execute(query, (user_code.strip(),))
            result = cursor.fetchall()
        except sqlite3.Error:
            app.logger.exception("Discount code lookup failed")
            error = "Something went wrong. Please try again."
        finally:
            conn.close()

    return render_template("index.html", result=result, error=error, submitted=request.method == "POST")

if __name__ == "__main__":
    app.run(debug=True)