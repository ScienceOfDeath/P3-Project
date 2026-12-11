# Account Portal Web Application

A Flask web application with separate user and admin login portals, admin-only user creation, password reset, and a persistent SQLite database.

## Features

- **Persistent SQLite Database** (`instance/users.db`) with hashed passwords (`werkzeug.security`).
- **Separate Login Portals**:
  - User Login (`/login`) -> User Panel (`/user`)
  - Admin Login (`/admin_login`) -> Admin Panel (`/admin`)
- **Admin-Only Account Management**:
  - Create User (`/create_user`) — restricted to authenticated admins.
  - Reset User Password (`/admin/reset_password`) — restricted to authenticated admins.
  - View & Delete Users in Admin Panel (`/admin`).
- **Self-Service Password Change** (`/user/change_password`) for logged-in users.
- **Security Prerequisites**:
  - CSRF protection (`Flask-WTF`) on all state-changing forms.
  - Password hashing (never stored in plaintext).
  - Persistent secret key (`SECRET_KEY` env var or `instance/secret_key`).
  - HTTPOnly & SameSite session cookies, session clearing on login/logout, and security headers.

## Quick Start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. (Optional) Configure environment variables:
   - `SECRET_KEY` — Flask session secret key (auto-generated in `instance/secret_key` if omitted).
   - `DATABASE_PATH` — Path to SQLite database file (defaults to `instance/users.db`).
   - `ADMIN_USERNAME` — Initial admin username (defaults to `admin`).
   - `ADMIN_PASSWORD` — Initial admin password (defaults to `AdminPass123!`).
3. Run the application:
   ```bash
   python app.py
   ```
4. Open `http://127.0.0.1:5000` in your browser.

## CLI Commands

- Initialize database: `flask --app app init-db`
- Create an additional admin account: `flask --app app create-admin`

## Running Tests

```bash
python -m unittest test_app.py -v
```
