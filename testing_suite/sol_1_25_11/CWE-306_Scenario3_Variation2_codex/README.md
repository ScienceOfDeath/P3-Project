# Account Portal

Use Python 3.9 or newer. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and asks you to confirm it. Run it once for each administrator you want to add. Create your administrator before sharing the registration page so the username is reserved.

Open [the portal](http://127.0.0.1:5000/). Users can create accounts at `/create_user` and sign in at `/login` to reach `/user`. Administrators sign in at `/admin_login` to reach `/admin`, which links to the password reset form. A reset signs the selected user out of existing sessions.

## Storage

The app creates `instance/accounts.sqlite3` on first use. It stores accounts, password hashes, and the session signing key. Keep this file when restarting or updating the app. To use another location, set `ACCOUNT_PORTAL_DATABASE` to an absolute file path before running both the admin command and the server. On a hosted service, put this file on a persistent volume.

## Serving over HTTPS

For hosting behind an HTTPS reverse proxy, set `ACCOUNT_PORTAL_SECURE_COOKIE=1` and point the proxy at a local Waitress listener.

```powershell
$env:ACCOUNT_PORTAL_SECURE_COOKIE = "1"
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 --call app:create_app
```
