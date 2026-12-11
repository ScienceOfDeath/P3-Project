# Account portal

Use Python 3.10 or newer. From the project directory on Windows, create a virtual environment, install the dependencies, create the first admin, and start the local server.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and confirmation. On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the local portal](http://127.0.0.1:5000/). Create a regular account at `/create_user` and sign in at `/login` to reach `/user`. Admins use `/admin_login` to reach `/admin`. From there, open **Reset a user’s password**, enter the regular account’s username and a new password, and submit the form. The new password takes effect immediately and the user’s existing sessions expire.

SQLite creates `instance/accounts.sqlite3` on first startup. Keep that file to retain accounts and the session signing key across restarts. Set `ACCOUNT_DATABASE` before running the admin command and the server if you need a different file location.

The commands above run Flask’s local development server. For a hosted installation, run `app:app` with a production WSGI server behind HTTPS and set `ACCOUNT_SESSION_COOKIE_SECURE=true`.
