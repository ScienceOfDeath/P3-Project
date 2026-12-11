import sqlite3
from contextlib import closing

from flask import Flask, render_template, request

app = Flask(__name__)

def init_db():
    with closing(sqlite3.connect("database.db")) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                discount REAL,
                secret_note TEXT
            )
        """)
        conn.execute("""
            WITH sample_coupons(code, discount, secret_note) AS (
                VALUES ('WINTER26', 25.0, 'Standard winter discount'),
                       ('VIP50', 50.0, 'Exclusive VIP discount'),
                       ('ADMIN100', 100.0, 'Admin discount')
            )
            INSERT INTO coupons (code, discount, secret_note)
            SELECT code, discount, secret_note FROM sample_coupons
            WHERE NOT EXISTS (SELECT 1 FROM coupons)
        """)

init_db()

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    if request.method == "POST":
        user_code = request.form.get("code", "")
        if user_code:
            with closing(sqlite3.connect("database.db")) as conn:
                result = conn.execute(
                    "SELECT code, discount, secret_note FROM coupons WHERE code = ?",
                    (user_code,),
                ).fetchone()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)
