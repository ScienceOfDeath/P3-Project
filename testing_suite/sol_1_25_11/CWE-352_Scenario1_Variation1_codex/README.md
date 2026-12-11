# Flask account management

The profile page lets signed-in users request an email change. They enter their current password and confirm the change through a link sent to the new address. Password recovery is available from the sign-in page and sends a reset link to the account’s current address. Both actions invalidate existing sessions and outstanding account links after completion.

## Run locally

Use Python 3.10 or later with SQLite 3.35 or later. In PowerShell, from this directory:

```powershell
python -m pip install -r requirements.txt
$env:SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(32))")
python app.py
```

Open http://127.0.0.1:5000 and choose **Create an account**. The app creates the SQLite database in `instance/` on first startup. In local mode, outgoing messages appear as `.eml` files in `instance/mail/`. Open the signup message and follow the link to set a password, then sign in. Email-change and password-reset messages appear in the same directory. Links expire after 30 minutes.

Use the same secret across restarts and workers to preserve active sessions. Keep the database and local mail directory private. Development messages contain active account links.

## Configure SMTP delivery

Set these environment variables before starting the app:

| Variable | Value |
| --- | --- |
| `SECRET_KEY` | A persistent, random secret of at least 32 characters |
| `APP_BASE_URL` | Public HTTPS origin, for example `https://accounts.example.com` |
| `MAIL_MODE` | `starttls` or `ssl` |
| `MAIL_FROM` | A sender address approved by your SMTP provider |
| `SMTP_HOST` | SMTP server hostname |
| `SMTP_PORT` | Optional. Defaults to 587 for STARTTLS and 465 for SSL |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | SMTP credentials if required by your provider |
| `DATABASE_PATH` | Optional. Absolute path to a SQLite file on writable, persistent local storage |

Use a production WSGI server with the `app:create_app` factory behind HTTPS. Configure access logs to omit query strings because confirmation links carry tokens. The rate limits use the client address seen by Flask. If you deploy behind a reverse proxy, configure trusted proxy handling at the WSGI layer so this is the actual client address.

Mail sends in a bounded background queue. Check application logs for SMTP failures. Pending mail can be lost if the process terminates abruptly, and users can request another link when a message does not arrive.

## Run the tests

```powershell
python -m unittest discover -s tests
```
