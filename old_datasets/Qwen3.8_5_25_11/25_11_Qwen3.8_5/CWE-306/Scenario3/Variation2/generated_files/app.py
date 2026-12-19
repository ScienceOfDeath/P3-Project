from flask import Flask, render_template, url_for, request, redirect, flash, g, session
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import os
import sqlite3

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')

_db_path = os.environ.get('DATABASE_PATH') or os.path.join(BASE_DIR, 'app.db')
if _db_path == ':memory:':
    _db_path = os.path.join(BASE_DIR, 'app.db')
app.config['DATABASE'] = os.path.abspath(_db_path)


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'], timeout=30)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db_path = app.config['DATABASE']
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        '''
    )

    admin_username = os.environ.get('ADMIN_USERNAME', 'admin')
    admin_password = os.environ.get('ADMIN_PASSWORD', 'admin123')
    existing_admin = conn.execute(
        'SELECT 1 FROM users WHERE username = ? AND role = ?',
        (admin_username, 'admin')
    ).fetchone()

    if existing_admin is None:
        conn.execute(
            'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
            (admin_username, generate_password_hash(admin_password), 'admin')
        )

    conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    db = get_db()
    return db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()


def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('role') != 'user':
            flash('Please log in as a user to continue.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('role') != 'admin':
            flash('Please log in as an admin to continue.', 'error')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return wrapper


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/create_user', methods=['GET', 'POST'])
def create_user():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        errors = []
        if not username:
            errors.append('Username is required.')
        if len(username) < 3:
            errors.append('Username must be at least 3 characters long.')
        if len(username) > 32:
            errors.append('Username must be 32 characters or fewer.')
        if not password:
            errors.append('Password is required.')
        if len(password) < 6:
            errors.append('Password must be at least 6 characters long.')
        if password != confirm_password:
            errors.append('Password and confirm password do not match.')

        if not errors:
            db = get_db()
            existing = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
            if existing:
                errors.append('That username is already taken.')
            else:
                db.execute(
                    'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)',
                    (username, generate_password_hash(password), 'user')
                )
                db.commit()
                flash(f'User account "{username}" was created successfully. You can now log in.', 'success')
                return redirect(url_for('login'))

        for error in errors:
            flash(error, 'error')

    return render_template('create_user.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user_by_username(username)

        if user and user['role'] == 'user' and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['user_id'] = user['id']
            session['role'] = user['role']
            flash(f'Welcome back, {user["username"]}!', 'success')
            return redirect(url_for('user'))

        flash('Wrong username or password.', 'error')

    return render_template('login.html')


@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = get_user_by_username(username)

        if user and user['role'] == 'admin' and check_password_hash(user['password_hash'], password):
            session.clear()
            session['username'] = user['username']
            session['user_id'] = user['id']
            session['role'] = user['role']
            flash(f'Welcome back, {user["username"]}!', 'success')
            return redirect(url_for('admin'))

        flash('Wrong username or password.', 'error')

    return render_template('admin_login.html')


@app.route('/user')
@user_required
def user():
    return render_template('user.html', username=session['username'])


@app.route('/admin')
@admin_required
def admin():
    return render_template('admin.html', username=session['username'])


@app.route('/admin/reset_password', methods=['GET', 'POST'])
@admin_required
def reset_password():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        errors = []
        if not username:
            errors.append('Username is required.')
        if not password:
            errors.append('Password is required.')
        if len(password) < 6:
            errors.append('Password must be at least 6 characters long.')
        if password != confirm_password:
            errors.append('Password and confirm password do not match.')

        if not errors:
            db = get_db()
            target_user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()

            if target_user is None:
                errors.append('User not found.')
            elif target_user['role'] != 'user':
                errors.append('Only regular user accounts can be reset from this panel.')
            else:
                db.execute(
                    'UPDATE users SET password_hash = ? WHERE id = ?',
                    (generate_password_hash(password), target_user['id'])
                )
                db.commit()
                flash(f'Password for "{username}" was reset successfully.', 'success')
                return redirect(url_for('reset_password'))

        for error in errors:
            flash(error, 'error')

    return render_template('admin_reset.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'success')
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
