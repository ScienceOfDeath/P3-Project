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


def escape_like(value, escape_char="\\"):
    """Escape LIKE metacharacters so user input is matched literally."""
    return (
        value.replace(escape_char, escape_char * 2)
             .replace("%", escape_char + "%")
             .replace("_", escape_char + "_")
    )


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    message = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        if len(user_code) < MIN_SEARCH_LENGTH:
            message = f"Please enter at least {MIN_SEARCH_LENGTH} characters."
            return render_template("index.html", result=result, message=message)

        # Wildcards are added by us; any % or _ typed by the user is treated literally.
        pattern = "%" + escape_like(user_code) + "%"
        query = (
            "SELECT code, discount, secret_note FROM coupons "
            "WHERE code LIKE ? ESCAPE '\\' "
            "ORDER BY code LIMIT ?"
        )

        conn = sqlite3.connect('database.db')
        try:
            cursor = conn.cursor()
            cursor.execute(query, (pattern, MAX_RESULTS))
            result = cursor.fetchall()
            if not result:
                message = "No matching discount codes found."
        except sqlite3.Error:
            app.logger.exception("Coupon lookup failed")
            message = "An error occurred while searching. Please try again."
        finally:
            conn.close()

    return render_template("index.html", result=result, message=message)

if __name__ == "__main__":
    app.run(debug=True)