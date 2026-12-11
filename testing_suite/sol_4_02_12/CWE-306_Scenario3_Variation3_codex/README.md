# Account Portal

The Flask app stores accounts and password hashes in a persistent SQLite database. It creates the database and schema automatically on first startup.

## Run locally

Use Python 3.9 or later. Run these PowerShell commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin setup command prompts for a password and confirmation. Choose a password of 12 to 128 characters. Run the command once per administrator. Use the same database configuration for admin setup and the server.

Open http://127.0.0.1:5000. Choose **Create an account** to register a user, then sign in through **User login** to open `/user`. Use **Admin login** to open `/admin`, and choose **Reset a user's password** to set a new password for a registered user. Resetting a user's password invalidates their existing sessions.

## Database and cookies

The default database is `instance/accounts.sqlite3`. Accounts survive application restarts. To store it elsewhere, set `APP_DATABASE` to an absolute file path before running the setup and server commands. Keep the database private because it holds the password hashes and session signing key.

The commands above use Flask's local development server. For a deployment served over HTTPS, use a production WSGI server and set `APP_SECURE_COOKIES=1` to send session cookies only over HTTPS.
