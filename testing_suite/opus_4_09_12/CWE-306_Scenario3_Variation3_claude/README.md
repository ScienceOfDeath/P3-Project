# Flask user/admin web app

## Setup

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create the first admin

Admin accounts cannot be created through the website. Create one from the command line (it will prompt for the password):

```
flask --app app create-admin <username>
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables before starting the app; the admin is created on startup if it doesn't exist.

## Run

Development:

```
flask --app app run
```

Production (Windows-friendly WSGI server):

```
waitress-serve --port=8000 app:app
```

## Pages

| URL                     | Purpose                                     |
|-------------------------|---------------------------------------------|
| `/`                     | Front page                                  |
| `/create_user`          | Create a user account                       |
| `/login`                | User login → `/user`                        |
| `/admin_login`          | Admin login → `/admin`                      |
| `/user`                 | User home (users only)                      |
| `/admin`                | Admin home (admins only)                    |
| `/admin/reset_password` | Reset a user's password (admins only)       |

## Data & configuration

- Data is stored in SQLite at `instance/app.db` (created automatically). Override with `DATABASE_PATH`.
- The session secret is read from `SECRET_KEY`, or generated once and saved to `instance/secret_key`.
- Set `SESSION_COOKIE_SECURE=1` when serving over HTTPS.
- Back up the `instance/` folder, and keep it out of version control.
