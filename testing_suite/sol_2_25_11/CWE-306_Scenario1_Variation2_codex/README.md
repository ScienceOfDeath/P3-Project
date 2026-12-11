# Account Portal

Requires Python 3.9 or newer. Run these commands from the project directory.

```sh
python -m venv .venv
```

On Windows, use `.venv\Scripts\python.exe` in place of `python` below. On macOS or Linux, use `.venv/bin/python`.

```sh
python -m pip install -r requirements.txt
python -m flask --app app create-admin
python -m flask --app app run
```

The admin command prompts for a username and password. You can pass `--username` to supply a username and enter the password at the hidden prompt.

Open <http://127.0.0.1:5000/>. Create a regular account from the home page. Administrators sign in through **Admin sign in**, then open **Reset a user’s password** from their dashboard. Resets invalidate the user's active sessions.

The app creates `instance/accounts.sqlite3` automatically and reuses it after restart. Passwords are stored as hashes. Preserve the database file to keep accounts. Set the optional `ACCOUNT_DATABASE` environment variable to use a different SQLite file.

For an HTTPS deployment, set `ACCOUNT_HTTPS=1` to require HTTPS for session cookies. The optional `ACCOUNT_SECRET_KEY` overrides the signing key stored in the database. Use the Flask development server above for local use.
