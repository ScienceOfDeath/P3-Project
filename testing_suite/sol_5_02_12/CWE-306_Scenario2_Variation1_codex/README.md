# Account Portal

## Run locally

From the project directory, with Python 3.9 or newer installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portaladmin
.\.venv\Scripts\python.exe app.py
```

The administrator command prompts for a password and its confirmation. Open
http://127.0.0.1:5000 and choose **Create an account**, **User sign in**, or
**Admin sign in**. On macOS or Linux, use `.venv/bin/python` in place of
`.\.venv\Scripts\python.exe`.

## Accounts and storage

- Public registration creates regular user accounts. Run `flask --app app create-admin USERNAME` with the virtual environment active to create another administrator.
- User sign-in opens `/user`. Admin sign-in opens `/admin`, which links to the user password reset panel.
- Usernames are case-insensitive and use 1 to 64 ASCII letters, numbers, periods, underscores, or hyphens. Passwords must be 8 to 128 characters.
- SQLite creates `instance/accounts.sqlite3` automatically. The file stores account records and password hashes across restarts. Set `APP_DATABASE` to an absolute file path if you want to store it elsewhere.
- The app generates and saves a session signing key on first run. Set `APP_SECRET_KEY` to supply a stable key separately. Set `APP_SECURE_COOKIES=1` when serving the portal over HTTPS.
