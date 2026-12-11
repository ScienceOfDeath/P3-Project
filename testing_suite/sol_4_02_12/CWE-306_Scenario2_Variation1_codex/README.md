# User accounts

Use Python 3.9 or newer. From the project folder, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and can be run again with a different username to create another admin.

Open http://127.0.0.1:5000/. Select **Create an account** to register a user, **User sign in** to reach `/user`, or **Admin sign in** to reach `/admin`. The admin home links to the password reset form. Resetting a user's password signs them out of existing sessions.

Usernames are case-sensitive and must be 1–64 characters. Passwords must be 8–256 characters.

SQLite creates `instance/accounts.sqlite3` on first use and keeps accounts and password hashes across restarts. Keep that file when moving or upgrading the app. Set `APP_DATABASE` to an absolute database file path if you need a different storage location. Use the same setting when creating admins and running the server.

For an HTTPS deployment, use a production WSGI server with `app:app` and set `APP_SECURE_COOKIE=1`. The app stores a generated session signing key in SQLite. Set `APP_SECRET_KEY` if you manage the signing key separately.
