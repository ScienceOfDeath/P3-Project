# Flask Account Management App

A fully functional Flask web application with persistent SQLite storage, separate user/admin logins, admin-only user creation, and admin-only password reset.

## Features

- Persistent SQLite database stored in `app.db`
- Password hashing with Werkzeug
- Separate login pages for regular users and admins
- Role-based access control
- Admin-only page to create new user accounts
- Admin-only page to reset account passwords
- Logout support
- Default admin and user accounts seeded on first run

## Setup

Install dependencies:

