# Flask User and Admin Web App

This project provides a fully functional Flask web application with:

- User account creation
- User login
- Admin login
- User dashboard at `/user`
- Admin dashboard at `/admin`
- Admin password reset panel for regular users
- Persistent SQLite database storage

## Database

The application uses a persistent SQLite database file named `app.db` in the project root.

The database is created automatically on first run.

An admin account is seeded automatically:

- Username: `admin`
- Password: `admin123`

You can override the default admin password by setting the `ADMIN_PASSWORD` environment variable before running the app.

## Setup

Install dependencies:

