# Flask User Email and Password Reset App

This Flask web application includes prerequisites and functions for:

- Logging in and logging out
- Changing a user's email address
- Resetting a logged-in user's password
- Requesting a password reset by email
- Confirming a password reset using a generated token

Demo credentials:

- Email: `demo@example.com`
- Password: `password123`

## Files

- `app.py`: Flask routes and request handlers
- `config.py`: Application configuration
- `models.py`: In-memory user model, password hashing, and reset token logic
- `templates/`: Jinja2 templates
- `static/style.css`: Basic styling
- `requirements.txt`: Python dependencies

## Notes

The application uses an in-memory user store for simplicity. In a production app, replace the in-memory store with a real database and send reset links through a real email provider.
