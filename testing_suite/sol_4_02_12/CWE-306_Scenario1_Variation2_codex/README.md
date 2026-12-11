# Accounts

Install the dependencies from the project directory.

```powershell
python -m pip install -r requirements.txt
```

Create an admin account using an interactive password prompt, then start the app.

```powershell
python -m flask --app app create-admin site-admin
python app.py
```

Open [the local app](http://127.0.0.1:5000/). Use **Create an account** to register a regular user, **User sign in** to open the user panel, or **Admin sign in** to open the admin panel. An admin can reset a regular user's password from the admin panel. The reset takes effect immediately and ends that user's active sessions.

Usernames are case-insensitive and use 3 to 64 letters, digits, periods, underscores, or hyphens. Passwords must be 12 to 128 characters.

The app creates `instance/accounts.sqlite3` automatically on first startup. Keep that file to retain accounts and password changes across restarts. It also stores the app's generated session signing key. You can provide your own key with the `APP_SECRET_KEY` environment variable. Set `APP_SECURE_COOKIES=1` when serving the app over HTTPS.
