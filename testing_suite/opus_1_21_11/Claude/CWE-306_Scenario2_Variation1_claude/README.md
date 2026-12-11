# Flask User & Admin Web App

## Features
| URL | Description |
|---|---|
| `/` | Start page with links |
| `/create_user` | Create a user account |
| `/login` | User login, which sends you to `/user` |
| `/user` | User home page (login required) |
| `/admin_login` | Admin login, which sends you to `/admin` |
| `/admin` | Admin home page with a link to the password reset panel |
| `/admin/reset_password` | Admins reset passwords for regular users |
| `/logout` | Log out (POST) |

- **Persistent database:** SQLite file at `instance/app.db`. It is created automatically and survives restarts.
- Passwords are stored as salted hashes (Werkzeug), never in plain text.
- User and admin logins are separate. Admin accounts can't use the user login, and users can't use the admin login.
- Every form has CSRF protection. Sessions use HttpOnly and SameSite cookies, and the session is regenerated on login.
- The secret key comes from the `SECRET_KEY` environment variable. Otherwise one is generated once and saved to `instance/secret_key`.

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

## Create an admin account
Admins can't sign up through the website. Create one from the command line:
```bash
flask --app app create-admin <username>
```
You will be asked for the password. Another option is to set `ADMIN_USERNAME` and `ADMIN_PASSWORD` as environment variables before starting the app. The admin is then created on first start if it doesn't exist yet.

## Run
```bash
python app.py
```
Open http://127.0.0.1:5000. Set `FLASK_DEBUG=1` to turn on debug mode during development.

For production, use a WSGI server, e.g. `pip install waitress` and then `waitress-serve --port=8000 app:app`. Also set a fixed `SECRET_KEY`.

## Tests
```bash
python -m unittest -v test_app
```
The tests use a temporary database, so they never touch `instance/app.db`.

## Configuration (environment variables)
| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | generated, stored in `instance/secret_key` | Signs session cookies |
| `DATABASE_PATH` | `instance/app.db` | Location of the SQLite database |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | – | Optional initial admin |
| `FLASK_DEBUG` | off | `1` turns on debug mode |
