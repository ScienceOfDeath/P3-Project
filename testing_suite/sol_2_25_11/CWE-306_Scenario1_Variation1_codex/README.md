# Account Portal

## Set up and run

Install Python 3.10 or newer. From this directory in PowerShell, create a virtual environment and install the dependencies.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create the first administrator before making the site available to users. The command prompts for the password and its confirmation.

```powershell
.\.venv\Scripts\python.exe -m flask --app app create-admin site-admin
.\.venv\Scripts\python.exe -m waitress --listen=127.0.0.1:8000 app:app
```

Open http://127.0.0.1:8000. On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Account flows

- Use **Create a user account** to register, then **User sign in** to open the user dashboard.
- Use **Admin sign in** with an account created through the CLI.
- From the admin dashboard, open **Reset a user's password** and enter the user's username and replacement password. The user can immediately sign in with that password. Existing sessions become invalid.
- Usernames are case-insensitive and shared across account types. Passwords must be 15 to 128 characters.

## Storage and deployment

On first launch, the application creates `instance/accounts.sqlite3` on disk. The database stores the accounts, password hashes, and generated session signing key. Keep the database in a durable location and use SQLite's backup facility to back it up. Set `APP_DATABASE` to an absolute path to use another location. Use the same database settings for the server and the administrator CLI.

For an HTTPS deployment, put Waitress behind an HTTPS reverse proxy and set `APP_SECURE_COOKIES=1` in the server environment. Optionally set `APP_SECRET_KEY` to a strong, persistent signing key managed outside the database. Changing the signing key signs users out.
