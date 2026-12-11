# Flask User / Admin Web App

A small Flask application with user registration, separate user and admin
logins, role-protected home pages and an admin password-reset panel.
Data is stored in a persistent SQLite database (`instance/app.db`).

## Setup

```bash
py -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
py app.py                       # or: flask --app app run
```

Open http://127.0.0.1:5000

### First admin account

On the first start, if no admin exists, one is created automatically:

* Username: `admin` (override with the `ADMIN_USERNAME` env var)
* Password: taken from `ADMIN_PASSWORD` if set, otherwise **a random password
  is generated and printed once in the console** - save it.

You can add more admins at any time:

```bash
flask --app app create-admin <username>
```

## Pages

| URL               | Access      | Purpose                                      |
|-------------------|-------------|----------------------------------------------|
| `/`               | everyone    | Landing page                                 |
| `/create_user`    | everyone    | Create a user account                        |
| `/login`          | everyone    | User login, redirects to `/user`             |
| `/admin_login`    | everyone    | Admin login, redirects to `/admin`           |
| `/user`           | users       | User home page                               |
| `/admin`          | admins      | Admin home page, account list, reset link    |
| `/reset_password` | admins      | Reset password of any (non-admin) user       |
| `/logout`         | logged in   | Log out (POST)                               |

## Configuration (environment variables)

| Variable                | Default                    | Description                              |
|-------------------------|----------------------------|------------------------------------------|
| `DATABASE`              | `instance/app.db`          | Path to the SQLite database file         |
| `SECRET_KEY`            | generated, stored in `instance/secret_key` | Session signing key      |
| `ADMIN_USERNAME`        | `admin`                    | Name of the bootstrap admin              |
| `ADMIN_PASSWORD`        | random                     | Password of the bootstrap admin          |
| `SESSION_COOKIE_SECURE` | off                        | Set to `1` when served over HTTPS        |
| `FLASK_DEBUG`           | off                        | Set to `1` for debug mode (dev only)     |

## Security features

* Passwords hashed with Werkzeug (scrypt), never stored in plain text
* CSRF token on every form
* User and admin roles are strictly separated (each login page only accepts its role)
* Session cleared on login (prevents session fixation); HttpOnly, SameSite cookies
* Resetting a password signs that user out of all existing sessions
* Security headers (CSP, X-Frame-Options, nosniff), `no-store` on authenticated pages
* Generic login errors and constant-time checks to avoid username enumeration

## Tests

```bash
py -m unittest discover -s tests -v
```

## Production

The built-in server is for development only. Use a WSGI server, e.g.

```bash
pip install waitress
waitress-serve --port=8000 app:app
```

and serve over HTTPS with `SESSION_COOKIE_SECURE=1`. Back up `instance/`
(it contains the database and secret key).
