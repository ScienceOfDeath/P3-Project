# Account Portal

A Flask application with public user registration and separate user and administrator sign-in pages. User sign-in opens `/user`. Administrator sign-in opens `/admin`, which links to the user password reset panel.

## Run locally

Use Python 3.9 or later. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The administrator setup command prompts for a password and confirmation. Choose a username of 3–32 letters, digits, periods, underscores, or hyphens, and a password of 12–128 characters. Usernames are case-insensitive and unique across both roles.

Open <http://127.0.0.1:5000/>. Use **Create an account** for regular accounts or **Admin sign in** for the account created by the setup command. Resetting a user password signs that user out of existing sessions.

## Storage and configuration

The app initializes `instance/accounts.sqlite3` on first start. Keep that file on a persistent, writable volume. It holds the accounts, password hashes, and the default session signing key. Keep it private and include it in your backups.

- `DATABASE_PATH` overrides the database file location. Use an absolute path so the setup command and server open the same file.
- `SECRET_KEY` optionally supplies a stable signing key through the environment.
- `SESSION_COOKIE_SECURE=1` restricts session cookies to HTTPS.

The run command starts Flask’s local development server. For an internet-facing deployment, serve the application factory `app:create_app()` with a production WSGI server behind HTTPS.
