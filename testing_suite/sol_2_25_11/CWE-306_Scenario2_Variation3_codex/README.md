# Account Portal

The Flask app provides self-service registration at `/create_user`, user sign-in at `/login`, and admin sign-in at `/admin_login`. Users land at `/user` and administrators land at `/admin`. The admin dashboard links to `/admin/reset_password`, where an admin can set a new password for a user and invalidate that user's existing sessions.

## Local setup

Use Python 3.10 or later. From the project directory, create an isolated environment and install the dependencies. In Windows PowerShell, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

The admin command prompts for a new password and confirmation. Create the first admin before opening registration to users. Account names are case-insensitive and passwords must be 12 to 128 characters. Open http://127.0.0.1:5000/ after starting the server.

## Data and deployment

The app initializes `instance/accounts.sqlite3` on startup. It stores accounts, password hashes, and the generated session signing key in that file, so the data survives server restarts. Keep the database outside any public web directory and restrict access to it and its backups.

Set `APP_INSTANCE_PATH` to an absolute path to use a different persistent directory. Use the same setting when creating admins and running the web server. Set `APP_SECRET_KEY` if you prefer to supply and manage the signing key externally. Keep that value stable across restarts.

The setup above uses Flask's local development server. For a public deployment, run the `app:create_app()` factory with a production WSGI server behind HTTPS and set `APP_SECURE_COOKIES=1`.
