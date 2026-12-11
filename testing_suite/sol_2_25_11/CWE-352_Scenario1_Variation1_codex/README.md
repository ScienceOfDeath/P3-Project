# Flask account settings

The profile page lets users change their email address or password after entering their current password. Email changes require a confirmation from both addresses. Users who cannot sign in can request a password reset link. Both flows use 30-minute, single-use links. Completing an email change or password reset invalidates existing sessions and outstanding account links.

## Run locally

Use Python 3.11 or later. These commands use PowerShell.

```powershell
python -m pip install -r requirements.txt
$env:FLASK_SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
$env:APP_BASE_URL = 'http://127.0.0.1:5000'
$env:MAIL_MODE = 'outbox'
python -m flask --app app create-user you@example.com
python -m flask --app app run
```

The account creation command prompts for a password. Provision accounts only for users whose email addresses you have verified. Keep the same secret across processes and restarts so existing sessions remain valid. SQLite creates the database at `instance/accounts.sqlite3` on first use.

Open `http://127.0.0.1:5000` and sign in. The local mail outbox holds messages as `.eml` files in `instance/outbox/`. After requesting a password reset, process the queue in another terminal with the same environment settings.

```powershell
python -m flask --app app deliver-password-resets
```

Use `deliver-password-resets --watch` to keep processing new requests. Each emailed link opens a confirmation form. Keep the outbox private because its messages contain live links.

## Deploy with SMTP

Set `APP_BASE_URL` to the public HTTPS origin, `MAIL_MODE` to `smtp`, and configure `MAIL_FROM`, `SMTP_HOST`, and optionally `SMTP_PORT` (default 587). The SMTP server must support STARTTLS. Set `SMTP_USERNAME` and `SMTP_PASSWORD` if the relay requires authentication.

Run the `app:create_app()` factory with a production WSGI server and run `python -m flask --app app deliver-password-resets --watch` as a supervised process. Give both processes the same configuration and access to the same persistent instance directory. Use a reverse proxy that preserves the public host header and enforce HTTPS at the proxy. Configure per-client throttling at the proxy when Flask only sees the proxy's IP address, and omit query strings from access logs so confirmation tokens stay private.
