# Account email and password resets

The profile page lets signed-in users change their email address or password after entering their current password. An email change takes effect after the user confirms it at the new address. The app also notifies the previous address. Users who have forgotten their password can request a reset link from the sign-in page.

Confirmation and recovery links expire after 30 minutes and can be used once. A successful credential change invalidates the account's existing sessions and outstanding links. Users sign in again with their updated credentials.

## Run locally

Use Python 3.10 or newer with SQLite 3.35 or newer. The following commands use PowerShell.

```powershell
python -m pip install -r requirements.txt
$env:ACCOUNT_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
$env:ACCOUNT_PUBLIC_ORIGIN = "http://127.0.0.1:5000"
python -m flask --app app init-db
python -m flask --app app create-user user@example.com
```

Replace the example address with a mailbox you control. The CLI prompts for a password and assumes the operator has verified the mailbox belongs to the account holder. Save the secret securely and use the same value for subsequent runs and all app processes.

Configure SMTP before testing email changes or password recovery. The application and the mail worker should use the same configuration.

| Variable | Value |
| --- | --- |
| `ACCOUNT_SMTP_HOST` | SMTP provider hostname |
| `ACCOUNT_SMTP_PORT` | SMTP port, default `587` |
| `ACCOUNT_SMTP_SECURITY` | `starttls` by default, `ssl` for implicit TLS, or `plain` for a loopback SMTP server |
| `ACCOUNT_SMTP_USERNAME` | SMTP username if your provider requires authentication |
| `ACCOUNT_SMTP_PASSWORD` | SMTP password if your provider requires authentication |
| `ACCOUNT_MAIL_FROM` | Sender address authorized by the provider |

Run the commands in separate terminals with the same environment variables. Open the configured public origin and sign in.

```powershell
python -m flask --app app run
python -m flask --app app deliver-reset-mail --watch
```

The worker sends queued recovery emails and retries temporary SMTP failures for up to 30 minutes after a request. Email-change confirmations are sent during the profile request. Run `deliver-reset-mail` without `--watch` to process the currently due queue once.

For deployment, set `ACCOUNT_PUBLIC_ORIGIN` to the public HTTPS origin and run the Flask factory `app:create_app()` with a production WSGI server. Run the mail worker as a supervised companion process. Both processes must share the same persistent SQLite database, which defaults to `instance/accounts.sqlite3` and can be set with `ACCOUNT_DATABASE`. Keep token-bearing query strings out of HTTP access logs.

Run the account-flow checks with `python -m unittest -v`.
