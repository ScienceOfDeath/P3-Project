# Flask User and Admin Web Application

This is a fully functional Flask web application with:

- User account creation
- User login and protected user panel
- Admin login and protected admin panel
- Admin-only user password reset page
- Persistent SQLite database storage
- Password hashing using Werkzeug
- Logout support for both users and admins

## Default Admin Account

A default admin account is created automatically on first run if no admin exists:

- Username: `admin`
- Password: `admin123`

For production use, change the admin password immediately and set a strong `SECRET_KEY` environment variable.

## Setup

Install dependencies:

