# Account Portal

The Flask app provides public registration, separate user and administrator sign-in pages, and administrator-managed password resets.

## Run locally

Use Python 3.9 or later. From the project directory, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portaladmin
.\.venv\Scripts\python.exe -m flask --app app run
```

Open [the account portal](http://127.0.0.1:5000/). The admin command prompts you to enter and confirm a password. Run it once per administrator. On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Regular users can create an account from the home page. To reset a user's password, sign in through **Admin sign in**, choose **Reset a user's password**, and enter their username and new password. The user can sign in with the new password immediately. Their existing sessions expire when they next access the app.

## Database

The app creates `instance/accounts.sqlite3` on first launch. Accounts, password hashes, and the session signing key persist in that file across restarts. Keep the database in a private directory and back it up to preserve accounts. Set `APP_DATA_DIR` to use a different persistent data directory. Use the same setting when creating admins and running the app.

For HTTPS deployments, set `APP_SECURE_COOKIES=1` and serve the Flask application with a production WSGI server.
