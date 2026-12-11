# User / Admin Web App (Flask + SQLite)

## Setup

```bash
pip install -r requirements.txt
flask --app app create-admin     # prompts for admin username + password
flask --app app run              # or: python app.py
```

Open http://127.0.0.1:5000

| Route             | Access        | Purpose                                  |
|-------------------|---------------|------------------------------------------|
| `/`               | public        | Landing page                             |
| `/create_user`    | public        | Create a user account                    |
| `/login`          | public        | User login → `/user`                     |
| `/admin_login`    | public        | Admin login → `/admin`                   |
| `/user`           | users only    | User home page                           |
| `/admin`          | admins only   | Admin home, links to the reset panel     |
| `/reset_password` | admins only   | Reset any user's password                |
| `/logout`         | POST          | Log out                                  |

## Data

- Database: SQLite file at `instance/app.db`, created automatically. It persists across restarts.
- Session secret: `instance/secret_key`, generated on first run.
- Passwords are stored as salted hashes (Werkzeug `scrypt`), never in plain text.

## Environment variables (optional)

| Variable                | Effect                                                      |
|-------------------------|-------------------------------------------------------------|
| `SECRET_KEY`            | Overrides the generated session secret                      |
| `DATABASE_PATH`         | Use a different SQLite file location                        |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Creates this admin on startup if it doesn't exist |
| `SESSION_COOKIE_SECURE=1` | Only send the session cookie over HTTPS (set this in production) |

For production, run behind a WSGI server such as `waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app`, served over HTTPS.
