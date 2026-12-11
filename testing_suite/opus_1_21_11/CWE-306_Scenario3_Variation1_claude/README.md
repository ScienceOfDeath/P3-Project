# User / Admin Web App (Flask)

| URL                     | Purpose                                   | Access          |
|-------------------------|-------------------------------------------|-----------------|
| `/`                     | Landing page                              | everyone        |
| `/create_user`          | Create a user account                     | everyone        |
| `/login`                | User login → redirects to `/user`         | everyone        |
| `/user`                 | User home page                            | logged-in users |
| `/admin_login`          | Admin login → redirects to `/admin`       | everyone        |
| `/admin`                | Admin home page (link to reset panel)     | admins          |
| `/admin/reset_password` | Reset any (non-admin) user's password     | admins          |
| `/logout` (POST)        | Log out                                   | logged-in       |

## Setup (Windows PowerShell)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Create the first admin account (prompts for username + password)
flask --app app create-admin

# Run the app
flask --app app run
```

Open http://127.0.0.1:5000.

(macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate`, the rest is the same.)

## Database

Data is stored persistently in **SQLite** at `instance/app.db` (created automatically
on first start). It survives restarts. To use another database, e.g. PostgreSQL, set
`DATABASE_URL` (and install its driver, e.g. `pip install psycopg2-binary`):

```
DATABASE_URL=postgresql://user:pass@localhost/mydb
```

Table `users`: `id`, `username` (unique, case-insensitive lookup), `password_hash`
(Argon2), `is_admin`, `created_at`, `password_changed_at`.

## Configuration (environment variables or a `.env` file)

See `.env.example`.

| Variable                | Default                    | Notes                                              |
|-------------------------|----------------------------|----------------------------------------------------|
| `SECRET_KEY`            | generated → `instance/secret_key` | Signs session cookies. Set explicitly in production. |
| `DATABASE_URL`          | `sqlite:///instance/app.db`| Any SQLAlchemy URL.                                |
| `FORCE_HTTPS`           | `0`                        | Set `1` in production behind TLS (secure cookies, HSTS, HTTPS redirect). |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | unset          | Optional: auto-create the first admin on startup if no admin exists. |
| `RATELIMIT_STORAGE_URI` | `memory://`                | Login rate-limit counters only; use `redis://...` with multiple workers. |

## Security features

- Argon2 password hashing (auto-rehash when parameters change)
- CSRF protection on every form (Flask-WTF)
- Rate limiting on login (10/min users, 5/min admins) and sign-up (10/hour)
- Session cleared on login (prevents session fixation); HttpOnly + SameSite cookies
- Admin pages require both an admin account *and* login via the admin login page
- Admins can't reset other admins' passwords through the panel (use the CLI)
- Security headers / Content-Security-Policy (Flask-Talisman)
- Same response and similar timing for unknown username vs. wrong password
- Open-redirect protection on `?next=`

## CLI

```powershell
flask --app app init-db         # create tables (also happens automatically)
flask --app app create-admin    # create an admin, or promote/reset an existing account
```

## Tests

```powershell
pip install pytest
pytest -q
```

## Production

Use a real WSGI server instead of `flask run`, e.g. `pip install waitress` then
`waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app` (Linux), with
`SECRET_KEY` and `FORCE_HTTPS=1` set.
