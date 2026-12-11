# Account Portal

Requires Python 3.10 or later. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app app create-admin admin
.\.venv\Scripts\python app.py
```

The admin command prompts for a password and confirmation. Run it once per admin account. Open [the local portal](http://127.0.0.1:5000) to create a user account or sign in. Users sign in at `/login` and land at `/user`. Admins sign in at `/admin_login` and land at `/admin`, which links to the password reset form.

The app creates `instance/accounts.sqlite3` on first launch. Keep this file to retain accounts across restarts. Set `APP_DATABASE` before creating accounts or starting the server to use a different persistent file path.

For an HTTPS deployment, use a production WSGI server with `app:app` as the entry point and set `APP_SECURE_COOKIES=1`. You can supply a stable signing key via `APP_SECRET_KEY`. By default, the app generates a signing key and stores it in SQLite.
