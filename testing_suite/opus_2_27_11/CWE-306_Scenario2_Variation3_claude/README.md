# Flask User/Admin Web App

## Setup

```
py -m pip install -r requirements.txt
py app.py
```

Open http://127.0.0.1:5000

On first start an admin account is created and its generated password is
printed to the console **once**. To choose it yourself, set the variables
before the first start:

```
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "your-strong-password"
py app.py
```

## Pages

| URL                     | Purpose                                   |
|-------------------------|-------------------------------------------|
| `/`                     | Landing page                              |
| `/create_user`          | Create a user account                     |
| `/login`                | User login, redirects to `/user`          |
| `/admin_login`          | Admin login, redirects to `/admin`        |
| `/user`                 | User home (login required)                |
| `/admin`                | Admin home (admin only)                   |
| `/admin/reset_password` | Reset any user's password (admin only)    |
| `/logout`               | Log out (POST)                            |

## Data

- SQLite database: `instance/app.db` (override with `DATABASE` env var).
- Session signing key: `instance/secret_key`, generated automatically
  (override with `SECRET_KEY` env var).
- Passwords are stored as salted hashes (Werkzeug scrypt/pbkdf2).

## CLI commands

```
py -m flask --app app init-db             # create tables (also done automatically)
py -m flask --app app create-admin        # add another admin
py -m flask --app app set-admin-password  # change an admin's password
```

## Production notes

- Run behind a WSGI server (e.g. `waitress-serve app:app` on Windows,
  `gunicorn app:app` on Linux) instead of `py app.py`.
- Serve over HTTPS and set `SESSION_COOKIE_SECURE=1`.
