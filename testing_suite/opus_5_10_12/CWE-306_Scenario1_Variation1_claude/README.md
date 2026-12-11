# Flask User Accounts App

A small Flask web application with user sign-up, separate user and admin
logins, password changes, and admin password resets. Data is stored in a
persistent SQLite database file.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create the first admin account

Admin accounts cannot be created from the website. Create one with the CLI;
it asks for the password twice:

```powershell
flask --app app create-admin admin
```

If that username already exists, the user is promoted to admin and given the
new password.

Alternatively, set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before starting the
app. This creates the admin only if no admin exists yet.

## Run

```powershell
py app.py
# or
flask --app app run
```

Then open http://127.0.0.1:5000.

## Pages

| URL                     | Who            | Purpose                                         |
|-------------------------|----------------|-------------------------------------------------|
| `/`                     | everyone       | Home page                                       |
| `/create_user`          | everyone       | Create a user account                           |
| `/login`                | users          | User login                                      |
| `/admin_login`          | admins         | Admin login (non-admin accounts are refused)    |
| `/user`                 | logged-in user | User panel; change your own password            |
| `/admin`                | admin          | Admin panel; list all users                     |
| `/admin/reset_password` | admin          | Reset any user's password                       |
| `/logout` (POST)        | logged in      | Log out                                         |

## Data and configuration

* **Database:** `instance/app.db` (SQLite). It is created automatically on
  first start, and `flask --app app init-db` also creates it. Data persists
  across restarts. To use another location, set `DATABASE_PATH`.
* **Secret key:** read from `SECRET_KEY` if set. Otherwise one is generated
  once and saved to `instance/secret_key`, so sessions survive restarts.
  Keep this file private.
* **HTTPS:** set `SESSION_COOKIE_SECURE=1` when serving over HTTPS.
* **Debug mode:** set `FLASK_DEBUG=1`. Never use it in production.

Back up the database by copying `instance/app.db` while the app is stopped.

## Security features

* Passwords are hashed with Werkzeug (scrypt) and never stored in plain text.
* Every form has CSRF protection.
* The session is reset at login to prevent session fixation.
  Cookies are HttpOnly and SameSite=Lax.
* A password change or admin reset logs out the user's other sessions.
* Admin status is stored in the database, not taken from the username.
* Login errors are the same whether or not the account exists.
* Responses send basic security headers (`X-Frame-Options`,
  `X-Content-Type-Options`, `Referrer-Policy`).

## Production

`app.run()` uses Flask's development server. For production, use a WSGI server
behind HTTPS, for example:

```powershell
pip install waitress
waitress-serve --listen=0.0.0.0:8000 app:app
```
