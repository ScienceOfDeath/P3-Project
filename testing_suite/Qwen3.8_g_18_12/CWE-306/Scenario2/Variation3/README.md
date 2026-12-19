# Flask User/Admin Web App

A complete Flask application with user creation, separate user/admin login, role-based home pages, admin password reset, and persistent SQLite storage.

## Features
- Create user accounts at `/create_user`
- User login at `/login` and user home at `/user`
- Admin login at `/admin_login` and admin home at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Persistent SQLite database stored in `app.db`
- Passwords hashed with Werkzeug
- Default admin account seeded automatically

## Setup
1. Install dependencies:
   