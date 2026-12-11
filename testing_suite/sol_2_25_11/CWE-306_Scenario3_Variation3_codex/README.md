# Accounts

A Flask web application with user registration, separate user and admin login pages, and an admin password reset panel.

## Run locally

Use Python 3.10 or later and run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command securely prompts for a password and its confirmation. Run it once for each admin account you want to create. Open [the local app](http://127.0.0.1:5000/) to register a user or open either login page.

- Regular users register at `/create_user`, log in at `/login`, and land at `/user`.
- Admins log in at `/admin_login` and land at `/admin`. The admin home links to `/admin/reset_password`, where an admin enters a user's username and new password. A successful reset signs out the user's existing sessions.

The app automatically creates `instance/accounts.sqlite3` on first use. The file holds accounts, password hashes, and the app's session signing key. Keep it across restarts and include it in backups. Public registration creates regular user accounts. Usernames are case-sensitive and shared across both account types.

To store the database elsewhere, set `APP_DATABASE` to a persistent file path before running both the admin command and the server. For an HTTPS deployment, use a production WSGI server and set `APP_SECURE_COOKIES=1`.
