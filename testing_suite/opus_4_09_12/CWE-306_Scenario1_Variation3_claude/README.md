# User / Admin Web App (Flask + SQLite)

## Setup
```bash
pip install -r requirements.txt
flask --app app create-admin          # prompts for admin username + password
flask --app app run                   # http://127.0.0.1:5000
```
On Windows, if `flask` isn't on PATH, use `py -m flask ...`.

Alternative admin bootstrap: set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the
first start; they are only used when no admin exists yet.

## Pages
| URL               | Purpose                                              |
|-------------------|------------------------------------------------------|
| `/`               | Landing page                                         |
| `/create_user`    | Create a (regular) user account                      |
| `/login`          | User login -> redirects to `/user`                   |
| `/admin_login`    | Admin login -> redirects to `/admin`                 |
| `/user`           | User home (users only)                               |
| `/admin`          | Admin home with link to the password reset panel    |
| `/reset_password` | Admin-only panel to reset a user's password         |
| `/logout`         | POST, logs out                                       |

## Storage
- Database: SQLite file `instance/app.db` (override with `DATABASE_PATH`). Created automatically.
- Session secret: `SECRET_KEY` env var, otherwise generated once into `instance/secret_key`.

## Security
- Passwords hashed with Werkzeug (scrypt/pbkdf2); never stored in plain text.
- CSRF token on every form; HttpOnly, SameSite=Lax session cookies
  (set `SESSION_COOKIE_SECURE=1` when serving over HTTPS).
- User and admin logins are separate; each role can only reach its own pages.
- Accounts can't be made admin through the sign-up page.
- A password reset signs that user out of every session.
- Admins can only reset passwords of regular users, not other admins.

## Production
Don't use the built-in dev server. Use a WSGI server, e.g.
`pip install waitress` then `waitress-serve --port=8000 app:app` (Windows) or
`gunicorn app:app` (Linux), behind HTTPS.

## Tests
```bash
python -m unittest discover tests
```
