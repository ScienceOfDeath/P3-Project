# Flask account settings

Use Python 3.9 or later. From the project directory, install the dependencies and start the local server.

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 and follow the profile link to sign in or create an account. The app creates the SQLite tables on startup and uses the existing database if present.

In **Account settings**, enter your current password to change your email address or password. New passwords must contain 15 to 128 characters. Changing your password ends all existing sessions and sends you to the login page.

The app saves email changes immediately after checking your password. Sign-in uses your username. New and updated email addresses must be unique regardless of letter case.

For an HTTPS deployment, set `SECRET_KEY` to a persistent, randomly generated secret shared by the app's workers, and set `SESSION_COOKIE_SECURE=1`. For local development, the default secret lasts until the app restarts.
