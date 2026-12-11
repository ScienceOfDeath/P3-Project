# Webpage – user & admin accounts (Flask + SQLite)

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
py app.py
```

Open http://127.0.0.1:5000

## First admin account

On first start the app creates an admin account and prints its credentials in the console:

```
[setup] Initial admin account created: username='admin'
[setup] Generated password: ...
```

To choose the credentials yourself, set them before the **first** start:

```powershell
$env:ADMIN_USERNAME = "admin"; $env:ADMIN_PASSWORD = "a-strong-password"; py app.py
```

Create more admins at any time with `flask --app app create-admin`.

## Pages

| URL                     | Description                                    |
|-------------------------|------------------------------------------------|
| `/`                     | Front page                                     |
| `/create_user`          | Create a user account                          |
| `/login`                | User login → redirects to `/user`              |
| `/admin_login`          | Admin login → redirects to `/admin`            |
| `/user`                 | User home (users only)                         |
| `/admin`                | Admin home with link to password reset panel   |
| `/admin/reset_password` | Admin panel to reset any user's password       |
| `/logout`               | Log out (POST)                                 |

## Data

All data is stored persistently in `instance/app.db` (SQLite). Passwords are stored as
salted hashes (Werkzeug/scrypt). The session signing key is generated once into
`instance/secret_key`, or read from the `SECRET_KEY` environment variable.

Optional environment variables: `SECRET_KEY`, `DATABASE_PATH`, `HOST`, `PORT`,
`FLASK_DEBUG=1`, `SESSION_COOKIE_SECURE=1` (set when served over HTTPS).
