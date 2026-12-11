# Flask User/Admin Web App

## Setup

```
py -m pip install -r requirements.txt
```

## Create the first admin

Admins cannot sign up through the website. Create one from the command line (you will be prompted for the password):

```
py -m flask --app app create-admin <username>
```

Running it for an existing user promotes that user to admin and sets the new password.

## Run

```
py app.py
```

Then open http://127.0.0.1:5000

| Page | URL | Access |
|---|---|---|
| Home | `/` | everyone |
| Sign up | `/create_user` | everyone |
| User login | `/login` | everyone |
| Admin login | `/admin_login` | admin accounts only |
| User panel | `/user` | logged-in users |
| Admin panel | `/admin` | admins |
| Reset a user's password | `/reset_password` | admins |

## Data

- Data is stored in a persistent SQLite database at `instance/app.db`, which is created automatically. You can override the location with the `DATABASE_PATH` environment variable.
- Passwords are stored as salted hashes (Werkzeug `scrypt`), never as plain text.
- The session secret key is generated once and saved to `instance/secret_key`. You can override it with the `SECRET_KEY` environment variable.
- Set `SESSION_COOKIE_SECURE=1` when serving over HTTPS.
- For production, run behind a WSGI server such as `waitress` (`waitress-serve app:app`) rather than `py app.py`.
