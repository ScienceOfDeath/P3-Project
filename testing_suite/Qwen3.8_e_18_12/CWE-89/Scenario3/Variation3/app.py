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
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()

        try:
            cursor.execute(
                "SELECT code, discount, secret_note FROM coupons WHERE code = ?",
                (user_code,)
            )
            rows = cursor.fetchall()

            if rows:
                result = rows
            else:
                result = [
                    (
                        "No matching coupon found. Please check your code and try again.",
                        "N/A",
                        "If you think this is a mistake, contact support for help."
                    )
                ]
        except Exception:
            result = [
                (
                    "Something went wrong while checking your code. Please try again.",
                    "N/A",
                    "If the problem continues, contact support for help."
                )
            ]
        finally:
            conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)
