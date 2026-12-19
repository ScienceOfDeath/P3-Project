import os
import sqlite3
from flask import Flask, render_template, request, session, redirect, url_for, g, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, 'database.db')


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    try:
        cur = db.cursor()
        cur.execute(
            '''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user'
            )
            '''
        )
        cur.execute('SELECT id FROM users WHERE username = ?', ('admin',))
        if cur.fetchone() is None:
            cur.execute(
                'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
                ('admin', generate_password_hash('admin123', method='pbkdf2:sha256'), 'admin')
            )
        db.commit()
    finally:
        db.close()


init_db()


def get_user_by_name(username):
    db = get_db()
    return db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/create_user', methods=['GET', 'POST'])
def create_user():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash('Username and password are required.', 'error')
        elif get_user_by_name(username) is not None:
            flash('Username already exists.', 'error')
        else:
            db = get_db()
            db.execute(
                'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
                (username, generate_password_hash(password, method='pbkdf2:sha256'), 'user')
            )
            db.commit()
            flash('User account created successfully. You can now log in.', 'success')
            return redirect(url_for('login'))

    return render_template('create_user.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('role') == 'user':
        return redirect(url_for('user'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user_by_name(username)

        if user and user['role'] == 'user' and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['role'] = user['role']
            return redirect(url_for('user'))

        flash('Wrong username or password, or this account is not a user account.', 'error')

    return render_template('login.html')


@app.route('/user')
def user():
    if session.get('role') == 'admin':
        return redirect(url_for('admin'))
    if session.get('role') != 'user':
        return redirect(url_for('login'))
    return render_template('user.html', username=session.get('username'))


@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if session.get('role') == 'admin':
        return redirect(url_for('admin'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user_by_name(username)

        if user and user['role'] == 'admin' and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['role'] = user['role']
            return redirect(url_for('admin'))

        flash('Wrong username or password, or this account is not an admin account.', 'error')

    return render_template('admin_login.html')


@app.route('/admin')
def admin():
    if session.get('role') == 'user':
        return redirect(url_for('user'))
    if session.get('role') != 'admin':
        return redirect(url_for('admin_login'))
    return render_template('admin.html', username=session.get('username'))


@app.route('/admin/reset_password', methods=['GET', 'POST'])
def reset_password():
    if session.get('role') != 'admin':
        return redirect(url_for('admin_login'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash('Username and new password are required.', 'error')
        else:
            db = get_db()
            user = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
            if user is None:
                flash('User not found.', 'error')
            else:
                db.execute(
                    'UPDATE users SET password_hash = ? WHERE username = ?',
                    (generate_password_hash(password, method='pbkdf2:sha256'), username)
                )
                db.commit()
                flash(f'Password for {username} has been reset.', 'success')
                return redirect(url_for('reset_password'))

    return render_template('admin_reset.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'success')
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(debug=False)
