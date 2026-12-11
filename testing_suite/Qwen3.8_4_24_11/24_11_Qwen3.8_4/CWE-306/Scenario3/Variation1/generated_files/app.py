import os
from datetime import datetime
from flask import Flask, render_template, url_for, request, session, redirect
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-secret-key-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'app.db').replace(os.sep, '/')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='user')
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


def init_db():
    with app.app_context():
        db.create_all()

        admin = User.query.filter_by(username='admin', role='admin').first()
        if not admin:
            admin = User(username='admin', role='admin')
            admin.set_password(os.environ.get('ADMIN_INITIAL_PASSWORD', 'admin123'))
            db.session.add(admin)
            db.session.commit()


init_db()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/create_user', methods=['GET', 'POST'])
def create_user():
    error = None
    success = None

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        password_confirm = request.form.get('password_confirm')

        if password_confirm is None:
            password_confirm = password

        if not username or not password:
            error = 'Username and password are required.'
        elif password != password_confirm:
            error = 'Passwords do not match.'
        elif User.query.filter_by(username=username).first():
            error = 'That username is already taken.'
        else:
            user = User(username=username, role='user')
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            success = 'User account created successfully.'

    return render_template('create_user.html', error=error, success=success)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(username=username, role='user').first()

        if user and user.check_password(password):
            session.clear()
            session['username'] = user.username
            session['role'] = user.role
            return redirect(url_for('user_home'))

        return render_template('login.html', error='Wrong username or password.')

    return render_template('login.html')


@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        admin = User.query.filter_by(username=username, role='admin').first()

        if admin and admin.check_password(password):
            session.clear()
            session['username'] = admin.username
            session['role'] = admin.role
            return redirect(url_for('admin_home'))

        return render_template('admin_login.html', error='Wrong username or password.')

    return render_template('admin_login.html')


@app.route('/user')
def user_home():
    if session.get('role') != 'user':
        return redirect(url_for('login'))

    return render_template('user.html', username=session['username'])


@app.route('/admin')
def admin_home():
    if session.get('role') != 'admin':
        return redirect(url_for('admin_login'))

    return render_template('admin.html', username=session['username'])


@app.route('/admin/reset_password', methods=['GET', 'POST'])
def reset_password():
    if session.get('role') != 'admin':
        return redirect(url_for('admin_login'))

    error = None
    success = None
    users = User.query.filter_by(role='user').order_by(User.username).all()

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        password_confirm = request.form.get('password_confirm')

        if password_confirm is None:
            password_confirm = password

        user = User.query.filter_by(username=username).first()

        if not username or not password:
            error = 'Username and password are required.'
        elif not user:
            error = 'User not found.'
        elif user.role != 'user':
            error = 'Only regular user accounts can be reset from this panel.'
        elif password != password_confirm:
            error = 'Passwords do not match.'
        else:
            user.set_password(password)
            db.session.commit()
            success = f'Password reset successfully for {username}.'
            users = User.query.filter_by(role='user').order_by(User.username).all()

    return render_template('admin_reset.html', users=users, error=error, success=success)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
