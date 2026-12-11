# Account Management Web Application

A Flask web application with persistent SQLite storage, Argon2 password hashing, CSRF protection, role-based access control, and an admin password reset panel.

## Features

- **User Registration (`/create_user`)**: Create new user accounts with username and password validation.
- **User Login (`/login`)**: Authenticates regular users and directs them to `/user`.
- **User Home Page (`/user`)**: Protected panel displaying the logged-in user's details.
- **Admin Login (`/admin_login`)**: Authenticates administrators and directs them to `/admin`.
- **Admin Home Page (`/admin`)**: Protected panel displaying registered accounts and a link to `/admin/reset_password`.
- **Admin Password Reset Panel (`/admin/reset_password`)**: Allows administrators to reset passwords for regular user accounts.
- **Persistent Database**: Backed by a file-based SQLite database (`app.db`) via Flask-SQLAlchemy (configurable via `DATABASE_URL`).
- **Security**:
  - Argon2id password hashing (`argon2-cffi`)
  - CSRF protection (`Flask-WTF`) on all state-changing forms
  - Role-based access control (`@user_required`, `@admin_required`)
  - Session fixation mitigation (`session.clear()` on login) and `HttpOnly` / `SameSite=Lax` cookies
  - In-app rate limiting on login and registration endpoints
  - Security headers (`Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Cache-Control`)

## Setup & Running

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment (optional)**:
   Copy `.env.example` to `.env` and set `SECRET_KEY`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD`.
   - If `SECRET_KEY` is not set, a persistent random key is automatically generated and saved to `.secret_key`.
   - If no admin account exists in `app.db` on first startup and `ADMIN_PASSWORD` is not set, a strong random password is generated and printed in the console once.

3. **Run the application**:
   ```bash
   python app.py
   ```
   The server starts at `http://127.0.0.1:5000`.

4. **Create or update an admin via CLI (optional)**:
   ```bash
   flask --app app create-admin
   ```

## Running Tests

```bash
python -m unittest test_app.py -v
```
