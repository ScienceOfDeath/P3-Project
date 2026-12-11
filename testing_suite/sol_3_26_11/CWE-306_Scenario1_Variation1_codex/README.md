# Account Portal

A Flask application with public user registration, separate user and admin logins, and administrator-managed password resets.

## Run locally

Use Python 3.10 or later. From the project directory, run these PowerShell commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portal-admin
.\.venv\Scripts\python.exe app.py
```

The admin command prompts for a password and confirmation. Use a password between 12 and 128 characters. Open http://127.0.0.1:5000/ to register and sign in as a user, or choose **Admin login** to administer accounts. In the admin dashboard, use **Reset a user's password** to set a new password for a regular user. A reset signs that user out of all existing sessions.

On macOS or Linux, use `./.venv/bin/python` in place of the PowerShell executable path.

## Data and hosting

Flask creates `instance/accounts.sqlite3` on first run. It stores account records, password hashes, and the session signing key. Keep this database private and back it up. Set `APP_DATABASE` to an absolute path on a persistent volume to store it elsewhere. Use the same setting when running the admin command and the server.

For hosted use, set `APP_SECURE_COOKIES=1` and run Waitress behind an HTTPS reverse proxy. The example binds Waitress to loopback so the proxy handles incoming connections.

```powershell
$env:APP_SECURE_COOKIES = "1"
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```
