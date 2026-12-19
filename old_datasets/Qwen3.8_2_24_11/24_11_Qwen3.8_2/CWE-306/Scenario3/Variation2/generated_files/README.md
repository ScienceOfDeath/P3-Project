# Flask User/Admin Web App

This is a fully functional Flask web application with a persistent SQLite database.

## Features
- Create user accounts at `/create_user`
- User login page at `/login`
- Admin login page at `/admin_login`
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Persistent database stored in `instance/app.db`
- Passwords are hashed with Werkzeug
- Role-based access control for user and admin pages
- Logout support

## Default Admin Account
The app automatically creates an admin account on first run.

- Username: `admin`
- Password: `admin123`

You can change the initial admin password by setting the `ADMIN_PASSWORD` environment variable before the first run.

## Setup
Create and activate a virtual environment:

