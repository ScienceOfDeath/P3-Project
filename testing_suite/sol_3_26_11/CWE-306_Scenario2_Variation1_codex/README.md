# Account Portal

A Flask application with public user registration, separate sign-in pages for users and administrators, and an admin password reset panel.

## Run locally

From the project directory, using Python 3.9 or newer:

```text
python -m pip install -r requirements.txt
python -m flask --app app create-admin
python -m flask --app app run
```

Enter the administrator username and password when prompted. Open [the account portal](http://127.0.0.1:5000/) in your browser. Run the admin creation command once per administrator account.

- Visit `/create_user` to create a user account. Sign in at `/login` to reach `/user`.
- Sign in at `/admin_login` to reach `/admin`. Follow **Reset a user's password** to set a new password for a user. The reset invalidates any existing sessions for that account.
- Passwords must contain 8 to 128 characters. Usernames are unique across both roles, with ASCII letters matched case-insensitively.

## Database

The application creates `instance/accounts.sqlite3` on first startup. Accounts, password hashes, and the session signing key persist in this file across restarts. Set the `APP_DATABASE` environment variable to an absolute file path to use a different location. Keep the database file private and include it in backups.

Set `APP_HTTPS=1` when serving the app over HTTPS to enable secure session cookies. Use a production WSGI server with the `app:create_app` factory when deploying.
