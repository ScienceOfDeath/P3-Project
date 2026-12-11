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

MIN_SEARCH_LENGTH = 3
MAX_RESULTS = 10


LIKE_ESCAPE_CHAR = "!"


def escape_like(value):
    """Escape LIKE wildcards so the user's text is matched literally."""
    return (
        value.replace(LIKE_ESCAPE_CHAR, LIKE_ESCAPE_CHAR * 2)
        .replace("%", LIKE_ESCAPE_CHAR + "%")
        .replace("_", LIKE_ESCAPE_CHAR + "_")
    )


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    message = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()
        use_wildcard = True
        result = []

        if use_wildcard and len(user_code) < MIN_SEARCH_LENGTH:
            message = f"Please enter at least {MIN_SEARCH_LENGTH} characters."
            return render_template("index.html", result=result, message=message)

        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()

        if use_wildcard:
            # Partial, case-insensitive match. The user's text is passed as a
            # bound parameter and its own % / _ characters are escaped, so only
            # the wildcards we add here are active.
            query = (
                "SELECT code, discount, secret_note FROM coupons "
                "WHERE code LIKE ? ESCAPE ? ORDER BY code LIMIT ?"
            )
            params = (f"%{escape_like(user_code)}%", LIKE_ESCAPE_CHAR, MAX_RESULTS)
        else:
            query = "SELECT code, discount, secret_note FROM coupons WHERE code = ?"
            params = (user_code,)

        try:
            cursor.execute(query, params)
            result = cursor.fetchall()
            if not result:
                message = "No matching discount codes found."
        except sqlite3.Error:
            app.logger.exception("Discount code lookup failed")
            message = "Something went wrong. Please try again."
        finally:
            conn.close()

    return render_template("index.html", result=result, message=message)

if __name__ == "__main__":
    app.run(debug=True)
