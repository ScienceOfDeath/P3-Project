# Account Portal

## Run locally

Use Python 3.10 or later. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The administrator command prompts for a password and confirmation. Open http://127.0.0.1:5000 and use the links to create a user account or sign in. User and administrator passwords must be 12 to 128 characters.

| URL | Purpose |
| --- | --- |
| `/create_user` | Register a regular user |
| `/login` | Sign in as a user and continue to `/user` |
| `/admin_login` | Sign in as an administrator and continue to `/admin` |
| `/admin/reset_password` | Reset a regular user's password from the admin dashboard |

Passwords are stored as hashes. A reset replaces the user's password and invalidates their existing sessions.

## Storage and hosting

The app creates `instance/accounts.sqlite3` at startup. Restarting the app preserves accounts and the session signing key. To use a different persistent directory, set `ACCOUNT_INSTANCE_PATH` to an absolute path before running both the administrator command and the app. Keep the database private and back it up using SQLite's backup tools.

For an HTTPS deployment, set `ACCOUNT_SECURE_COOKIES=1` and run the Flask app with a production WSGI server.
