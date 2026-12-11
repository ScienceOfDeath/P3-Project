# API key management

Install the dependencies and start the Flask app.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open the local address printed by Flask. Create an account and use the dashboard to generate an API key with an optional label. Copy the full key from the generation page. Each account has one active key, and generating another replaces it.

The app creates `instance/app.sqlite3` and its tables on startup. It stores a SHA-256 hash of each active key, along with its prefix, label, and creation time. Set `FLASK_DATABASE` to use another database file. Set `FLASK_SECRET_KEY` to a stable, random secret to keep login sessions valid across restarts or across multiple server processes.
