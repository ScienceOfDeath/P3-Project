# Flask account settings

Install the dependencies, configure a secret, create a user, and start Flask.
For PowerShell:

```powershell
python -m pip install -r requirements.txt
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
python -m flask --app app create-user person@example.com
python -m flask --app app run
```

The user creation command prompts for a password of 15 to 256 characters.
Visit http://127.0.0.1:5000 and sign in to manage your account. Both changes
require the current password. The new email becomes the sign-in address
immediately. Changing the password signs out all sessions, including the one
making the change. Changing the email signs out other sessions.

Flask creates the SQLite database at `instance/users.sqlite3` by default.
Set `DATABASE_PATH` to use a different persistent location. Set the same
`SECRET_KEY` across restarts and server processes. When hosting over HTTPS,
set `SESSION_COOKIE_SECURE=1` and serve the app with a production WSGI server.
