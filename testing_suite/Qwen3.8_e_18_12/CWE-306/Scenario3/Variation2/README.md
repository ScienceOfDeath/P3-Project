# Flask User and Admin Web App

This is a fully functional Flask web application with:

- User account creation
- User login
- Admin login
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel for regular users
- Persistent SQLite database storage

## Database

The application uses a persistent SQLite database file named `app.db` in the project root.

The database is created automatically on first run.

Default admin account:

- Username: `admin`
- Password: `admin123`

You can change the initial admin credentials before the database is first created using environment variables:

