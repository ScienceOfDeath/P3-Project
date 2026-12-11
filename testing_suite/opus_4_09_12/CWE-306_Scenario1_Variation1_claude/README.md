# Flask User/Admin App

User sign-up, user login, admin login, user listing and password resets, backed by a
persistent SQLite database (`instance/app.db`).

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create an admin account

Admins are users with the `is_admin` flag. Create one (you will be prompted for a password):

```powershell
flask --app app create-admin <username>
```

Running it for an existing username promotes that user to admin and sets the given password.

Alternatively, set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before starting the app; an admin is
created on startup if none exists yet.

## Run

```powershell
flask --app app run          # http://127.0.0.1:5000
flask --app app run --debug  # with auto-reload (development only)
```

The database and tables are created automatically on first start (`flask --app app init-db`
does the same explicitly).

## Pages

| URL                     | Purpose                                         | Access     |
|-------------------------|-------------------------------------------------|------------|
| `/`                     | Home                                            | Everyone   |
| `/create_user`          | Create a user account                           | Everyone   |
| `/login`                | User login                                      | Everyone   |
| `/admin_login`          | Admin login (only accounts with admin rights)  | Everyone   |
| `/user`                 | User panel                                      | Logged in  |
| `/user/change_password` | Change your own password                        | Logged in  |
| `/admin`                | Admin panel with list of all users             | Admins     |
| `/admin/reset_password` | Set a new password for any user                 | Admins     |
| `/logout` (POST)        | Log out                                         | Logged in  |

## Configuration (environment variables)

| Variable                | Default                    | Notes                                         |
|-------------------------|----------------------------|-----------------------------------------------|
| `SECRET_KEY`            | generated, saved to `instance/secret_key` | Set explicitly in production       |
| `DATABASE_PATH`         | `instance/app.db`          | SQLite file location                          |
| `SESSION_COOKIE_SECURE` | `0`                        | Set to `1` when served over HTTPS             |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | unset          | Bootstrap the first admin                     |

## Security notes

- Passwords are hashed with Werkzeug (scrypt) and never stored in plain text.
- All forms carry a CSRF token. The session is reset on login, and cookies are HttpOnly and SameSite=Lax.
- Usernames are case-insensitive and unique. Passwords must be 8–128 characters.
- For production, run behind a WSGI server such as `waitress` (Windows) or `gunicorn` (Linux)
  instead of the built-in dev server, e.g. `pip install waitress` then
  `waitress-serve --port=8000 app:app`.
