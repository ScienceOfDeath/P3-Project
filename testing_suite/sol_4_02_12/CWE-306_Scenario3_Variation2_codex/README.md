# Accounts

The application requires Python 3.9 or later. Run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin site-admin
.\.venv\Scripts\python.exe app.py
```

The admin setup command prompts for a password and confirmation. Choose a password of 12 to 128 characters. Replace `site-admin` with the admin username you want to use.

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Use **Create an account** to register a user, then **User sign in** to reach `/user`. Use **Admin sign in** to reach `/admin` with the account created above. On the admin home page, select **Reset a user’s password** and enter the username and new password. The reset expires that user’s existing sessions.

SQLite stores accounts and password hashes in `instance/accounts.sqlite3`. The app creates the file automatically and reopens it on restart. Set the `DATABASE_PATH` environment variable to use a different persistent file. Run the admin setup command and web server with the same database setting.

The included startup command runs Flask’s local development server. For HTTPS deployments, run the app with a production WSGI server on persistent storage, set `SESSION_COOKIE_SECURE=1`, and supply a stable, private `SECRET_KEY`. If `SECRET_KEY` is omitted, the app generates a key and stores it in the SQLite database.
