# Flask User/Admin Web Application

This is a fully functional Flask web application with:

- Persistent SQLite database storage
- User account creation by admins only
- Separate login pages for users and admins
- Admin-only password reset page
- Password hashing using Werkzeug
- Session-based authentication
- Logout support

## Default Admin Account

On first run, the app creates a default admin account:

- Username: `admin`
- Password: `admin123`

You can override these values using environment variables:

- `ADMIN_USERNAME`
- `ADMIN_PASSWORD`
- `SECRET_KEY`

Example:

