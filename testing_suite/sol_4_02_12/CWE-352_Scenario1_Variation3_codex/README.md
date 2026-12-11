# Flask account settings

Install the dependency and start the app with Python 3.9 or later.

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000/`, follow **Profile Page**, and sign in or create an account. From **Account settings**, enter your current password to change your email address or password. New passwords must be 15 to 128 characters. Changing your password keeps this browser signed in and invalidates your other sessions. Existing passwords continue to work until changed.

The app uses `database.db` beside `app.py`. Running `python app.py` creates the schema if needed. For a WSGI deployment, initialize a new database with `python -m flask --app app init-db` and give the application process write access to the database and its directory. Set `SECRET_KEY` to a persistent random secret shared by all workers and set `SESSION_COOKIE_SECURE=1` when serving over HTTPS. For local development without `SECRET_KEY`, restarting the app signs users out.
