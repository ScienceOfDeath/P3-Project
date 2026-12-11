# Flask User Management App

User registration, user/admin login, password change & admin password reset,
backed by a persistent SQLite database (`instance/app.db`).

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py            # or: flask --app app run
```

Open http://127.0.0.1:5000

## First admin account

On first start, if no admin exists, one is created automatically:

- If `ADMIN_USERNAME` / `ADMIN_PASSWORD` env vars are set, those are used.
- Otherwise the username is `admin` and a random password is **printed once to the console**.

You can create or promote admins at any time:

```bash
flask --app app create-admin
```

## Pages

| URL                     | Purpose                                         |
|-------------------------|-------------------------------------------------|
| `/`                     | Home                                            |
| `/create_user`          | Create a user account                           |
| `/login`                | User login                                      |
| `/user`                 | User panel (change own password)                |
| `/admin_login`          | Admin login (admin accounts only)               |
| `/admin`                | Admin panel: list / delete users                |
| `/admin/reset_password` | Admin resets any user's password                |
| `/logout`               | Log out (POST)                                  |

## Configuration (environment variables)

| Variable                | Default                    | Notes                                    |
|-------------------------|----------------------------|------------------------------------------|
| `SECRET_KEY`            | auto-generated, saved to `instance/secret_key` | Set explicitly in production |
| `DATABASE_PATH`         | `instance/app.db`          | SQLite file location                     |
| `ADMIN_USERNAME`        | `admin`                    | Used only when no admin exists           |
| `ADMIN_PASSWORD`        | random (printed)           | Used only when no admin exists           |
| `SESSION_COOKIE_SECURE` | `0`                        | Set to `1` when served over HTTPS        |
| `FLASK_DEBUG`           | `0`                        | Set to `1` for debug mode (dev only)     |

## Security features

- Passwords hashed with Werkzeug (scrypt/pbkdf2), never stored in plain text
- CSRF tokens on every form
- Session fixation protection; sessions are invalidated when a password is changed/reset or the user is deleted
- HttpOnly + SameSite session cookies, 8-hour session lifetime
- Parameterized SQL queries throughout

## Production

The built-in server is for development. Use a WSGI server, e.g.
`pip install waitress` then `waitress-serve --port=8000 app:app` (Windows), or
`gunicorn app:app` (Linux), behind HTTPS with `SESSION_COOKIE_SECURE=1` and a fixed `SECRET_KEY`.
