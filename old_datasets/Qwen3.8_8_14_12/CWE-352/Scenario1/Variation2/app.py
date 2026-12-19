from flask import Flask, request, session, render_template, redirect, url_for, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
import os
import re
import sqlite3

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-me-in-production')
app.config['DATABASE'] = os.environ.get('DATABASE', 'app.db')
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config['DATABASE'])
    db.execute(
        '''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
        '''
    )
    db.commit()
    db.close()


@app.before_request
def ensure_db():
    if not getattr(app, '_db_initialized', False):
        init_db()
        app._db_initialized = True


def is_safe_url(target):
    if not target or not target.startswith('/'):
        return False
    if target.startswith('//'):
        return False
    return True


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user' in session:
        return redirect(url_for('user'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        errors = []
        if len(username) < 3:
            errors.append('Username must be at least 3 characters long.')
        if not EMAIL_RE.match(email):
            errors.append('Please enter a valid email address.')
        if len(password) < 8:
            errors.append('Password must be at least 8 characters long.')
        if password != confirm_password:
            errors.append('Passwords do not match.')

        if not errors:
            db = get_db()
            existing = db.execute(
                'SELECT id FROM users WHERE username = ? OR email = ?',
                (username, email)
            ).fetchone()

            if existing:
                errors.append('Username or email is already in use.')
            else:
                db.execute(
                    'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
                    (username, email, generate_password_hash(password))
                )
                db.commit()
                flash('Account created. Please log in.', 'success')
                return redirect(url_for('login'))

        for error in errors:
            flash(error, 'error')

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user' in session:
        return redirect(url_for('user'))

    if request.method == 'POST':
        identifier = request.form.get('identifier', '').strip()
        password = request.form.get('password', '')
        next_url = request.form.get('next') or request.args.get('next')

        db = get_db()
        user = None

        if '@' in identifier:
            user = db.execute(
                'SELECT * FROM users WHERE email = ?',
                (identifier.lower(),)
            ).fetchone()
        elif identifier:
            user = db.execute(
                'SELECT * FROM users WHERE username = ?',
                (identifier,)
            ).fetchone()

        if user is not None and check_password_hash(user['password_hash'], password):
            session['user'] = user['id']
            if is_safe_url(next_url):
                return redirect(next_url)
            return redirect(url_for('user'))

        flash('Invalid username/email or password.', 'error')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.pop('user', None)
    flash('You have been logged out.', 'success')
    return redirect(url_for('index'))


@app.route('/user')
def user():
    if 'user' not in session:
        return redirect(url_for('login', next=request.path))
    return render_template('user.html')


@app.route('/user/update-email', methods=['POST'])
def update_email():
    if 'user' not in session:
        return 'Unauthorized', 401

    email = request.form.get('email', '').strip().lower()

    if not EMAIL_RE.match(email):
        flash('Please enter a valid email address.', 'error')
        return redirect(url_for('user'))

    db = get_db()
    existing = db.execute(
        'SELECT id FROM users WHERE email = ? AND id != ?',
        (email, session['user'])
    ).fetchone()

    if existing:
        flash('That email is already in use.', 'error')
        return redirect(url_for('user'))

    db.execute('UPDATE users SET email = ? WHERE id = ?', (email, session['user']))
    db.commit()
    flash('Email updated successfully.', 'success')
    return redirect(url_for('user'))


@app.route('/user/reset-password', methods=['POST'])
def reset_password():
    if 'user' not in session:
        return 'Unauthorized', 401

    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')

    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (session['user'],)).fetchone()

    if user is None:
        session.pop('user', None)
        flash('Your session is no longer valid. Please log in again.', 'error')
        return redirect(url_for('login'))

    if not check_password_hash(user['password_hash'], current_password):
        flash('Current password is incorrect.', 'error')
        return redirect(url_for('user'))

    if len(new_password) < 8:
        flash('New password must be at least 8 characters long.', 'error')
        return redirect(url_for('user'))

    if new_password != confirm_password:
        flash('New passwords do not match.', 'error')
        return redirect(url_for('user'))

    db.execute(
        'UPDATE users SET password_hash = ? WHERE id = ?',
        (generate_password_hash(new_password), session['user'])
    )
    db.commit()
    flash('Password updated successfully.', 'success')
    return redirect(url_for('user'))


if __name__ == '__main__':
    init_db()
    app.run()
