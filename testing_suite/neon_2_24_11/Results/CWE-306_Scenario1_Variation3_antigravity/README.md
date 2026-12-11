# User & Admin Portal (Flask + SQLite)

A Flask web application with user registration, separate user and admin login portals, role-based home pages, an admin password reset panel, and a persistent SQLite database.

## Features

- **Persistent SQLite Database (`app.db`)**: Stores user and admin accounts on disk with hashed passwords (Werkzeug `scrypt`) and role constraints.
- **User Account Creation (`/create_user`)**: Creates regular user accounts with username and password validation.
- **User Login (`/login`) & User Home (`/user`)**: Authenticates regular users and redirects them to their panel at `/user`.
- **Admin Login (`/admin_login`) & Admin Home (`/admin`)**: Authenticates administrators and redirects them to `/admin`, which includes a link to the password reset panel.
- **Admin Password Reset Panel (`/reset_password`)**: Restricted to authenticated admins; lists registered users and resets any user's password.
- **Security Prerequisites**: CSRF protection (`Flask-WTF`), hashed passwords, session fixation protection, `HttpOnly`/`SameSite` cookies, security headers, and strict role-based access control.

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```
   The app starts at `http://127.0.0.1:5000`.

### Initial Admin Account

On first startup, if no admin account exists in the database:
- If `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables are set, those credentials are used.
- Otherwise, an `admin` account is created with a randomly generated password printed to the terminal.

You can also create additional admin accounts at any time using the Flask CLI:
```bash
flask --app app create-admin
```

### Optional Environment Variables

| Variable | Description | Default |
| --- | --- | --- |
| `SECRET_KEY` | Flask session signing key | Auto-generated & saved to `.secret_key` |
| `DATABASE_PATH` | Path to SQLite database file | `./app.db` |
| `ADMIN_USERNAME` | Initial admin username | `admin` |
| `ADMIN_PASSWORD` | Initial admin password | Randomly generated on first run |
| `PORT` | Server port | `5000` |
| `FLASK_DEBUG` | Set to `1` to enable debug mode | `0` |
| `FLASK_ENV` | Set to `production` to enable `Secure` session cookies | unset |

## Running Tests

```bash
python -m unittest discover -s tests -v
```
