# Account Portal

## Run locally

Use Python 3.10 or later. From the project directory, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts you to enter and confirm a password. Run it once per admin account. Open [the portal](http://127.0.0.1:5000/) after starting the server. On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Account flows

- Create a regular user account at `/create_user`, then sign in at `/login` to open `/user`.
- Sign in as an administrator at `/admin_login` to open `/admin`.
- Select **Reset a user's password** on the admin dashboard. Enter the regular user's username and a new password. The new password takes effect immediately and signs the user out of existing sessions.

## Persistent storage

The application creates `instance/accounts.sqlite3` on first use. Keep this file across restarts to retain accounts, password hashes, and the automatically generated session signing key.

Set `ACCOUNT_DATABASE` to an absolute SQLite file path to put the database in another persistent directory. Set it before running the admin command and the server so they use the same database. When serving the app over HTTPS, set `ACCOUNT_HTTPS=1` to enable secure session cookies. You can supply your own stable signing key with `ACCOUNT_SECRET_KEY`.
