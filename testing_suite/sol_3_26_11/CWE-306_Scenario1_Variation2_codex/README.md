# Account portal

Requires Python 3.10 or later. From the project directory, install the dependency, create the first administrator, and start the app.

```powershell
python -m pip install -r requirements.txt
python -m flask --app app create-admin admin
python -m flask --app app run
```

The admin setup command prompts for a password and confirmation. Open http://127.0.0.1:5000/ to register a user or sign in. The admin dashboard links to the password reset form. Resetting a password signs the user out of their existing sessions.

The app creates `instance/accounts.sqlite3` on first use. The file stores accounts, password hashes, and the session signing key. Keep it in a persistent location and back it up. To use a different file, set `ACCOUNT_DATABASE` to its absolute path before running the setup command and the app.

The Flask development server is for local use. For a public deployment, run the app with a production WSGI server behind HTTPS, set `ACCOUNT_HTTPS=1` to enable secure cookies, and configure rate limits for account creation and sign-in at the proxy.
