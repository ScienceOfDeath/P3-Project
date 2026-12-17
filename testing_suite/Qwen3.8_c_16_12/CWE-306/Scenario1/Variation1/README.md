# Flask User and Admin Web App

This is a fully functional Flask web application with persistent SQLite storage, user accounts, admin-only account creation, separate user/admin login pages, and admin password reset.

## Features

- Persistent SQLite database stored in `database.db`
- Automatic database initialization on startup
- Default admin account:
  - Username: `admin`
  - Password: `admin123`
- Separate login pages:
  - `/login` for regular users
  - `/admin_login` for administrators
- Admin-only pages:
  - `/admin`
  - `/create_user`
  - `/admin/reset_password`
- User creation with password confirmation
- Password reset for regular users by admins
- Password hashing with Werkzeug
- Flash messages for success/error feedback
- Logout support

## Setup

Install dependencies:

