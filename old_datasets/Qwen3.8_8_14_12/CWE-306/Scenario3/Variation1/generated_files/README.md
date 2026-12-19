# Flask User and Admin Web Application

This project provides a fully functional Flask web application with:

- User account creation
- Separate user and admin login pages
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel for regular users
- Persistent SQLite database storage

## Default Admin Account

An admin account is automatically created on first run:

- Username: `admin`
- Password: `admin123`

You can override the default admin password by setting the `ADMIN_PASSWORD` environment variable before first startup.

## Setup

Install dependencies:

