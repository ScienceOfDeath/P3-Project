# Account Portal

## Run locally

Use Python 3.9 or later. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe app.py
```

The admin command prompts for a password and confirmation. Choose a password of at least 12 characters. Run the command once per administrator you want to create.

Open http://127.0.0.1:5000/. Users can create an account at `/create_user` and sign in at `/login` to reach `/user`. Administrators sign in at `/admin_login` to reach `/admin`. The admin dashboard links to the password reset panel. A successful reset signs the affected user out of their existing sessions.

## Persistent data

The application creates `instance/accounts.sqlite3` on first use. It stores accounts, password hashes, and the default session signing key there so they survive restarts. Use `ACCOUNT_DATABASE` to select a different database file. Set it to the same path for the admin command and the web server, and keep the file on a persistent volume if you deploy the application.

For an HTTPS deployment, serve the Flask app with a production WSGI server and set `ACCOUNT_SECURE_COOKIE=1`. You can set `ACCOUNT_SECRET_KEY` to supply a stable session signing key from your deployment environment. Changing the key signs out existing sessions.
