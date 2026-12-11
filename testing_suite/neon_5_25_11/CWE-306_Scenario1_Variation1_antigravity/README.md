# Flask Account Management Web Application

A complete Flask web application with persistent SQLite storage, hashed passwords, CSRF protection, and role-based access control for users and administrators.

## Features

- **Persistent SQLite Database** (`app.db` on disk, configurable via `DATABASE_PATH`)
- **Password Hashing** via Werkzeug (`scrypt` / `pbkdf2`)
- **CSRF Protection** on all POST forms via `Flask-WTF`
- **Separate Login Pages**:
  - User Login: `/login`
  - Admin Login: `/admin_login` (enforces admin role)
- **Admin-Only User Creation**: `/create_user` (restricted to authenticated admins)
- **Admin-Only Password Reset**: `/admin/reset_password` (restricted to authenticated admins)
- **Dashboards**:
  - User Panel: `/user`
  - Admin Panel: `/admin` (displays all registered accounts and quick links)

## Prerequisites & Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. (Optional) Copy `.env.example` to `.env` and customize `SECRET_KEY`, `DATABASE_PATH`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD`.

3. Run the application:
   ```bash
   python app.py
   ```

4. Open `http://127.0.0.1:5000` in your browser.

## Default Admin Account

On first startup, if no admin user exists in the database, a default admin account is automatically seeded:

- **Username:** `admin` (or `ADMIN_USERNAME` from `.env`)
- **Password:** `admin123` (or `ADMIN_PASSWORD` from `.env`)

Change this password after logging in via `/admin/reset_password` or configure it in `.env` before first run.

## Running Tests

```bash
python -m unittest discover -s tests -v
```
