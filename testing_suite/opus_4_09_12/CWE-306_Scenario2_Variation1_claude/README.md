# Flask User/Admin Web App

## Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows  (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
python app.py                  # http://127.0.0.1:5000
```

On the **first start** the SQLite database `instance/app.db` is created and an
initial admin account is made. Its password is printed **once** in the console:

```
[setup] Initial admin account created: admin
[setup] Generated password: ....
```

To choose the credentials yourself, set `ADMIN_USERNAME` / `ADMIN_PASSWORD`
before the first start. You can also create (or reset) an admin at any time with:

```bash
flask --app app create-admin <username>
```

## Pages

| URL                     | Description                                   |
|-------------------------|-----------------------------------------------|
| `/`                     | Landing page                                  |
| `/create_user`          | Register a new user account                   |
| `/login`                | User login → redirects to `/user`             |
| `/admin_login`          | Admin login → redirects to `/admin`           |
| `/user`                 | User home (users only)                        |
| `/admin`                | Admin home with link to password reset panel  |
| `/admin/reset_password` | Admin panel to reset a user's password        |
| `/logout`               | Log out (POST)                                |

## Configuration (environment variables)

| Variable                | Default                    |
|-------------------------|----------------------------|
| `DATABASE_PATH`         | `instance/app.db`          |
| `SECRET_KEY`            | random, saved to `instance/secret_key` |
| `ADMIN_USERNAME`        | `admin` (first start only) |
| `ADMIN_PASSWORD`        | random (first start only)  |
| `SESSION_COOKIE_SECURE` | off (set `1` behind HTTPS) |
| `HOST` / `PORT`         | `127.0.0.1` / `5000`       |
| `FLASK_DEBUG`           | off (set `1` for dev)      |

## Tests

```bash
python -m unittest discover tests
```

For production, run behind a WSGI server, e.g. `pip install waitress` then
`waitress-serve --port=8000 app:app`.
