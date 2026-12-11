# Flask Account Portal

A Flask web application with user registration, separate user and admin login portals, role-based access control, an admin password-reset panel, and a persistent SQLite database.

## Features

- **User Registration (`/create_user`)**: Creates regular user accounts with hashed passwords stored in a persistent SQLite database (`app.db`).
- **User Login (`/login`) & Dashboard (`/user`)**: Authenticates regular users and redirects them to `/user`.
- **Admin Login (`/admin_login`) & Dashboard (`/admin`)**: Authenticates administrators and redirects them to `/admin`, which displays registered users and links to the password-reset panel.
- **Admin Password Reset (`/admin/reset_password`)**: Protected admin-only page to reset any user's password.
- **Security**: Password hashing via Werkzeug, CSRF protection via Flask-WTF, session management via Flask-Login, HTTPOnly/SameSite cookies, and security headers.

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```
   The app will start at `http://127.0.0.1:5000` and automatically initialize the persistent SQLite database at `app.db`.

## Default Admin Account

On first startup, if no admin account exists in the database, one is seeded automatically:

- **Username**: `admin` (override with `ADMIN_USERNAME`)
- **Password**: `Admin123!` (override with `ADMIN_PASSWORD`)

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `SECRET_KEY` | Auto-generated in `.secret_key` | Flask session/CSRF secret key |
| `DATABASE_URL` | `sqlite:///<project_dir>/app.db` | SQLAlchemy database URI |
| `ADMIN_USERNAME` | `admin` | Initial admin username |
| `ADMIN_PASSWORD` | `Admin123!` | Initial admin password |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` when serving over HTTPS |
| `FLASK_DEBUG` | `false` | Set `true` for debug mode |
| `PORT` | `5000` | Server listening port |

## Running Tests

```bash
python -m unittest discover -v
```
