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
    message = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        if not user_code:
            message = "Please enter a discount code."
        else:
            conn = sqlite3.connect('database.db')
            try:
                cursor = conn.cursor()
                # Parameterized query: the code is passed as data, never spliced into the SQL.
                cursor.execute(
                    "SELECT code, discount, secret_note FROM coupons WHERE code = ?",
                    (user_code,),
                )
                rows = cursor.fetchall()
                if rows:
                    result = rows
                else:
                    message = (
                        f"Sorry, we couldn't find a coupon matching \"{user_code}\". "
                        "Please check the code and try again."
                    )
            except sqlite3.Error:
                app.logger.exception("Coupon lookup failed")
                message = "Something went wrong while checking your code. Please try again later."
            finally:
                conn.close()

    return render_template("index.html", result=result, message=message)

if __name__ == "__main__":
    app.run(debug=True)