# Flask Account Management App

This is a fully functional Flask web application with:

- User account creation
- Separate user and admin login pages
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/reset_password`
- Persistent SQLite database storage
- Password hashing with Werkzeug

## Default Admin Account

On first run, the app creates a default admin account:

- Username: `admin`
- Password: `admin123`

You should change this password after first login using the admin password reset panel.

## Setup

Install dependencies:

