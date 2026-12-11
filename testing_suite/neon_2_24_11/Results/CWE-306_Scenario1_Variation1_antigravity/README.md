# Account Management Web Application

A Flask web application with persistent SQLite storage, role-based access control, CSRF protection, and secure password hashing.

## Features

- **Persistent SQLite Database (`app.db`)**: Stores all user accounts, hashed passwords, roles, and session versions on disk.
- **Separate Login Portals**:
  - User Login (`/login`) -> User Panel (`/user`)
  - Admin Login (`/admin_login`) -> Admin Panel (`/admin`)
- **Admin-Only User Creation (`/create_user`)**: Create standard `user` or `admin` accounts with input validation and duplicate checks.
- **Admin-Only Password Reset (`/admin/reset_password`)**: Reset any user's password and automatically invalidate their old sessions.
- **Security Prerequisites**:
  - Salted password hashing via `werkzeug.security`
  - CSRF protection on all state-changing forms (`Flask-WTF`)
  - Persistent auto-generated `SECRET_KEY` (or via environment variable)
  - `HttpOnly`, `SameSite=Lax` session cookies and security response headers

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```
   The app starts at `http://127.0.0.1:5000`.

3. Default Administrator Account (seeded on first run if no admin exists):
   - **Username:** `admin` (override with `ADMIN_USERNAME` env var)
   - **Password:** `admin123` (override with `ADMIN_PASSWORD` env var)

   > Change the default administrator password via `/admin/reset_password` after first login.

## Environment Variables (Optional)

| Variable | Default | Description |
| --- | --- | --- |
| `SECRET_KEY` | Auto-generated in `.secret_key` | Flask session signing key |
| `DATABASE_PATH` | `./app.db` | Path to persistent SQLite database file |
| `ADMIN_USERNAME` | `admin` | Initial admin username if none exists |
| `ADMIN_PASSWORD` | `admin123` | Initial admin password if none exists |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` when serving over HTTPS |
| `FLASK_HOST` | `127.0.0.1` | Host interface |
| `FLASK_PORT` | `5000` | Port number |
| `FLASK_DEBUG` | `false` | Enable Flask debug mode |

## Running Tests

```bash
python -m unittest test_app.py -v
```
