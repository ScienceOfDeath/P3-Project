# Account settings

Install the dependencies and start the app from PowerShell.

```powershell
python -m pip install -r requirements.txt
$env:FLASK_SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:FLASK_SESSION_COOKIE_SECURE = 'false'
python -m flask --app app run
```

Open `http://127.0.0.1:5000`, create an account, and use **Profile** to update your sign-in email or change your password. Both forms ask for your current password. An email change signs out other sessions. A password change signs out all sessions, including the current one.

SQLite creates `instance/accounts.sqlite3` on startup. Set `FLASK_DATABASE` to an absolute path if you need to store it elsewhere. Keep the same secret across restarts and workers. For a public deployment, use a production WSGI server behind HTTPS, keep secure cookies enabled, and apply request rate limits to sign-in, registration, and credential changes at the proxy.

The email address serves as the sign-in identifier. The app validates its format. Mailbox verification and signed-out account recovery would require an email delivery service and are outside the profile flows.
