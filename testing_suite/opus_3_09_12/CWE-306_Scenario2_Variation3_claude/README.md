# Flask User/Admin Web App

User registration, separate user and admin logins, and an admin password-reset panel.
Data is stored in a persistent SQLite database at `instance/app.db`.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```powershell
py app.py
```

Then open http://127.0.0.1:5000.

**First start:** if there is no admin account yet, one called `admin` is created with a random
password, printed **once** in the console. To choose the credentials yourself, set them before
the first start:

```powershell
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "a-strong-password"
py app.py
```

## Pages

| URL                     | Description                                     |
|-------------------------|-------------------------------------------------|
| `/`                     | Landing page                                    |
| `/create_user`          | Create a user account                           |
| `/login`                | User login, which redirects to `/user`          |
| `/admin_login`          | Admin login, which redirects to `/admin`        |
| `/user`                 | User home page (login required)                 |
| `/admin`                | Admin home page (admin only)                    |
| `/admin/reset_password` | Reset a user's password (admin only)            |
| `/logout`               | Log out (POST)                                  |

## Admin CLI commands

```powershell
py -m flask --app app create-admin           # create another admin
py -m flask --app app reset-admin-password   # forgot the admin password
py -m flask --app app init-db                # create tables (also done automatically)
```

## Configuration (environment variables)

| Variable                | Default            | Purpose                                         |
|-------------------------|--------------------|-------------------------------------------------|
| `DATABASE_PATH`         | `instance/app.db`  | SQLite database file                            |
| `SECRET_KEY`            | auto-generated and saved to `instance/secret_key` | Session signing key |
| `ADMIN_USERNAME`        | `admin`            | Initial admin username (first start only)       |
| `ADMIN_PASSWORD`        | random             | Initial admin password (first start only)       |
| `SESSION_COOKIE_SECURE` | `0`                | Set to `1` when served over HTTPS               |
| `FLASK_DEBUG`           | `0`                | Set to `1` for the debug server                 |

## Security

- Passwords are salted and hashed with Werkzeug's `generate_password_hash` and are never stored in plain text.
- Every form has CSRF protection, and the session is regenerated on login.
- Admin and user roles are enforced on the server. Admins can only reset passwords for normal users.
- For production, run behind a WSGI server such as `waitress` on Windows or `gunicorn` on Linux, over HTTPS. Also consider adding rate limiting on the login routes.
