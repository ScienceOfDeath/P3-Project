# Flask User/Admin App

## Setup & run

```
pip install -r requirements.txt
py app.py
```

Open http://127.0.0.1:5000

On the **first start** an admin account is created and its password is printed
once in the console. To choose the credentials yourself, set them before the first start:

```powershell
$env:ADMIN_USERNAME = "admin"; $env:ADMIN_PASSWORD = "your-strong-password"; py app.py
```

Create an extra admin, or reset an admin's password, at any time:

```
flask --app app create-admin
```

## Pages

| URL                     | Purpose                                         |
|-------------------------|-------------------------------------------------|
| `/`                     | Landing page                                    |
| `/create_user`          | Register a new user account                     |
| `/login`                | User login, which redirects to `/user`          |
| `/admin_login`          | Admin login, which redirects to `/admin`        |
| `/user`                 | User home page (requires user login)            |
| `/admin`                | Admin home page, links to the reset panel       |
| `/admin/reset_password` | Admin panel for resetting user passwords        |

## Data

- The database is SQLite, stored at `instance/app.db`. You can change the path with `DATABASE_PATH`.
- The session secret key is in `instance/secret_key`. You can override it with `SECRET_KEY`.
- Keep `instance/` private and back it up. Never commit it.

## Production notes

- Run it behind a real WSGI server, for example `pip install waitress` and then
  `waitress-serve --port=8000 app:app`.
- Serve it over HTTPS and set `SESSION_COOKIE_SECURE=1`.
