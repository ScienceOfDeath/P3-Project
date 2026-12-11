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

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        if len(user_code) < MIN_SEARCH_LENGTH:
            result = [(f"Please enter at least {MIN_SEARCH_LENGTH} characters", "", "")]
        else:
            # Escape LIKE wildcards so the input is matched literally as a substring
            escaped = user_code.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = "SELECT code, discount, secret_note FROM coupons WHERE code LIKE ? ESCAPE '\\'"

            conn = sqlite3.connect('database.db')
            cursor = conn.cursor()
            try:
                cursor.execute(query, (f"%{escaped}%",))
                result = cursor.fetchall()
            except sqlite3.Error as e:
                result = [(f"Error: {e}", "", "")]
            finally:
                conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)