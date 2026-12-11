# Account portal

## Run locally

Install Python 3.9 or newer. From the project directory, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin site-admin
.\.venv\Scripts\python.exe app.py
```

The `create-admin` command prompts for a password and its confirmation. Run it once per administrator. Then open [the account portal](http://127.0.0.1:5000/).

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Account flows

- Register at `/create_user` and sign in at `/login` to reach `/user`.
- Sign in with an administrator account at `/admin_login` to reach `/admin`.
- From the admin dashboard, open **Reset a user's password**, enter the user's username and new password, and submit. The reset replaces their password and signs out their existing sessions.

Usernames are case-insensitive. Passwords must be between 8 and 128 characters.

## Storage and configuration

The app automatically creates `instance/accounts.sqlite3`. Preserve this file across restarts or redeployments. It contains the accounts, password hashes, and the generated session signing key. You can point both the CLI and the server to a different persistent file with the `FLASK_DATABASE` environment variable.

For a public deployment, serve `app:create_app` through a production WSGI server behind HTTPS and set `FLASK_SESSION_COOKIE_SECURE=true`. Set `FLASK_SECRET_KEY` to a stable, private random value to manage the signing key independently of the database.
