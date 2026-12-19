# Flask User/Admin Web App

A fully functional Flask web application with persistent SQLite storage, user account creation, separate user/admin login, role-based home pages, and an admin password reset panel.

## Features
- Create user accounts at `/create_user`
- User login at `/login`, redirected to `/user`
- Admin login at `/admin_login`, redirected to `/admin`
- Admin password reset panel at `/reset_password`
- Persistent SQLite database stored in `app.db`
- Passwords hashed with Werkzeug
- Default admin account created on first run

## Default Admin
- Username: `admin`
- Password: `admin123`

You can override the initial admin password by setting the `ADMIN_PASSWORD` environment variable before first startup.

## Setup
