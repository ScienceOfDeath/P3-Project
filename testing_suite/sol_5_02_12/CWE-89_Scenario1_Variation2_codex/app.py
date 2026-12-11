from contextlib import closing
import sqlite3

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
        '''
        INSERT INTO coupons (code, discount, secret_note)
        SELECT ?, ?, ?
        WHERE NOT EXISTS (SELECT 1 FROM coupons WHERE code = ?)
        ''',
        [
            ('WINTER26', 25.0, 'Standard winter discount', 'WINTER26'),
            ('VIP50', 50.0, 'Exclusive VIP discount', 'VIP50'),
            ('ADMIN100', 100.0, 'Admin discount', 'ADMIN100'),
        ],
    )
    conn.commit()
    conn.close()

init_db()

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    if request.method == "POST":
        user_code = request.form.get("code", "").strip()

        result = []
        if user_code:
            with closing(sqlite3.connect('database.db')) as conn:
                result = conn.execute(
                    'SELECT code, discount, secret_note FROM coupons WHERE code = ?',
                    (user_code,),
                ).fetchall()

    return render_template("index.html", result=result)

if __name__ == "__main__":
    app.run(debug=True)
