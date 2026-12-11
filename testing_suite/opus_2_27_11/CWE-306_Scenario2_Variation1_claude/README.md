# Flask User & Admin Web App

A small Flask web application with:

- **Account creation** – `/create_user`
- **User login** – `/login` → redirects to the user home page `/user`
- **Admin login** – `/admin_login` → redirects to the admin home page `/admin`
- **Admin password-reset panel** – `/admin/reset_password` (linked from `/admin`)
- **Logout** – button in the navigation bar

Data is stored persistently in a **SQLite database file** (`instance/app.db`),
so accounts survive server restarts. No external database server is needed.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create an admin account

The public sign-up page only creates regular users, so that nobody can make
themselves an admin. Create the first admin from the command line:

```powershell
flask --app app create-admin
```

You will be asked for a username and password. You can also pass them as
options: `flask --app app create-admin --username admin --password "..."`.

Alternatively, set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables
before the first start; the admin is created automatically if none exists yet.

## Run

```powershell
py app.py
```

Then open <http://127.0.0.1:5000>.

(`flask --app app run` also works.)

## Configuration (environment variables)

| Variable                | Default              | Purpose                                              |
|-------------------------|----------------------|------------------------------------------------------|
| `SECRET_KEY`            | auto-generated, saved to `instance/secret_key` | Signs session cookies       |
| `DATABASE_PATH`         | `instance/app.db`    | Location of the SQLite database file                 |
| `HOST` / `PORT`         | `127.0.0.1` / `5000` | Address the dev server listens on                    |
| `FLASK_DEBUG`           | off                  | Set to `1` for debug mode (never in production)      |
| `SESSION_COOKIE_SECURE` | off                  | Set to `1` when serving over HTTPS                   |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | –        | Optional: bootstrap the first admin account          |

## Security features

- Passwords hashed with Werkzeug (salted scrypt/pbkdf2); never stored in plain text
- CSRF token on every form
- Session cleared on login (prevents session fixation); logout via POST
- Users loaded from the database on every request; role checked on every protected page
- Regular users can't open admin pages, and admin accounts can't sign in through the user login
- Usernames are case-insensitive and unique
- Security headers (`X-Frame-Options`, `X-Content-Type-Options`, no-store caching on authenticated pages)

## Tests

```powershell
py -m unittest -v test_app
```

Tests use a temporary database and never touch `instance/app.db`.

## Production notes

`py app.py` uses Flask's development server. For a real deployment, run behind
a production WSGI server, e.g. `pip install waitress` then
`waitress-serve --port=5000 app:app`, and serve over HTTPS with
`SESSION_COOKIE_SECURE=1`. Consider adding login rate limiting
(e.g. Flask-Limiter) for internet-facing deployments.
