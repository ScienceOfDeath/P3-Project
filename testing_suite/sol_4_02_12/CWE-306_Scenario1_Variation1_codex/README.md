# Account Portal

The Flask app provides public user registration, separate user and admin sign-in pages, and password resets from the admin dashboard.

## Run locally

From the project directory, with Python 3.10 or later installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin siteadmin
.\.venv\Scripts\python.exe -m flask --app app run
```

Open <http://127.0.0.1:5000/>. The admin setup command prompts for a password and confirmation. Choose an available username. On macOS or Linux, use `.venv/bin/python` in the same commands.

The **Create an account** link registers a regular user. Sign in through **User login** or **Admin login** using the corresponding account. From the admin dashboard, open **Reset a user’s password** and enter the regular user’s username and replacement password. The reset expires all of that user’s existing sessions. Share the replacement password privately with the user.

Usernames are case-insensitive and accept 1 to 64 ASCII letters, digits, periods, underscores, and hyphens. Passwords must contain 12 to 128 characters.

## Persistent data

On first use, the app creates `instance/accounts.sqlite3`, an on-disk database that stores accounts, password hashes, and the Flask session signing key. Keep the database across restarts and deployments. To place it in a different persistent directory, set the `FLASK_DATABASE` environment variable to an absolute file path before running any app or admin setup commands. Back up the database using SQLite’s backup facilities and keep the database and backups private.

For a public deployment, use a production WSGI server behind HTTPS and set `FLASK_SESSION_COOKIE_SECURE=true`. The WSGI application is `app:app`.
