# Flask account portal

Install Python 3.9 or later. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe app.py
```

The administrator command prompts for a password and confirmation. Run it once for each administrator you want to create. Open http://127.0.0.1:5000/ after the server starts.

- Use **Create account** to register a user and **User login** to reach `/user`.
- Use **Admin login** to reach `/admin`. Select **Reset a user's password** and enter the username and new password. The user's existing sessions are signed out.
- Usernames are unique across both account types and are case-insensitive.

The app creates `instance/accounts.sqlite3` at startup. It stores accounts, password hashes, and the generated session signing key there. Keep that file between restarts. Set the `APP_DATABASE` environment variable before running any command to use a different persistent file path.

For an HTTPS deployment, use a production WSGI server, set `APP_COOKIE_SECURE=1`, and set `APP_SECRET_KEY` to a private, randomly generated value shared by all app processes. Configure the server to retain the database on a persistent volume.
