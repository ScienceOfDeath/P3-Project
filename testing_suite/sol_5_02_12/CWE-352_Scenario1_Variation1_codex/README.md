# Flask account settings

Use Python 3.10 or later with SQLite 3.35 or later. SQLite stores accounts and account links. The database is created on first use.

## Run locally

```powershell
python -m pip install -r requirements.txt
python -m flask --app app create-user you@example.com
python -m flask --app app run
```

Open [the application](http://localhost:5000), sign in with the account you created, and open **Profile**. The account creation command prompts for a password. Use an email address you control or have already verified.

- **Change email address** asks for the current password and sends a confirmation link to the new address. The existing email stays active until the new address is confirmed.
- **Change password** asks for the current password and takes effect immediately.
- **Forgot your password?** sends a recovery link to the email address on the account. Resetting with this link requires signing in again.

Email links expire after 30 minutes and can be used once. Changing either credential revokes other sessions and outstanding account links.

## Configure email delivery

Set these environment variables before starting Flask. A local SMTP capture server can be used to test both email flows. Email delivery requires `SMTP_HOST` and `MAIL_FROM`.

| Variable | Value |
| --- | --- |
| `APP_BASE_URL` | Public origin used in email links. Defaults to `http://localhost:5000`. Use the HTTPS origin in production. |
| `SMTP_HOST` | SMTP server hostname. |
| `SMTP_PORT` | SMTP server port. Defaults to `587`. |
| `SMTP_TLS` | `starttls` (default), `ssl` for implicit TLS, or `none` for a local test server. |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | Credentials for SMTP servers that require authentication. |
| `MAIL_FROM` | Sender address authorized by your SMTP server. |
| `SECRET_KEY` | Set a persistent, randomly generated secret in production and share it across workers. The local default is generated at process startup. |
| `DATABASE` | Optional path to the SQLite file. Defaults to `instance/accounts.sqlite3`. |

For production, serve the app with a WSGI server behind HTTPS and configure access logging to omit query strings on `/reset-password` and `/user/confirm-email`. If a reverse proxy handles requests, set up trusted client IP forwarding for the deployment so IP-based limits apply to individual clients.
