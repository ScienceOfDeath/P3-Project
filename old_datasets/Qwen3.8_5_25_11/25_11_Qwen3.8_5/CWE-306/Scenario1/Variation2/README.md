# Flask User and Admin Web App

This is a fully functional Flask web application with persistent SQLite storage.

## Features

- Create user accounts
- User login
- Admin login
- User dashboard
- Admin dashboard
- Admin can reset a user's password
- Persistent SQLite database stored in `app.db`
- Passwords are hashed using Werkzeug

## Default Admin Account

The application automatically creates a default admin account on first run:

- Username: `admin`
- Password: `admin123`

You should change this password after first login.

## Setup

Install dependencies:

