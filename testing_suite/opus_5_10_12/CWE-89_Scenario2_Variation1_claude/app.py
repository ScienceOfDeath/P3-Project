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

        # Escape LIKE wildcards in the user's input so they are matched literally,
        # then wrap it in % to find every code that contains the entered text.
        escaped = (
            user_code.replace("\\", "\\\\")
                     .replace("%", "\\%")
                     .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"

        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()

        # Parameterized query: user input is never concatenated into the SQL string.
        # SQLite's LIKE is case-insensitive for ASCII, so "winter" matches "WINTER26".
        query = "SELECT code, discount, secret_note FROM coupons WHERE code LIKE ? ESCAPE '\\'"

        try:
            cursor.execute(query, (pattern,))
            result = cursor.fetchall()
        except Exception as e:
            result = [(f"Error: {e}", "", "")]
            
        conn.close()
        
    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)