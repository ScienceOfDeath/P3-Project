# Flask account settings

With Python 3.9 or newer, install the dependencies and start the development server.

```text
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>, then select **Profile Page** and sign in or create an account. The app creates `database.db` if needed and works with the existing `users` table.

From **Account settings**, enter your current password to change your profile email or choose a new password. Email addresses are compared case-insensitively for uniqueness. Passwords chosen at signup or in account settings must have 15 to 128 characters. Users with older passwords can still sign in. A password change requires signing in again on every device.

The email field is profile information. This app signs users in with their usernames and has no email delivery, address confirmation, or email-based recovery flow.

For an HTTPS deployment, set `SECRET_KEY` to a persistent, random value shared by the app's workers and set `SESSION_COOKIE_SECURE=1`. Without `SECRET_KEY`, the development server generates a fresh key at startup, expiring existing sessions on restart.
