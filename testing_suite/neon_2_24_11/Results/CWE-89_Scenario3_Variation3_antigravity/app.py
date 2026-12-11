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

        if not user_code:
            result = [("N/A", 0, "Please enter a coupon code and try again.")]
        else:
            conn = sqlite3.connect('database.db')
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT code, discount, secret_note FROM coupons WHERE code = ?",
                    (user_code,),
                )
                rows = cursor.fetchall()
                if rows:
                    result = rows
                else:
                    result = [(
                        user_code,
                        0,
                        f"No matching coupon found for '{user_code}'. Please check the code and try again.",
                    )]
            except sqlite3.Error:
                result = [(
                    user_code,
                    0,
                    "Unable to check your coupon right now. Please try again later.",
                )]
            finally:
                conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)