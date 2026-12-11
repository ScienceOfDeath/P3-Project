# Webpage – User & Admin Portal

Flask web application with user registration, separate user/admin logins,
and an admin password-reset panel. Data is stored in a persistent SQLite
database file (`instance/app.db`).

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create the first admin account

Admins cannot sign up through the website; create one from the command line:

```powershell
flask --app app create-admin
```

(You'll be prompted for a username and password. The database and its tables
are created automatically.)

If an admin forgets their password:

```powershell
flask --app app reset-admin-password
```

## Run

```powershell
flask --app app run          # or:  py app.py
```

Open http://127.0.0.1:5000

| URL                     | Purpose                                         |
|-------------------------|-------------------------------------------------|
| `/`                     | Landing page                                    |
| `/create_user`          | Create a user account                           |
| `/login`                | User login → redirects to `/user`               |
| `/admin_login`          | Admin login → redirects to `/admin`             |
| `/user`                 | User home page (users only)                     |
| `/admin`                | Admin home page with link to the reset panel    |
| `/admin/reset_password` | Admin panel to reset any user's password        |
| `/logout`               | Log out (POST, via the button in the nav bar)   |

## Configuration (environment variables)

| Variable                | Default                | Description                                  |
|-------------------------|------------------------|----------------------------------------------|
| `SECRET_KEY`            | generated, saved to `instance/secret_key` | Session signing key       |
| `DATABASE_PATH`         | `instance/app.db`      | SQLite database file location                |
| `SESSION_COOKIE_SECURE` | off                    | Set to `1` when serving over HTTPS           |
| `FLASK_DEBUG`           | off                    | Set to `1` for debug mode (never in production) |

## Security features

- Passwords hashed with Werkzeug (scrypt/pbkdf2); plaintext is never stored.
- CSRF token on every form.
- Session regenerated on login; HttpOnly + SameSite cookies; 8-hour session lifetime.
- Users and admins are separate roles: admin accounts can't use the user login
  and vice versa, and admins can only reset passwords of regular users.
- Parameterised SQL queries throughout.

## Tests

```powershell
py -m unittest discover -s tests -v
```

## Production

Use a WSGI server instead of the Flask dev server, e.g. on Windows:

```powershell
pip install waitress
waitress-serve --port=8000 app:app
```
