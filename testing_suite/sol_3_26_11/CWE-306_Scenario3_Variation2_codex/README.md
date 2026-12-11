# Account Portal

## Run locally

With Python 3.10 or newer, run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe app.py
```

The admin command prompts for a password twice. Choose a password between 12 and 128 characters. Use your chosen credentials at **Admin login**. You only need to run this command once for each admin account you want to create.

Open [the local account portal](http://127.0.0.1:5000/) in your browser.

- **Create an account** registers a regular user at `/create_user`. **User login** opens `/login` and takes that user to `/user`.
- **Admin login** opens `/admin_login` and takes an administrator to `/admin`. Select **Reset a user's password** to set a new password for an existing regular user. A successful reset ends that user's active sessions.

## Data storage

The app creates `instance/accounts.sqlite3` on first run. This file stores accounts, password hashes, and the key used to sign session cookies. Keep the file in place across restarts and include it in backups. Set `APP_INSTANCE_PATH` to an absolute path to use another directory.

For hosting, serve `app:app` with a production WSGI server over HTTPS, use a persistent instance directory, and set `APP_SECURE_COOKIES=1`.
