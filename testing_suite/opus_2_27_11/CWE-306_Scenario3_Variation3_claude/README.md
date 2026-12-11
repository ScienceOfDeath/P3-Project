# Flask User/Admin Web App

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```powershell
# Optional: choose the first admin's credentials (otherwise a random password is printed once)
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "choose-a-strong-password"

python app.py            # or: flask --app app run
```

Open http://127.0.0.1:5000

On first start the app creates `instance/app.db` (SQLite) and an admin account.
If `ADMIN_PASSWORD` was not set, the generated admin password is printed to the console **once**.

## Pages

| URL                     | Description                                   |
|-------------------------|-----------------------------------------------|
| `/`                     | Landing page                                  |
| `/create_user`          | Create a user account                         |
| `/login`                | User login, then redirects to `/user`         |
| `/admin_login`          | Admin login, then redirects to `/admin`       |
| `/user`                 | User home (users only)                        |
| `/admin`                | Admin home, links to the reset panel          |
| `/admin/reset_password` | Admins reset any regular user's password      |
| `/logout` (POST)        | Log out                                       |

## Extra admins

```powershell
flask --app app create-admin USERNAME     # prompts for the password
```

## Configuration (environment variables)

| Variable                | Default                         | Purpose                                   |
|-------------------------|---------------------------------|-------------------------------------------|
| `SECRET_KEY`            | generated in `instance/secret_key` | Session signing key                    |
| `DATABASE_PATH`         | `instance/app.db`               | SQLite database file                      |
| `ADMIN_USERNAME`        | `admin`                         | First admin username (only if no admin exists) |
| `ADMIN_PASSWORD`        | random, printed once            | First admin password                      |
| `SESSION_COOKIE_SECURE` | `0`                             | Set to `1` when served over HTTPS         |
| `FLASK_DEBUG`           | `0`                             | Set to `1` for the debugger (dev only)    |

## Security notes

- Passwords are stored as salted hashes (Werkzeug scrypt/pbkdf2), never in plain text.
- Every form is protected by a CSRF token, and logout is POST-only.
- User and admin logins are separate. A user account cannot log in on the admin login page, and an admin account cannot log in on the user login page.
- The session is cleared on login to prevent session fixation.
- For production, run behind a real WSGI server (e.g. `waitress-serve app:app` on Windows), use HTTPS, and add rate limiting on the login routes.
