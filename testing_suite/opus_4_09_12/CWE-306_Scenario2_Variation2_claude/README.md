# Flask User/Admin Web App

A Flask app with user registration, separate user and admin logins, and an
admin password-reset panel. Data is stored in a persistent SQLite database at
`instance/app.db`.

## Setup

```bash
pip install -r requirements.txt
```

## Create the first admin account

Admins cannot sign up through the website. Create one from the command line:

```bash
flask --app app create-admin <username>                         # prompts for the password
flask --app app create-admin <username> --password <password>   # non-interactive
```

The database tables are created automatically. You can also create them
explicitly with `flask --app app init-db`.

## Run

```bash
flask --app app run          # or: python app.py
```

Then open http://127.0.0.1:5000

| URL                     | Purpose                                      |
|-------------------------|----------------------------------------------|
| `/`                     | Landing page                                 |
| `/create_user`          | Create a user account                        |
| `/login`                | User login, redirects to `/user`             |
| `/admin_login`          | Admin login, redirects to `/admin`           |
| `/user`                 | User home (login required)                   |
| `/admin`                | Admin home, links to the reset panel         |
| `/admin/reset_password` | Admin panel to reset regular users' passwords |
| `/logout`               | Log out (POST)                               |

## Configuration (optional environment variables)

- `SECRET_KEY`: session signing key. If unset, a random key is generated
  once and saved to `instance/secret_key`.
- `DATABASE_PATH`: path to the SQLite file. Default: `instance/app.db`.
- `SESSION_COOKIE_SECURE=1`: set this when serving over HTTPS.
- `FLASK_DEBUG=1`: enables debug mode with `python app.py`. Do not use in production.

## Security notes

- Passwords are hashed with Werkzeug's scrypt hashing. Plaintext passwords are never stored.
- Every form is protected by a CSRF token.
- User and admin accounts are kept separate: admins cannot use the user login,
  regular users cannot reach admin pages, and the reset panel can only change
  passwords of regular users.
