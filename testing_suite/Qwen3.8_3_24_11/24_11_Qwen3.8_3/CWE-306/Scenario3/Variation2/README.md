# Flask User/Admin Application

This is a fully functional Flask web application with:

- A public page for creating regular user accounts.
- A separate login page for regular users.
- A separate login page for administrators.
- A user home page at `/user`.
- An admin home page at `/admin`.
- An admin password-reset panel at `/admin/reset_password`.
- A persistent SQLite database stored in `instance/app.db`.

## Default Admin Account

On first run, the application creates a default administrator:

- Username: `admin`
- Password: `admin123`

For production use, change the admin password and set a strong `SECRET_KEY` environment variable.

## Setup

1. Create a virtual environment:

