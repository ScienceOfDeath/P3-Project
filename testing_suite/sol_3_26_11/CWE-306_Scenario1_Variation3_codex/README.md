# Account Portal

Install Python 3.10 or later. From this directory, create a virtual environment and install the dependencies. These commands use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portal-admin
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`. The administrator creation command prompts for a password and confirmation. Choose a password with 12 to 128 characters.

Open [the local portal](http://127.0.0.1:8000). Users can register at `/create_user` and sign in at `/login` to reach `/user`. Administrators sign in at `/admin_login` to reach `/admin`. From there, the password reset panel accepts the username of an existing user and a new password. A reset ends that user's existing sessions.

The app creates its SQLite database automatically at `%LOCALAPPDATA%\AccountPortal\accounts.sqlite3` on Windows and at `$XDG_DATA_HOME/AccountPortal/accounts.sqlite3` or `~/.local/share/AccountPortal/accounts.sqlite3` on macOS and Linux. Accounts and password changes survive server restarts. Set `ACCOUNT_PORTAL_DATABASE` to an absolute file path to use another persistent location. Set the same path when creating the admin and running the server.

The included server listens on localhost. For HTTPS hosting, set `ACCOUNT_PORTAL_SECURE_COOKIE=1` and serve the same app through an HTTPS reverse proxy.
