# Flask User and Admin Web Application

This project is a fully functional Flask web application with:

- User login page
- Admin login page
- Admin-only user creation page
- Admin-only user password reset page
- Persistent SQLite database storage
- Password hashing with Werkzeug
- Default admin account creation on first run

## Default Admin Account

On first run, the application creates a default admin account:

- Username: `admin`
- Password: `admin123`

You can override the default admin credentials using environment variables:

- `ADMIN_USERNAME`
- `ADMIN_PASSWORD`

## Database

The application uses a persistent SQLite database stored at:

