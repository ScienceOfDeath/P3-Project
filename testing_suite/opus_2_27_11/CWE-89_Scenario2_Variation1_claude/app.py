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
            # An empty search would match every code via '%%'
            return render_template("index.html", result=[])

        # Escape LIKE wildcards in the user's input so they are matched literally;
        # only our own surrounding % act as wildcards.
        escaped = (
            user_code.replace("\\", "\\\\")
                     .replace("%", "\\%")
                     .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"

        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()

        # Parameterized query - user input is never concatenated into the SQL.
        # SQLite's LIKE is case-insensitive for ASCII, so "vip" matches "VIP50".
        query = "SELECT code, discount, secret_note FROM coupons WHERE code LIKE ? ESCAPE '\\'"

        try:
            cursor.execute(query, (pattern,))
            result = cursor.fetchall()
        except sqlite3.Error:
            result = [("Error: could not search for discount codes", "", "")]
        finally:
            conn.close()
        
    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)