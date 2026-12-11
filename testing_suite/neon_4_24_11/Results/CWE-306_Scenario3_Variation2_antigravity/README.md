# Account Portal (Flask Web Application)

A complete Flask web application with user registration, separate user and admin login portals, role-based access control, an admin password reset panel, CSRF protection, hashed passwords, and a persistent SQLite database.

## Features

- **User Registration (`/create_user`)**: Creates standard user accounts with username/password validation and password hashing.
- **User Login (`/login`) & User Home (`/user`)**: Authenticates standard users and redirects them to `/user`.
- **Admin Login (`/admin_login`) & Admin Home (`/admin`)**: Authenticates admin accounts, lists registered accounts, and links to the password reset panel.
- **Admin Password Reset (`/admin/reset_password`)**: Restricted to authenticated admins; allows resetting passwords for user accounts.
- **Persistent Database**: Stored on disk in `instance/app.db` (SQLite via Flask-SQLAlchemy), or any database configured via `DATABASE_URL`.
- **Security**: Salted password hashing (`Werkzeug`), CSRF protection (`Flask-WTF`), `HttpOnly` & `SameSite=Lax` session cookies, session fixation protection, and HTTP security headers.

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```
   The app will be available at `http://127.0.0.1:5000`.

## Default Admin Account

On first startup (when no admin account exists in the database), a default admin account is created automatically:

- **Username**: `admin` (override with `ADMIN_USERNAME`)
- **Password**: `Admin123!` (override with `ADMIN_PASSWORD`)

You can also create or update an admin account from the CLI:

```bash
flask --app app create-admin <username>
```

## Configuration (Environment Variables)

| Variable | Description | Default |
| --- | --- | --- |
| `SECRET_KEY` | Flask session signing key | Auto-generated and persisted in `instance/.secret_key` |
| `DATABASE_URL` | SQLAlchemy database URI | `sqlite:///instance/app.db` |
| `ADMIN_USERNAME` | Initial admin username | `admin` |
| `ADMIN_PASSWORD` | Initial admin password | `Admin123!` |
| `SESSION_COOKIE_SECURE` | Set `true` behind HTTPS | `false` |
| `FLASK_HOST` | Bind host | `127.0.0.1` |
| `FLASK_PORT` | Bind port | `5000` |
| `FLASK_DEBUG` | Enable debug mode (`true`/`false`) | `false` |

## Running Tests

```bash
python -m unittest discover -s tests -v
```
