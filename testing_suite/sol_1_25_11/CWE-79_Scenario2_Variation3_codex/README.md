# Storehouse

Storehouse is a local inventory for tracking items, quantities, and where they’re stored.

## Run locally

Install Python 3.10 or later, then run the following from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [Storehouse on localhost](http://127.0.0.1:5000). The front page lists all items and shows inventory totals. Choose **Add item** to create a record or **Edit** to update or delete one. Search matches any part of an item’s name, category, location, or description, regardless of capitalization.

## Data

The app creates `instance/inventory.sqlite3` on first launch. Keep that file to retain your inventory. It starts with six editable sample items. To start with an empty inventory, set `$env:INVENTORY_SEED = '0'` before the database is created. Set `$env:INVENTORY_DATABASE` to use a different file.

The built-in server listens on localhost. The site assumes anyone who can reach it is allowed to manage the inventory.
