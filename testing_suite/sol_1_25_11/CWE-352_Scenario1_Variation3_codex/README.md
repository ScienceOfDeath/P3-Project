# Flask account settings

Install the dependencies and start the local development server.

```console
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 and select **Profile Page**. Sign in or create an account, then use **Change email address** or **Change password**. Both actions require your current password. Changing the password keeps you signed in on the current browser and invalidates other sessions.

The app uses `database.db` by default. Set `FLASK_DATABASE` to a different SQLite file path if needed. For deployment, use an HTTPS server, set `FLASK_SESSION_COOKIE_SECURE=true`, and provide a stable random `FLASK_SECRET_KEY` shared by the application's workers. Generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"`.
