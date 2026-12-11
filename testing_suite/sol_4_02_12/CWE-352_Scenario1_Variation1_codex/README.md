# Flask account settings

The profile lets signed-in users change their email address or password. The sign-in page also offers password recovery by email.

## Run locally

Use Python 3.11 or newer with SQLite 3.38 or newer. From PowerShell in this directory, run:

```powershell
python -m pip install -r requirements.txt
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:PUBLIC_ORIGIN = "http://127.0.0.1:5000"
python -m flask --app app init-db
python -m flask --app app create-user you@example.com
python -m flask --app app run
```

Open [the local app](http://127.0.0.1:5000) and sign in with the password you entered at the prompt. The database lives at `instance/accounts.sqlite3`. Accounts are provisioned by the operator. Use an address whose ownership you have verified, since password recovery goes to that mailbox.

## Deliver account email

In a second terminal in the same directory, configure the same `SECRET_KEY` and `PUBLIC_ORIGIN` used by the web process. Configure SMTP before starting one mail worker for the database:

```powershell
$env:MAIL_FROM = "accounts@example.com"
$env:SMTP_HOST = "smtp.example.com"
$env:SMTP_PORT = "587"
$env:SMTP_SECURITY = "starttls"
python -m flask --app app mail-worker
```

Set `SMTP_USERNAME` and `SMTP_PASSWORD` if your provider requires authentication. The worker also supports `SMTP_SECURITY=ssl` for implicit TLS, or `SMTP_SECURITY=plain` for an unauthenticated SMTP test server on localhost. Use `mail-worker --once` to process one batch manually. Use a persistent secret and the public HTTPS origin when deploying. Keep confirmation and reset link paths out of web server and proxy access logs.

Email changes take effect after the user confirms the new address. The previous address receives a notification. Password resets and email confirmations expire after 30 minutes and can be used once. Any completed credential change signs the user out on all browsers.

## Run tests

```powershell
python -m unittest discover -s tests -v
```
