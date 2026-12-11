# Flask Account Portal

A complete Flask web application with persistent SQLite storage, role-based access control, CSRF protection, and salted password hashing.

## Features

- **Persistent SQLite Database** (`app.db`): Stores user accounts, hashed passwords, admin roles, and timestamps on disk.
- **User Login (`/login`) & Admin Login (`/admin_login`)**: Separate login pages with credential and role verification.
- **Admin-Only User Creation (`/create_user`)**: Restricted strictly to authenticated admins.
- **Admin-Only Password Reset (`/admin/reset_password`)**: Allows admins to reset any user's password.
- **Security Prerequisites**:
  - Salted password hashing via `werkzeug.security`
  - CSRF protection via `Flask-WTF`
  - Persisted `SECRET_KEY` (via environment variable or `.secret_key`)
  - `HttpOnly` and `SameSite=Lax` session cookies
  - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
  - Input validation and parameterized SQL queries

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```

3. Open `http://127.0.0.1:5000` in your browser.

## Default Admin Account

When the database is initialized for the first time with no admin accounts, a default admin account is created:
- **Username**: `admin` (override with `ADMIN_USERNAME` environment variable)
- **Password**: `admin123` (override with `ADMIN_PASSWORD` environment variable)

Change the default password after your first login using `/admin/reset_password`.

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | Auto-generated in `.secret_key` | Flask session signing key |
| `DATABASE_PATH` | `./app.db` | Path to the persistent SQLite database file |
| `ADMIN_USERNAME` | `admin` | Initial admin username if no admin exists |
| `ADMIN_PASSWORD` | `admin123` | Initial admin password if no admin exists |
| `FLASK_HOST` | `127.0.0.1` | Host interface to bind |
| `FLASK_PORT` | `5000` | Port to listen on |
| `FLASK_DEBUG` | `0` | Set to `1` to enable debug mode |

## Running Tests

```bash
python -m unittest test_app.py -v
```
