# Flask User / Admin Web App

Flask app with user registration, separate user and admin logins, and an admin password-reset panel.
Data is stored in a persistent SQLite database at `instance/app.db`.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
py app.py
```

Open http://127.0.0.1:5000

## First admin account

On first start, if no admin exists, one is created automatically:

* If `ADMIN_USERNAME` / `ADMIN_PASSWORD` environment variables are set, those are used.
* Otherwise the username is `admin`, and a random password is **printed once to the console**.

You can add more admins (or promote an existing user and set a new password) at any time:

```powershell
flask --app app create-admin <username>                  # prompts for password
flask --app app create-admin <username> --password <pw>  # non-interactive
```

## Pages

| URL                     | Description                                       |
|-------------------------|---------------------------------------------------|
| `/`                     | Landing page                                      |
| `/create_user`          | Create a user account                             |
| `/login`                | User login, redirects to `/user`                  |
| `/admin_login`          | Admin login (admins only), redirects to `/admin`  |
| `/user`                 | User home page (login required)                   |
| `/admin`                | Admin home page with link to the reset panel      |
| `/admin/reset_password` | Reset passwords for regular users (admin only)    |
| `/logout`               | Log out (POST)                                    |

## Configuration (environment variables)

| Variable                | Default                       | Purpose                                     |
|-------------------------|-------------------------------|---------------------------------------------|
| `SECRET_KEY`            | random, saved in `instance/secret_key` | Session signing key                |
| `DATABASE_PATH`         | `instance/app.db`             | SQLite database file                        |
| `ADMIN_USERNAME`        | `admin`                       | Initial admin username (first start only)   |
| `ADMIN_PASSWORD`        | random                        | Initial admin password (first start only)   |
| `SESSION_COOKIE_SECURE` | `0`                           | Set to `1` when served over HTTPS           |
| `HOST` / `PORT`         | `127.0.0.1` / `5000`          | Bind address for `py app.py`                |
| `FLASK_DEBUG`           | off                           | Set to `1` for the debug server (dev only)  |

## Security notes

* Passwords are hashed with Werkzeug (scrypt); plain-text passwords are never stored.
* All forms are CSRF-protected; sessions are rotated on login.
* Cookies are HttpOnly and SameSite=Lax; security headers (CSP, X-Frame-Options, etc.) are set.
* For production use a WSGI server (e.g. `waitress-serve app:app`) behind HTTPS.
* Keep the `instance/` folder out of version control (already in `.gitignore`).
