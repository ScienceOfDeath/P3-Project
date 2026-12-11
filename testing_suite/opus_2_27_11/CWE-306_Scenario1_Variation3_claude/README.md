# Flask user/admin web app

## Setup

```bash
py -m pip install -r requirements.txt
py -m flask --app app create-admin      # prompts for admin username + password
py app.py                               # http://127.0.0.1:5000
```

Users can sign up themselves at `/create_user`. Admin accounts can only be created with the
`create-admin` command, so nobody can make themselves an admin through the website.

## Pages

| URL               | Purpose                                              |
|-------------------|------------------------------------------------------|
| `/`               | Landing page with links                              |
| `/create_user`    | Create a user account                                |
| `/login`          | User login, redirects to `/user`                     |
| `/admin_login`    | Admin login, redirects to `/admin`                   |
| `/user`           | User home page (users only)                          |
| `/admin`          | Admin home page with a link to the reset panel       |
| `/reset_password` | Admin panel for resetting a user's password          |
| `/logout`         | Log out (POST)                                       |

## Data

- The SQLite database is saved at `instance/app.db`, so data survives restarts.
  Set `DATABASE_PATH` to store it somewhere else.
- Passwords are stored as salted hashes (Werkzeug), never as plain text.
- The session secret is read from `SECRET_KEY`. If that's not set, one is generated and saved
  to `instance/secret_key`.

## Production notes

- Run it behind a real WSGI server (for example `waitress-serve --port=8000 app:app` on Windows,
  or gunicorn on Linux) and serve it over HTTPS.
- When using HTTPS, set `SESSION_COOKIE_SECURE=1`.
- Back up `instance/app.db`.
