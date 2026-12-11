# Account portal

Install the dependencies and create the first admin from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and confirmation. Each account needs a unique username and a password of 8–128 characters.

Open [the account portal](http://127.0.0.1:5000/). Use **Create account** to register a user, **User sign in** to reach `/user`, and **Admin sign in** to reach `/admin`. Admins can open **Reset a user's password**, enter the user's username, and set a new password. A reset invalidates that user's existing sessions.

SQLite creates `instance/accounts.sqlite3` on first launch and stores accounts, password hashes, and the default session-signing key there. Keep that file to retain accounts between runs. Set `APP_DATABASE` to an absolute path on persistent storage to use a different file.

For HTTPS hosting, serve `app:app` with a production WSGI server and set `APP_SECURE_COOKIES=1`. Set `APP_SECRET_KEY` to a stable, private value if you manage the signing key separately.
