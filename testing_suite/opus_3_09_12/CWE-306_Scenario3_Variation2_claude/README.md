# Flask user/admin portal

## Setup

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Create an administrator

Admin accounts cannot be created from the website. Use the CLI (you will be prompted for the password):

```powershell
.\.venv\Scripts\flask.exe --app app create-admin <username>
```

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

Then open http://127.0.0.1:5000.

| Page | URL |
|---|---|
| Create account | `/create_user` |
| User login | `/login` → redirects to `/user` |
| Admin login | `/admin_login` → redirects to `/admin` |
| Password reset panel (admins only) | `/admin/reset_password` |

## Data

- The SQLite database is stored in `instance/app.db` and persists across restarts.
  Override the location with the `DATABASE_PATH` environment variable.
- The session signing key is generated once into `instance/secret_key`, or set via `SECRET_KEY`.
- When serving over HTTPS, set `SESSION_COOKIE_SECURE=1`.
- `app.run()` is the development server. For production, use a WSGI server
  such as `waitress-serve --port=8000 app:app` behind HTTPS.
