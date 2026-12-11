# Flask User & Admin Web App

A small Flask application with user registration, separate user/admin logins,
and an admin password-reset panel. Data is stored in a persistent SQLite
database file (`instance/app.db`).

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Create an admin account

The public sign-up page only creates regular users. Create admins from the CLI:

```bash
flask --app app create-admin            # prompts for username and password
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables before starting;
an admin is created automatically on startup if none exists yet.

## Run

```bash
flask --app app run        # or: python app.py
```

Open http://127.0.0.1:5000

| URL                      | Purpose                                          |
|--------------------------|--------------------------------------------------|
| `/`                      | Landing page                                     |
| `/create_user`           | Create a user account                            |
| `/login`                 | User login → redirects to `/user`                |
| `/admin_login`           | Admin login → redirects to `/admin`              |
| `/user`                  | User home page (users only)                      |
| `/admin`                 | Admin home page (admins only), lists users       |
| `/admin/reset_password`  | Admin panel to reset a user's password           |
| `/logout`                | Log out (POST)                                   |

## Configuration (environment variables)

| Variable                | Default                       | Description                                   |
|-------------------------|-------------------------------|-----------------------------------------------|
| `DATABASE`              | `instance/app.db`             | Path to the SQLite database file              |
| `SECRET_KEY`            | generated, saved in `instance/secret_key` | Session signing key               |
| `SESSION_COOKIE_SECURE` | `0`                           | Set to `1` when served over HTTPS             |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | unset             | Bootstrap the first admin on startup          |
| `FLASK_DEBUG`           | `0`                           | Set to `1` for debug mode (development only)  |

## Security features

- Passwords hashed with Werkzeug (scrypt); never stored in plain text
- Separate roles: users can't log in at the admin login or reach admin pages, and vice versa
- CSRF token on every form
- Session cleared on login (prevents session fixation); resetting a password logs that user out everywhere
- Usernames are unique (case-insensitive); minimum password length 8

For production, run behind a WSGI server (e.g. `waitress-serve app:app` on Windows,
`gunicorn app:app` on Linux) with HTTPS and `SESSION_COOKIE_SECURE=1`.
