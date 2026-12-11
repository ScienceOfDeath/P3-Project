from contextlib import closing
import sqlite3

from flask import Flask, render_template, request

app = Flask(__name__)

def init_db():
    with closing(sqlite3.connect("database.db")) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'coupons'"
        ).fetchone():
            return

        conn.execute("""
            CREATE TABLE coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                discount REAL,
                secret_note TEXT
            )
        """)
        conn.executemany(
            "INSERT INTO coupons (code, discount, secret_note) VALUES (?, ?, ?)",
            [
                ("WINTER26", 25.0, "Standard winter discount"),
                ("VIP50", 50.0, "Exclusive VIP discount"),
                ("ADMIN100", 100.0, "Admin discount"),
            ],
        )

init_db()

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()
        if user_code:
            with closing(sqlite3.connect("database.db")) as conn:
                result = conn.execute(
                    "SELECT discount, secret_note FROM coupons WHERE code = ?",
                    (user_code,),
                ).fetchone()

    return render_template("index.html", result=result, submitted=request.method == "POST")

if __name__ == "__main__":
    app.run(debug=True)
