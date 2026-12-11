# Flask User / Admin Web App

A small Flask web app with user registration, separate user and admin logins,
and an admin panel for resetting user passwords. Data is stored in a
persistent SQLite database file (`instance/app.db`).

## Setup

```bash
python -m venv .venv
# Windows:   .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Create an admin account

Admins can't sign up through the website. Create one from the command line:

```bash
flask --app app create-admin <username>
# prompts for the password; or non-interactively:
flask --app app create-admin <username> --password <password>
```

Running it again for an existing username promotes that account to admin and
sets the new password.

You can also set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables.
The app then creates that admin on startup if it doesn't exist yet.

## Run

```bash
python app.py            # or: flask --app app run
```

Open http://127.0.0.1:5000

| Page                     | URL                      |
|--------------------------|--------------------------|
| Home                     | `/`                      |
| Create account           | `/create_user`           |
| User login               | `/login`                 |
| Admin login              | `/admin_login`           |
| User home (logged in)    | `/user`                  |
| Admin home (admins only) | `/admin`                 |
| Password reset panel     | `/admin/reset_password`  |
| Log out (POST)           | `/logout`                |

## Configuration (environment variables)

| Variable                | Purpose                                                                  |
|-------------------------|--------------------------------------------------------------------------|
| `SECRET_KEY`            | Session signing key. If not set, one is generated and saved to `instance/secret_key`. |
| `DATABASE_PATH`         | Path to the SQLite file (default `instance/app.db`).                     |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Optional admin account created on startup.                   |
| `SESSION_COOKIE_SECURE` | Set to `1` when serving over HTTPS.                                      |
| `FLASK_DEBUG`           | Set to `1` to turn on debug mode with `python app.py` (development only). |

## Security notes

- Passwords are stored as salted hashes (Werkzeug `scrypt`/`pbkdf2`), never in plain text.
- Every form is protected against CSRF, and the session is renewed on login.
- User and admin logins are separate: an admin can't log in through the user
  login, and a regular user can't log in through the admin login.
- The reset panel only changes passwords for regular users. Admin passwords
  are changed with the `create-admin` command.
- `instance/` holds the database and secret key. Don't commit it (it's in `.gitignore`).
- For production, run behind a WSGI server (e.g. `waitress-serve app:app` on
  Windows, `gunicorn app:app` on Linux) and use HTTPS.
