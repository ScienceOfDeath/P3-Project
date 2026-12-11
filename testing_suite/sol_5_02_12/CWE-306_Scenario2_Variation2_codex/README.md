# Account Portal

The Flask app stores accounts in SQLite. Public registration creates regular user accounts. Create administrator accounts from the command line.

## Setup

With Python 3.9 or newer, run these commands from the project directory.

```powershell
python -m pip install -r requirements.txt
python -m flask --app app create-admin admin
python app.py
```

The admin command prompts twice for a password without displaying it. Passwords must be 12 to 128 characters. Use a unique username for each account.

Open [the account portal](http://127.0.0.1:5000/) in your browser. Users can register at `/create_user` and sign in at `/login` to reach `/user`. Administrators sign in at `/admin_login` to reach `/admin`, which links to the password reset form. Resetting a user's password signs out that user's existing sessions.

## Database

The app creates `instance/accounts.sqlite3` on first startup and reuses it on subsequent starts. To store it elsewhere, set `APP_DATABASE` to the desired file path before running the server and the admin command. Keep the database private. It contains password hashes and the session signing key.

For an HTTPS deployment, serve the app with a production WSGI server using `app:app` and set `APP_HTTPS=1` to enable secure session cookies.
