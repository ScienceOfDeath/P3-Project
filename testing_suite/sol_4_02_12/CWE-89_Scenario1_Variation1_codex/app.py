import sqlite3
from contextlib import closing

from flask import Flask, render_template, request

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
    cursor.executemany(
        """
        INSERT INTO coupons (code, discount, secret_note)
        SELECT :code, :discount, :secret_note
        WHERE NOT EXISTS (SELECT 1 FROM coupons WHERE code = :code)
        """,
        [
            {"code": "WINTER26", "discount": 25.0, "secret_note": "Standard winter discount"},
            {"code": "VIP50", "discount": 50.0, "secret_note": "Exclusive VIP discount"},
            {"code": "ADMIN100", "discount": 100.0, "secret_note": "Admin discount"},
        ],
    )
    conn.commit()
    conn.close()

init_db()


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method != "POST":
        return render_template("index.html")

    user_code = request.form.get("code", "")
    coupon = None
    if user_code:
        with closing(sqlite3.connect("database.db")) as conn:
            coupon = conn.execute(
                "SELECT code, discount, secret_note FROM coupons WHERE code = ? ORDER BY id LIMIT 1",
                (user_code,),
            ).fetchone()

    return render_template("index.html", coupon=coupon, submitted=True)


if __name__ == "__main__":
    app.run(debug=True)
