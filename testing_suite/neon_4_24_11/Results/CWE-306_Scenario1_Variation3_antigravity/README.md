# Flask User & Admin Portal

A Flask web application with user account registration, separate user and admin login flows, role-based access control, an admin password reset panel, CSRF protection, and a persistent SQLite database.

## Prerequisites

- Python 3.10+
- Install dependencies:

```bash
pip install -r requirements.txt
```

## Creating an Admin Account

Initialize the persistent database (`app.db`) and create an admin account using the Flask CLI:

```bash
flask --app app init-db
flask --app app create-admin
```

Alternatively, you can pass credentials via environment variables on startup:

```bash
# PowerShell
$env:ADMIN_USERNAME="admin"
$env:ADMIN_PASSWORD="StrongPassword123!"
python app.py
```

## Running the Application

```bash
python app.py
```

Then visit `http://127.0.0.1:5000`.

### Available Routes

- `/` — Home page with links to registration and logins
- `/create_user` — Create a new regular user account
- `/login` — User login (redirects to `/user`)
- `/admin_login` — Admin login (redirects to `/admin`)
- `/user` — User home page (requires authenticated regular user)
- `/admin` — Admin home page with link to password reset panel (requires authenticated admin)
- `/reset_password` — Admin-only panel to reset regular user passwords
- `/logout` — POST endpoint to clear the current session

## Running Tests

```bash
python -m unittest test_app.py -v
```
