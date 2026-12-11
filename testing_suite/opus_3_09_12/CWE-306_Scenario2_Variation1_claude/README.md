# Flask User/Admin Web App

Separate login pages for users and admins, user sign-up, and an admin password-reset
panel. Data is stored in a persistent SQLite database file (`instance/app.db`).

## Setup

```powershell
py -m pip install -r requirements.txt
py -m flask --app app create-admin      # prompts for admin username + password
py app.py                               # http://127.0.0.1:5000
```

Admin accounts can't be created from the public sign-up page. You can create one with the
`create-admin` command above, or by setting `ADMIN_USERNAME` and `ADMIN_PASSWORD` before
the first start. In that case an admin is created only if none exists yet.

## Pages

| URL                     | Purpose                                         |
|-------------------------|-------------------------------------------------|
| `/`                     | Landing page                                    |
| `/create_user`          | Create a user account                           |
| `/login`                | User login, which redirects to `/user`          |
| `/admin_login`          | Admin login, which redirects to `/admin`        |
| `/user`                 | User home page (users only)                     |
| `/admin`                | Admin home page with link to the reset panel    |
| `/admin/reset_password` | Admin panel to reset any user's password        |
| `/logout`               | Log out (POST)                                  |

## Configuration (environment variables)

- `SECRET_KEY`: session signing key. If you don't set it, a random key is generated and saved
  to `instance/secret_key`, so sessions stay valid after a restart.
- `DATABASE`: path to the SQLite file (default `instance/app.db`).
- `SESSION_COOKIE_SECURE=1`: set this when the app is served over HTTPS.
- `FLASK_DEBUG=1`: turns on debug mode for development.

## Security

- Passwords are hashed with Werkzeug (scrypt/pbkdf2) and are never stored in plain text.
- Every form is protected by a CSRF token.
- Users and admins are kept apart: a user can't log in through the admin page or open admin
  pages, and admins can't reset other admins' passwords from the panel.
- The session is cleared when someone logs in, to prevent session fixation.

For production, run the app behind a WSGI server such as `waitress-serve --port=8000 app:app`
on Windows, or gunicorn on Linux.
