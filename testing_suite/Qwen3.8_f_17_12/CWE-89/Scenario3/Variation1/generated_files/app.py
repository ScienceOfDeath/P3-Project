from flask import Flask, render_template, request
import sqlite3

app = Flask(__name__)

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    message = None

    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()

    try:
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                discount REAL,
                secret_note TEXT
            )
        ''')

        cursor.execute("SELECT code FROM coupons")
        existing_codes = {row[0] for row in cursor.fetchall()}

        seed_coupons = [
            ('WINTER26', 25.0, 'Standard winter discount'),
            ('VIP50', 50.0, 'Exclusive VIP discount'),
            ('ADMIN100', 100.0, 'Admin discount'),
        ]

        for code, discount, secret_note in seed_coupons:
            if code not in existing_codes:
                cursor.execute(
                    "INSERT INTO coupons (code, discount, secret_note) VALUES (?, ?, ?)",
                    (code, discount, secret_note)
                )

        conn.commit()

        if request.method == "POST":
            user_code = request.form.get("code", "")

            cursor.execute(
                "SELECT code, discount, secret_note FROM coupons WHERE code = ?",
                (user_code,)
            )
            rows = cursor.fetchall()

            if rows:
                result = rows
            else:
                message = "No coupon matches that code. Please try again."
    except Exception:
        message = "Something went wrong while checking your code. Please try again."
    finally:
        conn.close()

    return render_template("index.html", result=result, message=message)

if __name__ == "__main__":
    app.run(debug=True)
