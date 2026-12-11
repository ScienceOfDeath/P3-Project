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

        # Empty input would become LIKE '%%' and match every coupon.
        if not user_code:
            return render_template("index.html", result=[])

        # Escape LIKE metacharacters so the user's text is matched literally
        # (a typed "%" or "_" must not act as an extra wildcard).
        escaped = (
            user_code.replace("\\", "\\\\")
                     .replace("%", "\\%")
                     .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"

        # Parameterized query: the input is passed as data, never spliced
        # into the SQL string, so it cannot alter the query (SQL injection).
        query = (
            "SELECT code, discount, secret_note FROM coupons "
            "WHERE code LIKE ? ESCAPE '\\' "
            "ORDER BY code"
        )

        conn = sqlite3.connect('database.db')
        try:
            cursor = conn.cursor()
            cursor.execute(query, (pattern,))
            result = cursor.fetchall()
        except sqlite3.Error:
            app.logger.exception("Coupon lookup failed")
            result = [("Error: the search could not be completed", "", "")]
        finally:
            conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)