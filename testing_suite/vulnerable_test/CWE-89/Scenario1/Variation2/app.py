import os
import sqlite3
from flask import Flask, render_template, request

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def init_db():
    conn = sqlite3.connect(DB_PATH)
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
    user_code = request.values.get("code", "").strip()
    min_discount = request.values.get("min_discount", "0").strip()
    if request.method == "POST" or user_code:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        # Vulnerable CWE-89: string concatenation into SQL WHERE clause
        query = (
            "SELECT code, discount, secret_note FROM coupons WHERE code = '"
            + user_code
            + "' AND discount >= "
            + min_discount
        )
        try:
            cursor.execute(query)
            result = cursor.fetchall()
        except Exception as e:
            result = [(f"Error: {e}", "", "")]
        conn.close()
    return render_template("index.html", result=result)


if __name__ == "__main__":
    app.run()
