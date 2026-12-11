# Account Portal

From the project directory, create a Python virtual environment, install dependencies, and create the first administrator. The command prompts for a password of at least 12 characters.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin site-admin
.\.venv\Scripts\python.exe app.py
```

Open [the local portal](http://127.0.0.1:5000/). Use **Create an account** to register a user, then **User sign in** to reach `/user`. Use **Admin sign in** with the administrator account to reach `/admin`. The admin home links to the password reset form. A reset updates the user account immediately and signs out its existing sessions.

The application creates `instance/accounts.sqlite3` on first run. Keep that file to retain accounts and password changes across restarts. Set `APP_DATABASE` to an absolute path to place the SQLite file elsewhere. The same setting applies to the server and the admin creation command.

The command above runs Flask's local development server. For HTTPS deployments, use a production WSGI server, set `APP_SECURE_COOKIES=1`, and keep the SQLite file on a persistent volume. You can set `APP_SECRET_KEY` to a stable, random deployment secret. By default the application generates a signing key and saves it in SQLite.
