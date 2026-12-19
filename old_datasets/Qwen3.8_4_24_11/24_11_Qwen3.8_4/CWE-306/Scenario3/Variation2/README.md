# Flask Account App

A small Flask web application with persistent SQLite storage, user account creation, separate user/admin logins, protected user/admin home pages, and an admin password reset panel.

## Features
- Create user accounts at `/create_user`
- User login at `/login`
- Admin login at `/admin_login`
- User home page at `/user`
- Admin home page at `/admin`
- Admin password reset panel at `/admin/reset_password`
- Admin password change page at `/admin/change_password`
- Persistent SQLite database stored in the Flask `instance` folder

## Setup
1. Create and activate a virtual environment:
   - Windows:
     