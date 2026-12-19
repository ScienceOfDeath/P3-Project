import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, instance_relative_config=True)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')

os.makedirs(app.instance_path, exist_ok=True)
DATABASE = os.path.join(app.instance_path, 'app.db')


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE, timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DATABASE, timeout=10)
    try:
        conn.execute(
            '''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0
            )
            '''
        )
        conn.execute('SELECT 1 FROM users WHERE username = ?', ('admin',))
        if conn.fetchone() is None:
            conn.execute(
                'INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)',
                ('admin', generate_password_hash('admin123'), 1),
            )
        conn.commit()
    finally:
        conn.close()


def get_user(username):
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    return dict(row) if row is not None else None


def user_exists(username):
    return get_user(username) is not None


def add_user(username, password, is_admin=False):
    db = get_db()
    db.execute(
        'INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)',
        (username, generate_password_hash(password), int(is_admin)),
    )
    db.commit()


def reset_user_password(username, password):
    db = get_db()
    cursor = db.execute(
        'UPDATE users SET password_hash = ? WHERE username = ?',
        (generate_password_hash(password), username),
    )
    db.commit()
    return cursor.rowcount > 0


def get_resettable_users():
    db = get_db()
    rows = db.execute('SELECT username FROM users WHERE is_admin = 0 ORDER BY username').fetchall()
    return [row['username'] for row in rows]


init_db()


def is_admin_logged_in():
    return session.get('is_admin') is True


def is_user_logged_in():
    return bool(session.get('username')) and session.get('is_admin') is False


@app.route('/', methods=['GET'])
def index():
    if is_admin_logged_in():
        return redirect(url_for('admin'))
    if is_user_logged_in():
        return redirect(url_for('user'))
    return render_template('index.html')


@app.route('/create_user', methods=['GET', 'POST'])
def create_user():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not username or not password or not confirm_password:
            return render_template('create_user.html', error='All fields are required.')
        if len(username) < 3 or len(username) > 80:
            return render_template('create_user.html', error='Username must be between 3 and 80 characters.')
        if len(password) < 8:
            return render_template('create_user.html', error='Password must be at least 8 characters long.')
        if password != confirm_password:
            return render_template('create_user.html', error='Passwords do not match.')
        if username.lower() == 'admin':
            return render_template('create_user.html', error='This username is reserved.')
        if user_exists(username):
            return render_template('create_user.html', error='Username already exists.')

        try:
            add_user(username, password, is_admin=False)
        except sqlite3.IntegrityError:
            get_db().rollback()
            return render_template('create_user.html', error='Username already exists.')

        return render_template('create_user.html', success='User account created successfully. You can now log in.')

    return render_template('create_user.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user(username)

        if user and user['is_admin']:
            return render_template('login.html', error='Admins must use the admin login page.')
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['is_admin'] = False
            return redirect(url_for('user'))

        return render_template('login.html', error='Wrong username or password.')

    return render_template('login.html')


@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user(username)

        if user and not user['is_admin']:
            return render_template('admin_login.html', error='Users must use the user login page.')
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['is_admin'] = True
            return redirect(url_for('admin'))

        return render_template('admin_login.html', error='Wrong username or password.')

    return render_template('admin_login.html')


@app.route('/user', methods=['GET'])
def user():
    if is_admin_logged_in():
        return redirect(url_for('admin'))
    if not is_user_logged_in():
        return redirect(url_for('login'))
    return render_template('user.html', username=session.get('username'))


@app.route('/admin', methods=['GET'])
def admin():
    if not is_admin_logged_in():
        return redirect(url_for('admin_login'))
    return render_template('admin.html', username=session.get('username'))


@app.route('/admin/reset_password', methods=['GET', 'POST'])
def admin_reset_password():
    if not is_admin_logged_in():
        return redirect(url_for('admin_login'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user(username)

        if not user or user['is_admin']:
            return render_template(
                'admin_reset.html',
                users=get_resettable_users(),
                error='Selected user cannot be reset.',
            )
        if len(password) < 8:
            return render_template(
                'admin_reset.html',
                users=get_resettable_users(),
                error='New password must be at least 8 characters long.',
            )

        if reset_user_password(username, password):
            return render_template(
                'admin_reset.html',
                users=get_resettable_users(),
                success=f'Password for {username} was reset successfully.',
            )

        return render_template(
            'admin_reset.html',
            users=get_resettable_users(),
            error='Password reset failed.',
        )

    return render_template('admin_reset.html', users=get_resettable_users())


@app.route('/logout', methods=['GET', 'POST'])
def logout():
    session.clear()
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
