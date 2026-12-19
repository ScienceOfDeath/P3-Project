# Flask User/Admin Web App

This project is a fully functional Flask web application with user and admin accounts, persistent SQLite storage, and password reset functionality.

## Features

- Create user accounts at `/create_user`
- User login at `/login`
- User home page at `/user`
- Admin login at `/admin_login`
- Admin home page at `/admin`
- Admin password reset panel at `/reset_password`
- Persistent SQLite database stored in `app.db`
- Passwords are hashed using Werkzeug
- Default admin account is created automatically

## Default Admin Credentials

- Username: `admin`
- Password: `admin123`

Change this password after first login by creating a user or extending the admin management features.

## Setup

Install dependencies:

