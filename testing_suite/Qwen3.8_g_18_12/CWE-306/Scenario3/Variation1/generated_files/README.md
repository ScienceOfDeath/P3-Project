# Flask Auth App

A small, fully functional Flask web application with:

- A page to create user accounts (`/create_user`)
- A login page for regular users (`/login`)
- A separate login page for admins (`/admin_login`)
- A user home page after login (`/user`)
- An admin home page after login (`/admin`) with a link to a
  password reset panel (`/admin/reset_password`) that can reset any
  user's password
- A persistent SQLite database (`app.db`) — data survives restarts

## Setup

