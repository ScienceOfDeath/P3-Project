# Account Portal

## Run locally

With Python 3.10 or newer, run these commands from the project folder.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin --username admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin creation command prompts for a password of at least 12 characters.
On macOS and Linux, use `.venv/bin/python` in place of the Windows executable.

Open [the portal](http://127.0.0.1:5000/). User registration is at `/create_user` and user login is at `/login`. The admin login is at `/admin_login`, with a password reset link on the admin dashboard at `/admin`.

SQLite creates `instance/accounts.sqlite3` automatically and keeps accounts and password changes across restarts. Set `APP_DATABASE` to an absolute file path to store it elsewhere. For an HTTPS deployment, set `APP_SECURE_COOKIES=1` and use a production WSGI server to serve `app:app`. The app generates and stores a session signing key in the database unless `APP_SECRET_KEY` is set.
