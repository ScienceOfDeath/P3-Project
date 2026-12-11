# Account Portal

## Run locally

Install the dependencies and create the first admin from the project directory. The admin command prompts for a password and confirmation.

```powershell
python -m pip install -r requirements.txt
python -m flask --app app create-admin portal-admin
python app.py
```

Open `http://127.0.0.1:5000/`. The home page links to account creation and both sign-in pages. User sign-in opens `/user`. Admin sign-in opens `/admin`, which links to the password reset panel. A reset takes effect immediately and signs the user out of existing sessions.

Usernames are case-insensitive and must contain 3–32 letters, numbers, periods, underscores, or hyphens. Passwords must contain 12–128 characters.

## Persistent storage

On first use, the app creates `.account-portal/accounts.sqlite3` in your home directory. It stores accounts, password hashes, and the session signing key there. Set `ACCOUNT_DATABASE` to an absolute file path to choose a different location. Use the same path for the server and the admin command.

## Serve behind HTTPS

Use Waitress behind an HTTPS reverse proxy. Set `ACCOUNT_COOKIE_SECURE` before starting so browsers send session cookies only over HTTPS. Keep the database in a directory restricted to the account running the app.

```powershell
$env:ACCOUNT_COOKIE_SECURE = "1"
waitress-serve --listen=127.0.0.1:5000 --call app:create_app
```
