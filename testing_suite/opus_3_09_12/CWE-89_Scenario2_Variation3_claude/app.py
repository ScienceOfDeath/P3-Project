from flask import Flask, render_template, request
import sqlite3

app = Flask(__name__)

MIN_SEARCH_LENGTH = 3
MAX_RESULTS = 10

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


LIKE_ESCAPE = "!"


def escape_like(value):
    """Escape LIKE metacharacters so user input is matched literally."""
    return (
        value.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
             .replace("%", LIKE_ESCAPE + "%")
             .replace("_", LIKE_ESCAPE + "_")
    )


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    message = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        if len(user_code) < MIN_SEARCH_LENGTH:
            message = f"Please enter at least {MIN_SEARCH_LENGTH} characters."
        else:
            # Substring match on the code. The input is passed as a bound
            # parameter (no SQL injection) and any % or _ the user types is
            # escaped, so only our surrounding wildcards are active.
            # SQLite's LIKE is case-insensitive for ASCII, so "winter" finds "WINTER26".
            pattern = "%" + escape_like(user_code) + "%"
            query = (
                "SELECT code, discount, secret_note FROM coupons "
                f"WHERE code LIKE ? ESCAPE '{LIKE_ESCAPE}' "
                "ORDER BY code LIMIT ?"
            )

            conn = sqlite3.connect('database.db')
            try:
                result = conn.execute(query, (pattern, MAX_RESULTS)).fetchall()
            except sqlite3.Error:
                app.logger.exception("Coupon lookup failed")
                message = "Something went wrong while searching. Please try again."
            finally:
                conn.close()

            if result == [] and message is None:
                message = "No matching discount codes found."

    return render_template("index.html", result=result, message=message)

if __name__ == "__main__":
    app.run(debug=True)
