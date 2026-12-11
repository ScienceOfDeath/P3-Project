# Flask User/Admin Web App

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Create an admin account

Admins cannot sign up through the website. Create one from the command line (you will be prompted for the password):

```bash
flask --app app create-admin <username>
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables; the admin is created on startup if it doesn't exist yet.

## Run

```bash
python app.py            # or: flask --app app run
```

Open http://127.0.0.1:5000

| Route             | Purpose                                         |
|-------------------|-------------------------------------------------|
| `/`               | Landing page                                    |
| `/create_user`    | Create a user account                           |
| `/login`          | User login → redirects to `/user`               |
| `/admin_login`    | Admin login → redirects to `/admin`             |
| `/user`           | User home page (users only)                     |
| `/admin`          | Admin home page with link to the reset panel    |
| `/reset_password` | Admin panel for resetting user passwords        |
| `/logout`         | Log out (POST)                                  |

## Data storage

Data is stored in a SQLite file at `instance/app.db`, so it persists across restarts. You can override the location with `DATABASE_PATH`. Passwords are stored as salted scrypt hashes.

## Configuration (environment variables)

- `SECRET_KEY`: session signing key. If you don't set one, a random key is generated and saved to `instance/secret_key`.
- `DATABASE_PATH`: path to the SQLite database file.
- `SESSION_COOKIE_SECURE=1`: set this when serving over HTTPS.
- `FLASK_DEBUG=1`: turns on debug mode when running `python app.py`. Do not use it in production.

For production, run the app behind a WSGI server (e.g. `waitress-serve app:app` on Windows, `gunicorn app:app` on Linux).
