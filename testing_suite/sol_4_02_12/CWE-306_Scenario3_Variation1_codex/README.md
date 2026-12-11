# Account Portal

## Run locally

From the project directory, with Python 3.10 or later installed, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portaladmin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin creation command prompts for a password and asks you to confirm it. Use your chosen admin username in place of `portaladmin`. Users create their own accounts through the portal.

Open [the local portal](http://127.0.0.1:5000/). User sign-in opens `/user`, and admin sign-in opens `/admin`. The admin dashboard links to the user password reset form. A reset signs the user out of existing sessions.

The app creates `instance/accounts.sqlite3` on first launch. Accounts, password hashes, and the default session signing key persist in that file across restarts. Back up the database and keep it outside public web directories.

## Serve with Waitress

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

For an HTTPS deployment, put Waitress behind an HTTPS reverse proxy configured to preserve the public host and scheme. Set `APP_COOKIE_SECURE=1` for HTTPS. If you set `APP_SECRET_KEY`, use the same strong key across runs and workers. Set `APP_DATABASE` to an absolute path on a persistent local volume if you need to store the database outside the project. Use the same database setting for the server and the admin creation command.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
