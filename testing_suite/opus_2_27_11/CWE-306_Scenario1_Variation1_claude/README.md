# Flask User Accounts App

## Setup

```
py -m pip install -r requirements.txt
py -m flask --app app create-admin <admin-username>   # prompts for a password
py app.py                                             # http://127.0.0.1:5000
```

Data is stored in a SQLite file at `instance/app.db`, which is created automatically.
The session secret key is generated once and saved to `instance/secret_key`.

## Pages

| URL | Purpose |
|---|---|
| `/create_user` | Register a new (non-admin) account |
| `/login` | User login, which leads to `/user` (the user can change their own password there) |
| `/admin_login` | Admin login (only accounts with admin rights) |
| `/admin` | Admin panel listing all users |
| `/admin/reset_password` | Admin resets any user's password |

## Environment variables (optional)

- `SECRET_KEY`: overrides the generated key file
- `DATABASE`: path to the SQLite file
- `SESSION_COOKIE_SECURE=1`: set when serving over HTTPS
- `FLASK_DEBUG=1`: enables debug mode for `py app.py` (development only)

For production, run behind a WSGI server, e.g. `pip install waitress` then
`waitress-serve --port=8000 app:app`.
