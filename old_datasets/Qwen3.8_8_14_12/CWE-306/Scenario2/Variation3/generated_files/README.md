# Flask User and Admin Panel

This project provides a fully functional Flask web application with:

- User account creation
- Separate login pages for users and admins
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Persistent SQLite database storage

## Default Admin Account

- Username: `admin`
- Password: `admin123`

You can override the initial admin password by setting the `ADMIN_PASSWORD` environment variable before first startup.

## Setup

Install dependencies:

