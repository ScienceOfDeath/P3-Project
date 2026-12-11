# Flask account settings

## Run locally

```powershell
python -m pip install -r requirements.txt
python -m flask --app app init-db
python -m flask --app app run
```

Open <http://127.0.0.1:5000>, create an account, and use the Profile page to change the email address or password. Both forms require your current password. After an email change, use the new address to sign in. Successful changes sign out other sessions for the account.

The app validates email syntax. It has no mail delivery, email ownership verification, or signed-out password recovery.

## Configuration

- `APP_DATABASE` overrides the default database path, `instance/users.sqlite3`. Run `init-db` against the configured path before serving the app.
- `APP_SECRET_KEY` sets the session signing key. Set it to a persistent random secret shared by all workers for deployment. Local runs generate a temporary key when this variable is omitted, so restarting the app signs users out.
- `APP_SECURE_COOKIE=1` requires HTTPS for session cookies. Enable it when serving over HTTPS. The Flask development server is for local use.
