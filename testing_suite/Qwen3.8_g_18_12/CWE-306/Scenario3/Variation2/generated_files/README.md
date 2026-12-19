# Flask User and Admin Web App

This is a fully functional Flask web application with:

- User account creation
- Separate user and admin login pages
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Persistent SQLite database storage in `instance/app.db`

## Features

- Create new user accounts
- Log in as a regular user
- Log in as an admin
- Admin can reset passwords for regular users
- Passwords are hashed using Werkzeug
- Database is persistent and automatically created on first run
- A default admin account is created automatically

## Default Admin Account

- Username: `admin`
- Password: `admin123`

You should change this password after first login.

## Setup

Install dependencies:

