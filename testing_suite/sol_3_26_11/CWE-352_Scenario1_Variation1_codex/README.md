# Flask account management

Requires Python 3.11 or later. Flask creates the SQLite tables on first start and stores the database under `instance/` by default.

## Run locally

PowerShell:

```powershell
python -m pip install -r requirements.txt
$env:FLASK_SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:FLASK_MAIL_MODE = "console"
python -m flask --app app run
```

Open http://127.0.0.1:5000 and select **Create account**. Open the sign-up link printed in the terminal, set a password, and sign in.

- **Profile → Change email** requires your current password. Open the link sent to the new address while signed in to confirm the change. The old address gets a notification.
- **Profile → Change password** requires your current password. Changing it signs out other sessions.
- **Sign in → Forgot your password?** sends a 30-minute, single-use link to the account email. A successful reset signs out all sessions for that account.

## Configure email for deployment

Run the app with a production WSGI server behind HTTPS. Keep a stable, randomly generated `FLASK_SECRET_KEY` in your deployment secrets and a persistent, writable database path in `FLASK_DATABASE` if the default instance directory is temporary. Use a single host for the SQLite database. 

Set `FLASK_PUBLIC_URL` to your public HTTPS origin, `FLASK_MAIL_MODE` to `smtp`, and set `FLASK_SMTP_HOST` and `FLASK_SMTP_FROM`. The SMTP server must support STARTTLS. If needed, also set `FLASK_SMTP_PORT` (defaults to 587), `FLASK_SMTP_USERNAME`, and `FLASK_SMTP_PASSWORD`. Sign-up and recovery emails are dispatched in the web process, so a restart may interrupt pending delivery. Users can request a fresh link after a minute.

Exclude `/account/confirm/` paths from access logs or redact their tokens. The rate limiter uses the connection IP. If you run behind a reverse proxy, configure your WSGI deployment to pass the verified client IP to the app.
