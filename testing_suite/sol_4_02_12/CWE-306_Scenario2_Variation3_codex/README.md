# Account Portal

The Flask app stores users and administrators in a SQLite file. It creates the database and schema on first startup.

## Run locally

From the project directory in PowerShell, with Python 3.9 or later installed, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portaladmin
.\.venv\Scripts\python.exe -m flask --app app run
```

The administrator command prompts for a password and confirmation. Choose a password of 8 to 128 characters. Run the command again with a different username to provision another administrator.

Open [the portal](http://127.0.0.1:5000/). Use **Create an account** to register a user, then sign in to reach `/user`. Use **Admin sign in** with the account created from the command line to reach `/admin`. From the admin dashboard, open **Reset a user's password**, enter the user's username and new password, and submit. The reset signs that user out of any existing sessions.

## Database and deployment

The default database is `instance/accounts.sqlite3`. Keep that file between runs to retain accounts and password changes. To place it in a different location, set `APP_DATABASE` to an absolute file path in both the admin provisioning and server environments. Back up the database with SQLite's backup tools or while the server is stopped.

For deployment, run the `app:app` WSGI application with a production WSGI server behind HTTPS and set `APP_SECURE_COOKIE=1`. Set `APP_SECRET_KEY` to a strong random secret managed by your deployment if you want to supply the signing key. By default the app generates a key and keeps it in the database.
