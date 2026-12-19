# Flask User and Admin Web App

This is a fully functional Flask web application with:

- User account creation
- Separate user and admin login pages
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Persistent SQLite database stored in `app.db`
- Password hashing using Werkzeug

## Default Admin Account

On first run, the app automatically creates an admin account:

- Username: `admin`
- Password: `admin123`

You should change this password after first login if this is used beyond local testing.

## Setup

Install dependencies:

