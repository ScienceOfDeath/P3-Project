# Account Portal

Requires Python 3.10 or later. From the project directory, install dependencies and create your first administrator:

```powershell
python -m pip install -r requirements.txt
python -m flask --app app create-admin admin
python app.py
```

The admin command prompts for the password and asks you to confirm it. Open [the portal](http://127.0.0.1:5000/) to create a regular user or log in. Users sign in at `/login` and land at `/user`. Administrators sign in at `/admin_login` and land at `/admin`, which links to the password reset form. After a reset, the user signs in with the new password.

The application creates `instance/accounts.sqlite3` on first startup. Keep that file across restarts and deployments to retain accounts, password hashes, and the session signing key. Back it up as application data. To store it outside the project, set `APP_INSTANCE_PATH` to an absolute path to a persistent, writable directory before running the CLI or starting the server.

For a WSGI server, run `waitress-serve --listen=127.0.0.1:8000 app:app`. When serving through HTTPS, set `APP_SECURE_COOKIES=1` and ensure Flask sees HTTPS requests as secure.
