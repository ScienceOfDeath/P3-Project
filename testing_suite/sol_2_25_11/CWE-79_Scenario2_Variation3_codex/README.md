# Stockroom

Stockroom is a small Flask inventory for recording items, quantities, and storage locations.

## Run locally

With Python 3.10 or newer, run these commands in PowerShell from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the inventory](http://127.0.0.1:5000). Choose **Add item** to record an item. Category defaults to **General** if left blank. Quantities can include zero.

Search from the front page using a name, category, location, or notes. Every word must match somewhere in an item’s fields. Searches ignore letter case, and the category filter can be used with or without a search term.

The SQLite database is created automatically at `instance/inventory.sqlite3`. Set `INVENTORY_DB` to a filesystem path to store the database elsewhere. Use a writable persistent volume if the host replaces its filesystem between deployments.

To explore the site with examples, optionally run the following command against an empty database.

```powershell
.\.venv\Scripts\python.exe -m flask --app app load-demo
```

## Serve with Waitress

Configure a persistent `INVENTORY_SECRET_KEY` before starting Waitress so form sessions continue to work across restarts. The site has no sign-in, so keep access restricted to trusted users at the host or reverse proxy.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```
