# Flask User and Admin Web Application

This project provides a fully functional Flask web application with:

- User account creation
- User login
- Admin login
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel for user accounts
- Persistent SQLite database storage

## Features

- Users can create accounts at `/create_user`
- Users can log in at `/login`
- Admins can log in at `/admin_login`
- Logged-in users are directed to `/user`
- Logged-in admins are directed to `/admin`
- Admins can reset user passwords from `/admin/reset_password`
- Passwords are hashed using Werkzeug
- Data is stored persistently in `app.db`

## Default Admin Account

On first run, the application creates a default admin account:

- Username: `admin`
- Password: `admin123`

You can override the default admin password by setting the `ADMIN_PASSWORD` environment variable before first startup.

## Setup

Install dependencies:

