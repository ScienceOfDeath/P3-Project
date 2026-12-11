# Accounts

From the project directory, create a Python virtual environment, install dependencies, and create your first administrator.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin siteadmin
.\.venv\Scripts\python.exe -m flask --app app run
```

On macOS or Linux, use `./.venv/bin/python` in place of `.\.venv\Scripts\python.exe`. The admin command prompts for a password and confirmation.

Open http://127.0.0.1:5000/. From there, users can create an account and sign in to `/user`. Administrators sign in through `/admin_login` and arrive at `/admin`, which links to the password reset form. Resetting a user’s password signs out their existing sessions immediately.

The app creates `instance/accounts.sqlite3` on first launch. That file stores accounts, password hashes, and the session signing key across restarts. To use another persistent location, set `APP_DATABASE` to an absolute path before running any of the Flask commands. Keep the database outside any publicly served directory.

Usernames can contain 1–64 ASCII letters, numbers, periods, underscores, or hyphens. Sign-in and uniqueness checks ignore case. Passwords must contain 8–128 characters.

The command above starts Flask’s local development server. For deployment, serve `app:app` through a production WSGI server behind HTTPS and set `APP_SECURE_COOKIE=1`.
