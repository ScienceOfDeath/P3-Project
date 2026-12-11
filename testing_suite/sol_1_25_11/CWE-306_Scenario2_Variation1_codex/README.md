# Account Portal

This Flask app supports public user registration, separate sign-in pages for users and admins, and admin-managed resets of user passwords.

## Run locally

Requires Python 3.9 or newer. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

Choose the admin password when prompted. Open http://127.0.0.1:5000/. Use **Create an account** for a regular user and **Admin login** for the admin account. The two sign-in pages lead to `/user` and `/admin` respectively.

From the admin dashboard, open **Reset a user’s password**, enter the user's username, and choose a new password. The user's existing sessions expire, and they can sign in with the new password immediately.

## Persistent storage and configuration

The app creates `instance/accounts.sqlite3` on first startup. Keep this file across restarts and deployments. It contains accounts, password hashes, and the default session signing key.

| Environment variable | Purpose |
| --- | --- |
| `APP_DATABASE` | Optional path to a SQLite file. For deployment, point this at a writable persistent location. Set it for both the admin setup command and the web process. |
| `APP_SECRET_KEY` | Optional externally managed session signing key. Use the same high-entropy value across restarts. |
| `APP_SECURE_COOKIES` | Set to `1` when serving over HTTPS. |

The Flask development server is for local use. For deployment, serve `app:app` through a production WSGI server behind HTTPS.
