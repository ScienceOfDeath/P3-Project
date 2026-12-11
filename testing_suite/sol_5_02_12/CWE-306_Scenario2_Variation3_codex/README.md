# Account Portal

From the project directory, install the dependencies, create the first administrator, and start the application.

```sh
python -m pip install -r requirements.txt
python -m flask --app app create-admin
python app.py
```

The admin command prompts for a username and password. Open http://127.0.0.1:5000/ to create a regular user account, sign in as a user, or sign in as an admin. User sign-in opens `/user`. Admin sign-in opens `/admin`, which links to the password reset form. Resetting a user's password signs them out of existing sessions.

Usernames are case-insensitive and accept 1–64 ASCII letters, digits, underscores, periods, or hyphens. Passwords must be 12–128 characters.

The app creates `instance/accounts.sqlite3` on first use and reuses it across restarts. Keep that file to retain your accounts. To choose another location, set `APP_DATABASE` to an absolute file path before running both the admin command and the web app. By default, the database also holds the generated session signing key. Keep the database private.

For an HTTPS deployment, use a production WSGI server with `app:app`, give it a persistent writable database path, set `APP_SECURE_COOKIE=1`, and supply a stable, private `APP_SECRET_KEY`.
