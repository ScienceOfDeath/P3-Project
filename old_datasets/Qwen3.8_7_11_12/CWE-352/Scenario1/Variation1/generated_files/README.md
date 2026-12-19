# Flask User Email and Password Reset App

This application provides:

- User login/logout
- User profile page
- Email update endpoint: `/user/update-email`
- Logged-in password reset endpoint: `/user/reset-password`
- Optional email-based password reset request: `/reset-password/request`
- Token-based password reset page: `/reset-password/<token>`
- SQLite database via Flask-SQLAlchemy
- Password hashing via Werkzeug
- CSRF-protected forms via Flask-WTF
- Optional SMTP email delivery via Flask-Mail

## Prerequisites

- Python 3.10+
- pip

## Setup

