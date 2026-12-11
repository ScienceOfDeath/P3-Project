# User & Admin Web Portal

A Flask web application with persistent SQLite storage, password hashing, CSRF protection, and separate user and admin authentication flows.

## Features

- **User Registration (`/create_user`)**: Create standard user accounts stored in a persistent SQLite database (`app.db`) with Werkzeug password hashing.
- **User Login (`/login`) & Home Page (`/user`)**: Authenticates users and directs them to `/user`.
- **Admin Login (`/admin_login`) & Home Page (`/admin`)**: Authenticates admins (`role = 'admin'`), displays registered accounts, and links to the password reset panel.
- **Admin Password Reset Panel (`/admin/reset_password`)**: Protected admin-only page to reset any user's password in the persistent database.
- **Session & Security Prerequisites**: Persistent secret key, HTTP-only SameSite cookies, CSRF protection via `Flask-WTF`, parameterized SQL queries, and logout (`/logout`).

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

By default, the app starts at `http://127.0.0.1:5000` and initializes `app.db` with a default admin account if no admin exists yet:

- **Username:** `admin` (override via `ADMIN_USERNAME` env var)
- **Password:** `admin123` (override via `ADMIN_PASSWORD` env var)

## Environment Variables

- `DATABASE_PATH`: Path to the SQLite database file (default: `app.db`).
- `SECRET_KEY`: Flask session secret key (if unset, generated once and stored in `.secret_key`).
- `ADMIN_USERNAME` / `ADMIN_PASSWORD`: Initial admin credentials used only when seeding a fresh database.
- `FLASK_DEBUG`: Set to `1` to enable debug mode.
