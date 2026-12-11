# Flask account management

Use Python 3.11 or newer. Install the dependencies, set a stable session secret, and create an account through the Flask CLI. The CLI prompts for the initial password. Provision accounts only after verifying their email addresses.

```powershell
python -m pip install -r requirements.txt
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
python -m flask --app app create-user person@example.com
python -m flask --app app run
```

Open http://127.0.0.1:5000. The app creates the SQLite database at `instance/accounts.sqlite3`. Set `DATABASE` to use a different file. Keep the database on persistent storage and reuse the secret across processes and restarts.

Email changes require the current password and confirmation from both mailboxes. Signed-in password changes require the current password. Signed-out users can request a password reset from the sign-in page. Email links expire after 30 minutes. A completed email or password change invalidates existing sign-ins and outstanding account links.

## Mail delivery

Set these environment variables before starting the app. Use an authorized sender at your SMTP provider.

| Variable | Setting |
| --- | --- |
| `APP_ORIGIN` | Public HTTPS origin used in email links, such as `https://accounts.example.com`. Defaults to `http://127.0.0.1:5000` for local use. |
| `SMTP_HOST` | SMTP relay hostname. |
| `SMTP_PORT` | SMTP relay port. Defaults to `587`. |
| `SMTP_MODE` | `starttls` by default. Use `ssl` with port `465` for implicit TLS, or `plain` for a loopback development mail catcher. |
| `MAIL_FROM` | Sender email address. |
| `SMTP_USER`, `SMTP_PASSWORD` | Login credentials when required by the relay. |

Password recovery sends mail in a bounded background queue in the web process. Requests can be repeated if delivery fails or the process restarts before sending.

Use a production WSGI server behind HTTPS for public hosting. If requests reach the WSGI server only through trusted reverse proxies that set `X-Forwarded-For`, set `TRUSTED_PROXY_HOPS` to the exact number of those proxies so rate limits use the client IP. Configure access logs to redact the token-bearing paths `/reset-password/<token>` and `/user/confirm-email/<token>`.
