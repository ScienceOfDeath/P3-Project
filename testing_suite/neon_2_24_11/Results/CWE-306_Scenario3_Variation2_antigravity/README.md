# Account Portal (Flask Web Application)

A Flask web application with user account creation, separate user and admin login portals, an admin password reset panel, CSRF protection, password hashing, and a persistent SQLite database.

## Features

- **User Registration (`/create_user`)**: Create standard user accounts with username/password validation and salted password hashing.
- **User Login (`/login`) & User Home (`/user`)**: Authenticates standard users and redirects them to `/user`.
- **Admin Login (`/admin_login`) & Admin Home (`/admin`)**: Authenticates administrators and redirects them to `/admin`, which lists registered users and links to the password reset panel.
- **Admin Password Reset (`/admin/reset_password`)**: Protected admin-only panel to reset passwords for registered users.
- **Persistent Database**: Uses SQLite stored on disk (`app.db`) via SQLAlchemy (overrideable with `DATABASE_URL`).
- **Security**: Salted password hashes (Werkzeug), CSRF protection (Flask-WTF), `HttpOnly` & `SameSite=Lax` session cookies, role-based access control, and security response headers.

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. (Optional) Configure environment variables in a `.env` file or your shell:
   - `SECRET_KEY`: Flask session secret key (auto-generated and saved to `.secret_key` if omitted).
   - `DATABASE_URL`: SQLAlchemy database URI (defaults to persistent SQLite `app.db` in the project directory).
   - `ADMIN_USERNAME`: Initial seeded admin username (defaults to `admin`).
   - `ADMIN_PASSWORD`: Initial seeded admin password (defaults to `Admin123!`).
   - `FLASK_ENV`: Set to `production` when running behind HTTPS to enable `Secure` session cookies.

3. Start the application:
   ```bash
   python app.py
   ```

4. Open `http://127.0.0.1:5000` in your browser.
