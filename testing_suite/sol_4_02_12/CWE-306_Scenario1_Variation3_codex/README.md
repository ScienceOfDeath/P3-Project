# Account Portal

The Flask app provides public user registration, separate user and administrator sign-ins,
and an administrator panel for resetting user passwords.

## Run locally

Requires Python 3.10 or later. Run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe app.py
```

The administrator command prompts for a password and asks you to confirm it. Use a unique
username for the administrator. Open <http://127.0.0.1:5000> in your browser.

- **Users** can register at `/create_user` and sign in at `/login` to reach `/user`.
- **Administrators** sign in at `/admin_login` to reach `/admin`. Open **Reset a user's
  password**, enter the user's username and new password, and submit. The reset signs
  that user out of existing sessions.

## Data

The app creates `instance/accounts.sqlite3` on first use. Accounts, password hashes, and
the default session signing key live in that file and survive restarts. Back up the
SQLite database and protect it with filesystem permissions. To place the database on a
persistent volume, set `APP_DATA_DIR` to its absolute path before running both the admin
command and the server.

For a hosted deployment, run Waitress behind an HTTPS reverse proxy. Set
`APP_SECURE_COOKIES=1` so cookies travel over HTTPS only, and optionally set
`APP_SECRET_KEY` to a stable, high-entropy secret managed outside the database.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:5000 app:app
```
