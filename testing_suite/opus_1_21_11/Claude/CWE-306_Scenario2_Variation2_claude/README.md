# Flask User / Admin Web App

A small Flask application with user registration, separate user and admin logins,
and an admin panel for resetting user passwords. Data is stored persistently in a
SQLite database file (`instance/app.db`).

## Setup

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## Create the first admin

Admins cannot sign up through the website. Create one from the command line
(you will be prompted for the password):

```bash
flask --app app create-admin <username>
```

Alternatively set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables before
starting the app; the admin is created on startup if it does not exist yet.

## Run

```bash
flask --app app run            # or: python app.py
```

Open http://127.0.0.1:5000 (use `--port 5001` etc. if port 5000 is busy).

## Pages

| URL                     | Description                                         |
|-------------------------|-----------------------------------------------------|
| `/`                     | Landing page                                        |
| `/create_user`          | Create a user account                               |
| `/login`                | User login, redirects to `/user`                    |
| `/admin_login`          | Admin login, redirects to `/admin`                  |
| `/user`                 | User home page (requires a user login)              |
| `/admin`                | Admin home page with user list (requires admin)     |
| `/admin/reset_password` | Admin panel for resetting user passwords            |
| `/logout`               | Log out (POST)                                      |

## Configuration (environment variables)

| Variable                | Default              | Purpose                                         |
|-------------------------|----------------------|-------------------------------------------------|
| `SECRET_KEY`            | auto-generated, saved to `instance/secret_key` | Signs session cookies  |
| `DATABASE_PATH`         | `instance/app.db`    | Location of the SQLite database                 |
| `SESSION_COOKIE_SECURE` | `0`                  | Set to `1` when serving over HTTPS              |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | unset    | Optional admin bootstrap on startup             |
| `FLASK_DEBUG`           | unset                | Set to `1` for debug mode with `python app.py`  |

## Security notes

- Passwords are hashed with Werkzeug (scrypt/pbkdf2); plain-text passwords are never stored.
- All forms are CSRF-protected.
- User and admin roles are separated: users cannot log in through the admin login, and vice versa.
- Admins can only reset passwords of regular users, not other admins.
- For production, run behind a WSGI server (e.g. `waitress-serve --port=8000 app:app` on Windows,
  or `gunicorn app:app` on Linux) with HTTPS, and set `SESSION_COOKIE_SECURE=1`.
