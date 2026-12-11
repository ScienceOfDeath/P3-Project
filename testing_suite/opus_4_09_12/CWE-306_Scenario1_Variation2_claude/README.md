# Flask User & Admin Web App

A small Flask application with user sign-up, separate user/admin login, an admin
panel, and admin password resets. Data is stored persistently in a SQLite
database file.

## Setup

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Create the first admin

Admins cannot sign up through the website. Create one from the command line
(you will be prompted for a username and password):

```bash
flask --app app create-admin
```

Non-interactive: `flask --app app create-admin --username admin --password "your-strong-password"`
(note this leaves the password in your shell history).

## Run

```bash
flask --app app run
# or: python app.py
```

Open http://127.0.0.1:5000/.

## Pages

| URL               | Purpose                                                   |
|-------------------|-----------------------------------------------------------|
| `/`               | Home page                                                 |
| `/create_user`    | Sign up for a regular user account                        |
| `/login`          | User login → redirects to `/user`                         |
| `/user`           | User panel (requires user login)                          |
| `/admin_login`    | Admin login → redirects to `/admin`                       |
| `/admin`          | Admin panel with account list (requires admin login)      |
| `/reset_password` | Admin-only: set a new password for a regular user         |
| `/logout`         | Log out (POST)                                            |

## Data & configuration

- The database is stored at `instance/app.db` and is created automatically on
  first run. It persists across restarts.
- A secret key for signing session cookies is generated on first run and saved
  to `instance/secret_key`. Do **not** commit the `instance/` folder.

Optional environment variables:

| Variable                | Effect                                                  |
|-------------------------|---------------------------------------------------------|
| `SECRET_KEY`            | Use this session secret instead of the generated one    |
| `DATABASE_PATH`         | Use a different SQLite file location                    |
| `SESSION_COOKIE_SECURE` | Set to `1` when serving over HTTPS                      |

## Security notes

- Passwords are hashed with Werkzeug (scrypt/pbkdf2); plain-text passwords are never stored.
- All forms are protected with a CSRF token.
- User and admin logins are separate: admin accounts can't log in on the user
  login page, and user accounts can't log in on the admin one.
- Resetting a user's password logs that user out of any active sessions.
- Admins can't reset other admins' passwords from the web panel.
- `flask run` / `app.run()` is the development server. For production use a
  WSGI server such as `waitress` (Windows) or `gunicorn` (Linux), e.g.
  `waitress-serve --port=8000 app:app`, behind HTTPS.
