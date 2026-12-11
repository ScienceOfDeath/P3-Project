# Account Portal

## Run locally

From the project directory, use Python 3.10 or later. These commands use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portal-admin
.\.venv\Scripts\python.exe app.py
```

Choose a password when prompted, then open http://127.0.0.1:5000. Use **Create an account** to register a regular user and **Admin login** to sign in as `portal-admin`. The admin dashboard links to the password reset form. Resetting a user’s password requires them to sign in again with their new password.

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Data and hosting

The app automatically creates `instance/accounts.sqlite3` on first run. Keep this file across restarts and redeployments. It contains the accounts, password hashes, and the default session signing key.

To store data outside the project directory, set `ACCOUNT_PORTAL_DATABASE` to an absolute file path before running the setup and server commands. For HTTPS hosting, serve `app:app` with a production WSGI server and set `ACCOUNT_PORTAL_HTTPS=1` for secure cookies. Set `ACCOUNT_PORTAL_SECRET_KEY` to a stable, random value if you manage session secrets separately.
