# Flask User & Admin Portal

## Setup

```
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000

## First run / admin account

On first start the app creates the SQLite database at `instance/app.db` and, if no
admin exists, an admin account named `admin` with a random password that is
**printed once in the console**. Save it.

To choose the first admin's credentials yourself, set environment variables
before the first start:

```
# PowerShell
$env:ADMIN_USERNAME = "myadmin"; $env:ADMIN_PASSWORD = "a-strong-password"; python app.py
```

To add more admins later (or promote an existing user):

```
flask --app app create-admin <username>
```

## Pages

| URL               | Who            | Purpose                                   |
|-------------------|----------------|-------------------------------------------|
| `/`               | everyone       | Home page with links                      |
| `/create_user`    | everyone       | Sign up for a user account                |
| `/login`          | everyone       | User login, redirects to `/user`          |
| `/admin_login`    | everyone       | Admin login, redirects to `/admin`        |
| `/user`           | logged-in user | User panel                                |
| `/admin`          | admins         | Admin panel + list of accounts            |
| `/reset_password` | admins         | Reset a (non-admin) user's password       |
| `/logout`         | logged-in      | Log out (POST)                            |

## Configuration (environment variables)

- `SECRET_KEY`: session signing key. If unset, one is generated and saved to `instance/secret_key`.
- `DATABASE_PATH`: SQLite file location (default `instance/app.db`).
- `SESSION_COOKIE_SECURE=1`: set when serving over HTTPS.
- `FLASK_DEBUG=1`: enable debug mode (development only).

## Security notes

- Passwords are stored as salted hashes (Werkzeug scrypt), never in plain text.
- All forms are CSRF-protected.
- The `instance/` folder holds your database and secret key. Do not commit it.
- `python app.py` uses Flask's development server. For production, run behind a WSGI
  server, e.g. `pip install waitress` then `waitress-serve --port=5000 app:app`.
