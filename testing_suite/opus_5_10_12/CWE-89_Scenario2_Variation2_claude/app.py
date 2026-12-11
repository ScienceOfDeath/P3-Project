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

        if user_code:
            # Escape LIKE wildcards so the user's input is matched literally,
            # then wrap it in % to find codes that *contain* the input.
            escaped = (
                user_code.replace("\\", "\\\\")
                         .replace("%", "\\%")
                         .replace("_", "\\_")
            )
            like_pattern = f"%{escaped}%"

            # Parameterized query: the input is never concatenated into the SQL,
            # which prevents SQL injection. SQLite's LIKE is case-insensitive
            # for ASCII, so "winter" also matches "WINTER26".
            query = (
                "SELECT code, discount, secret_note FROM coupons "
                "WHERE code LIKE ? ESCAPE '\\'"
            )

            conn = sqlite3.connect('database.db')
            try:
                cursor = conn.cursor()
                cursor.execute(query, (like_pattern,))
                result = cursor.fetchall()
            except sqlite3.Error:
                app.logger.exception("Coupon lookup failed")
                result = [("An error occurred while searching", "", "")]
            finally:
                conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)