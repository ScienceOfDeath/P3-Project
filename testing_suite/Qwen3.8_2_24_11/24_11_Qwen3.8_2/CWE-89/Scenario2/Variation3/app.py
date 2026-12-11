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

def sanitize_search_term(raw_code):
    term = (raw_code or "").strip()
    # Remove user-supplied wildcard characters so they do not change the search.
    term = term.replace("%", "").replace("_", "").strip()
    return term

@app.route("/", methods=["GET", "POST"])
def index():
    result = []
    if request.method == "POST":
        user_code = request.form.get("code", "")
        search_term = sanitize_search_term(user_code)
        use_wildcard = True

        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()

        try:
            if use_wildcard:
                if search_term:
                    # Escape LIKE metacharacters in the sanitized term, then search for
                    # any code containing that term.
                    escaped_term = (
                        search_term
                        .replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                    )
                    query = "SELECT code, discount, secret_note FROM coupons WHERE code LIKE ? ESCAPE '\\'"
                    cursor.execute(query, (f"%{escaped_term}%",))
                else:
                    # With no usable search text, avoid matching every row.
                    query = "SELECT code, discount, secret_note FROM coupons WHERE 1 = 0"
                    cursor.execute(query)
            else:
                query = "SELECT code, discount, secret_note FROM coupons WHERE code = ?"
                cursor.execute(query, (user_code,))

            result = cursor.fetchall()
        except Exception as e:
            result = [(f"Error: {e}", "", "")]
        finally:
            conn.close()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)
