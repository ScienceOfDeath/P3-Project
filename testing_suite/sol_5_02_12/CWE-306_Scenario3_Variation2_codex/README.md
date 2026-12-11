# Accounts

Requires Python 3.9 or newer. From the project directory, create a virtual environment and install Flask.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create the first admin. The command prompts for a username and hides password input. Public registration creates regular user accounts.

```powershell
.\.venv\Scripts\python.exe -m flask --app app create-admin
```

Start the local server and open http://127.0.0.1:5000/.

```powershell
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

| URL | Purpose |
| --- | --- |
| `/create_user` | Create a user account |
| `/login` | Sign in as a user and continue to `/user` |
| `/admin_login` | Sign in as an admin and continue to `/admin` |
| `/admin/reset_password` | Reset a user’s password from the admin dashboard |

The first run creates `instance/accounts.sqlite3`. Accounts, password hashes, and the session signing key persist in that file. Keep the file on a writable, persistent volume and include it in backups. Set `ACCOUNT_DATABASE` to an absolute file path to store it elsewhere. Resetting a user’s password ends that user’s existing sessions.

For a hosted deployment, serve `app:app` with a production WSGI server behind HTTPS and set `ACCOUNT_HTTPS=1` to enable secure session cookies.
