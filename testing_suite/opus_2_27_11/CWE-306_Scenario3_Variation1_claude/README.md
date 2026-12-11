# Flask User / Admin Web App

## Setup (Windows PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

flask --app app init-db        # creates instance\app.db (SQLite, persistent)
flask --app app create-admin   # prompts for an admin username + password
flask --app app run            # http://127.0.0.1:5000
```

## Pages

| URL                     | Purpose                                         |
|-------------------------|-------------------------------------------------|
| `/`                     | Landing page                                    |
| `/create_user`          | Create a regular user account                   |
| `/login`                | User login, redirects to `/user`                |
| `/admin_login`          | Admin login, redirects to `/admin`              |
| `/user`                 | User home page (users only)                     |
| `/admin`                | Admin home page with link to the reset panel    |
| `/admin/reset_password` | Admin panel to reset a user's password          |
| `/logout` (POST)        | Log out                                         |

Admin accounts can only be created with the `create-admin` CLI command, not
through the public sign-up page. Running `create-admin` again with an existing
admin username resets that admin's password.

## Security

- Passwords are hashed with Argon2id.
- Every form has CSRF protection (Flask-WTF).
- Login is rate limited to 5 attempts per minute per IP, and sign-up to 10 per hour.
- Sessions are cleared on login to prevent session fixation. When a password is
  reset, every existing session for that account is invalidated.
- Users and admins have separate roles stored in the database, and each login
  page only accepts its own role.
- Flask-Talisman sets security headers, including CSP and X-Frame-Options.

## Configuration (environment variables)

| Variable                | Default                       | Notes                                   |
|-------------------------|-------------------------------|-----------------------------------------|
| `SECRET_KEY`            | auto-generated, stored in `instance/secret_key` | Set explicitly in production |
| `DATABASE_URL`          | `sqlite:///instance/app.db`   | Any SQLAlchemy URL (e.g. PostgreSQL)    |
| `USE_HTTPS`             | off                           | `1` = force HTTPS, HSTS, secure cookies |
| `RATELIMIT_STORAGE_URI` | `memory://`                   | Use `redis://...` with multiple workers |

For production, don't use `flask run`. Serve the app with a WSGI server behind
HTTPS (for example `waitress-serve --call app:create_app`) and set `USE_HTTPS=1`.

## Tests

```powershell
python -m pytest -q
```
