# Flask User/Admin App

## Setup

```sh
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000

On first start an admin account is created and its credentials are printed to the console
(username `admin` + random password). To choose them yourself, set `ADMIN_USERNAME` and
`ADMIN_PASSWORD` before the first start. To create or reset an admin later:

```sh
flask --app app create-admin
```

## Pages

| URL                     | Purpose                                     |
|-------------------------|---------------------------------------------|
| `/`                     | Landing page                                |
| `/create_user`          | Create a user account                       |
| `/login`                | User login, which redirects to `/user`      |
| `/admin_login`          | Admin login, which redirects to `/admin`    |
| `/user`                 | User home page (users only)                 |
| `/admin`                | Admin home page (admins only)               |
| `/admin/reset_password` | Admin panel for resetting user passwords    |
| `/logout`               | Log out (POST)                              |

## Data

The data is stored in a SQLite database at `instance/app.db`. You can change the location with
`DATABASE_PATH`. Passwords are hashed with scrypt. The session secret key is saved in
`instance/secret_key`, or set with `SECRET_KEY`. If you serve the app over HTTPS, set
`SESSION_COOKIE_SECURE=1`.

## Tests

```sh
python -m unittest discover tests
```
