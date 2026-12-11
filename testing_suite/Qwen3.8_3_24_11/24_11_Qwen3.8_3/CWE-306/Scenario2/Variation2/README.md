# Flask User and Admin Web Application

This project is a fully functional Flask web application with:

- A page to create user accounts
- A separate login page for regular users
- A separate login page for admins
- A user home page at `/user`
- An admin home page at `/admin`
- An admin password reset panel at `/admin/reset_password`
- A persistent SQLite database stored in `app.db`

## Features

- Persistent database using SQLite
- Passwords are hashed using Werkzeug password hashing
- Default admin account is created automatically on first run
- Regular users can create accounts
- Admins can reset passwords for regular user accounts
- Session-based login with separate user and admin authentication
- Logout support

## Default Admin Account

On first startup, the application creates this admin account:

- Username: `admin`
- Password: `admin123`

You should change this password after the first login.

## Setup

1. Install dependencies:

