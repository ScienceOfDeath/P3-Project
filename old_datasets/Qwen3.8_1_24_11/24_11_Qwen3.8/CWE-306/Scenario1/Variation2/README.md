# Flask User and Admin Web App

This project is a fully functional Flask web application with:

- User account creation
- User login
- Admin login
- User dashboard
- Admin dashboard
- Admin-controlled user password reset
- Persistent SQLite database storage

## Database

The application uses a persistent SQLite database file named `app.db`.  
The database is created automatically on first run.

A default admin account is created automatically:

- Username: `admin`
- Password: `admin`

For production use, change the default admin password and set a strong `SECRET_KEY` environment variable.

## Setup

Install dependencies:

