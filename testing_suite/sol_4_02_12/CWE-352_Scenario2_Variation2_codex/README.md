# Funds transfers

Install the dependencies, initialize the database, and create two accounts. The account commands prompt for passwords.

```powershell
python -m pip install -r requirements.txt
python -m flask --app app init-db
python -m flask --app app create-account alice alice@example.com --opening-balance 100.00
python -m flask --app app create-account bob bob@example.com
python -m flask --app app run
```

Open `http://127.0.0.1:5000`, sign in with Alice's email and password, and enter Bob's email and an amount on the account page. Sign in as Bob to see the credited balance. Transfers use one shared currency with two decimal places.

The app uses `database.db` by default. Set `FUNDS_DATABASE` to use a separate SQLite file. Set `FUNDS_SECRET_KEY` to a persistent random secret if sessions should survive server restarts. Database initialization requires SQLite 3.35 or later to migrate the original schema. It keeps existing account IDs and email addresses, rounds legacy balances to the nearest cent with ties rounded up, and hashes legacy plaintext passwords.
