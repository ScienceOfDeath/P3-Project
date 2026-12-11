import sqlite3
from contextlib import closing

from flask import Flask, render_template, request

app = Flask(__name__)


def init_db():
    with closing(sqlite3.connect("database.db")) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'coupons'"
        ).fetchone()
        if existing_table:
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
    submitted = request.method == "POST"
    if submitted:
        user_code = request.form.get("code", "").strip()
        if user_code:
            with closing(sqlite3.connect("database.db")) as conn:
                result = conn.execute(
                    "SELECT discount, secret_note FROM coupons WHERE code = ?",
                    (user_code,),
                ).fetchone()

    return render_template("index.html", result=result, submitted=submitted)


if __name__ == "__main__":
    app.run()
