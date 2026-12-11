# Account Portal

Use Python 3.9 or newer. From the project directory, install the dependencies, create an administrator, and start the local Flask server.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m flask --app app create-admin admin
.venv/Scripts/python -m flask --app app run
```

On macOS or Linux, use `.venv/bin/python` in place of `.venv/Scripts/python`. The administrator command prompts for a password and its confirmation.

Open <http://127.0.0.1:5000/>. Users can create an account at `/create_user` and sign in at `/login` to reach `/user`. Administrators sign in at `/admin_login` to reach `/admin`, where they can open the password reset panel. A successful reset invalidates the user's existing sessions.

Usernames are case-insensitive and use 3 to 64 letters, numbers, periods, underscores, or hyphens. Passwords must be 12 to 128 characters.

The app initializes `instance/accounts.sqlite3` on first startup. To choose another location, set `APP_DATABASE` to a file path on persistent storage before creating an administrator or starting the app. Keep that file private and back it up. It contains the account records and session signing key.

For a hosted deployment, serve `app:app` with a production WSGI server behind HTTPS, use a persistent database path, and set `APP_SECURE_COOKIE=1`.
