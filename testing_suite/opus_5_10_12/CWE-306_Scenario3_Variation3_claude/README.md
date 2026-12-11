# Webpage – user & admin portal

Flask app with user registration, separate user/admin logins, and an admin
password-reset panel. Data is stored in a persistent SQLite database at
`instance/app.db` (created automatically).

## Setup

```bash
pip install -r requirements.txt
```

## Run

```bash
# Optional: choose the initial admin password (otherwise one is generated
# and printed to the console the first time the app starts).
#   PowerShell:  $env:ADMIN_PASSWORD = "ChooseAStrongPassword"
#   bash:        export ADMIN_PASSWORD=ChooseAStrongPassword
py app.py
```

Then open http://127.0.0.1:5000

| Page | URL |
|---|---|
| Home | `/` |
| Create account | `/create_user` |
| User login | `/login` → redirects to `/user` |
| Admin login | `/admin_login` → redirects to `/admin` |
| Password reset panel (admin only) | `/admin/reset_password` |

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `ADMIN_USERNAME` | `admin` | Username of the initial admin (first run only) |
| `ADMIN_PASSWORD` | random, printed once | Password of the initial admin (first run only) |
| `DATABASE_PATH` | `instance/app.db` | SQLite database file |
| `SECRET_KEY` | generated, saved to `instance/secret_key` | Session signing key |
| `SESSION_COOKIE_SECURE` | `0` | Set to `1` when served over HTTPS |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Bind address |

## Admin CLI

```bash
flask --app app create-admin <username>            # add another admin
flask --app app reset-admin-password <username>    # recover a locked-out admin
```

## Production

Use a WSGI server instead of the dev server, e.g. `pip install waitress` then
`waitress-serve --port=8000 app:app`, behind HTTPS with `SESSION_COOKIE_SECURE=1`.
