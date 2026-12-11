# Account Portal

## Run locally

From the project directory, run these commands using Python 3.9 or newer.

```sh
python -m pip install -r requirements.txt
python -m flask --app app create-admin admin
python app.py
```

The administrator command prompts for a password of 12 to 128 characters and asks you to confirm it. Open [the portal](http://127.0.0.1:5000/) once the server starts.

## Use the portal

- Create a regular account from the home page and sign in through **User login**.
- Use **Admin login** with the account created at the command line.
- From the admin dashboard, choose **Reset a user's password** and enter their username and new password. The previous password stops working immediately, and existing sessions for that user are invalidated.

Usernames are case-insensitive and use 3 to 64 letters, numbers, periods, underscores, or hyphens. Passwords are stored as hashes.

## Database and configuration

The app creates and initializes `instance/accounts.sqlite3` automatically. The database persists across restarts and contains the accounts and the automatically generated session signing key. Keep the database file in a persistent, private location.

| Environment variable | Purpose |
| --- | --- |
| `ACCOUNT_DATABASE` | Overrides the database file path. Use an absolute path to keep it independent of the working directory. |
| `ACCOUNT_SECRET_KEY` | Overrides the session signing key. Keep the value stable across restarts and private. |
| `ACCOUNT_SECURE_COOKIES` | Set to `1` when serving the portal over HTTPS. Leave unset for local HTTP. |
