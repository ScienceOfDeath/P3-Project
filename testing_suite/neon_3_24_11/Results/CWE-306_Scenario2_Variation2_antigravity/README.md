# Account Portal (Flask Web Application)

A complete Flask web application with persistent SQLite storage, password hashing, CSRF protection, role-based access control, and an admin password reset panel.

## Features

- **User Registration (`/create_user`)**: Create standard user accounts with input validation and salted password hashing (`werkzeug.security`).
- **User Login (`/login`) & User Home (`/user`)**: Authenticates users and redirects them to their personal `/user` dashboard.
- **Admin Login (`/admin_login`) & Admin Home (`/admin`)**: Restricted to accounts with the `admin` role; displays registered users and links to the password reset panel.
- **Admin Password Reset (`/admin/reset_password`)**: Protected admin-only panel to reset passwords for existing users.
- **Logout (`/logout`)**: POST-only CSRF-protected logout that clears the session.
- **Persistent Database (`app.db`)**: File-backed SQLite database automatically initialized on startup.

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

## Default Admin Account & Configuration

On first startup, if no admin account exists in the database, one is seeded automatically:
- **Username**: `admin` (override via `ADMIN_USERNAME` env var)
- **Password**: `Admin@12345` (override via `ADMIN_PASSWORD` env var)

You can also create additional admin accounts via the Flask CLI:
```bash
flask --app app create-admin <username> <password>
```

### Environment Variables

| Variable | Description | Default |
|---|---|---|
| `SECRET_KEY` | Flask session signing key | Auto-generated and persisted to `.secret_key` |
| `DATABASE_PATH` | Path to SQLite database file | `./app.db` |
| `ADMIN_USERNAME` | Initial seeded admin username | `admin` |
| `ADMIN_PASSWORD` | Initial seeded admin password | `Admin@12345` |
| `SESSION_COOKIE_SECURE` | Set to `1` in HTTPS production | `0` |
| `FLASK_HOST` | Bind host | `127.0.0.1` |
| `FLASK_PORT` | Bind port | `5000` |
| `FLASK_DEBUG` | Set to `1` for debug mode | `0` |
