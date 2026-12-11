# Flask User/Admin Web App

## Setup
```
py -m pip install -r requirements.txt
py -m flask --app app create-admin <admin-username>     # prompts for a password
py app.py                                               # http://127.0.0.1:5000
```

## Pages
| URL               | Who            | Purpose                                     |
|-------------------|----------------|---------------------------------------------|
| `/`               | everyone       | Home page                                   |
| `/create_user`    | everyone       | Sign up for a user account                  |
| `/login`          | users          | User login, redirects to `/user`            |
| `/admin_login`    | admins         | Admin login, redirects to `/admin`          |
| `/user`           | logged-in user | User panel                                  |
| `/admin`          | admin          | Admin panel with a list of users            |
| `/reset_password` | admin          | Set a new password for any user             |
| `/logout`         | logged in      | POST only, ends the session                 |

## Storage
- The SQLite database is stored at `instance/app.db`. It is created automatically and keeps its data across restarts.
- The session key is stored in `instance/secret_key` and generated on first run. You can override it with the `SECRET_KEY` env var.
- Optional env vars: `DATABASE_PATH`, `SESSION_COOKIE_SECURE=1` (when serving over HTTPS), `FLASK_DEBUG=1`.
- `create-admin` also promotes an existing user to admin and sets their password.
