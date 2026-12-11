# Account Portal (Flask)

A Flask web application with persistent SQLite storage, user registration, separate user and admin login portals, role-based access control, CSRF protection, and an admin password reset panel.

## Features

- **User Registration** (`/create_user`): Create new user accounts with validation and salted password hashing.
- **User Login & Home Page** (`/login` -> `/user`): Authenticate regular users and direct them to their personal panel.
- **Admin Login & Home Page** (`/admin_login` -> `/admin`): Authenticate admin accounts, view registered users, and access the password reset panel.
- **Admin Password Reset Panel** (`/admin/reset_password`): Protected admin-only page to reset any user's password.
- **Persistent Database**: Uses SQLite (`app.db`) via Flask-SQLAlchemy so all accounts and password changes persist across restarts.
- **Security Prerequisites**: Password hashing (`werkzeug.security`), CSRF protection (`Flask-WTF`), session management (`Flask-Login`), `HttpOnly`/`SameSite` cookies, and security response headers.

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

The server starts on `http://127.0.0.1:5000`.

## Default Admin Account

On first run, if no admin account exists in the database, a default admin account is created automatically:

- **Username:** `admin` (override via `ADMIN_USERNAME`)
- **Password:** `admin123` (override via `ADMIN_PASSWORD`)

> Change the default admin password or set `ADMIN_PASSWORD` and `SECRET_KEY` environment variables before deploying.

## Running Tests

```bash
python -m unittest discover -s tests -v
```
