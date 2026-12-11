# Stockroom

Stockroom is a single-user Flask inventory for tracking items, quantities, categories, storage locations, and notes. The inventory starts empty.

## Run locally

Install Python 3.10 or later. From the project directory in PowerShell, run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [Stockroom](http://127.0.0.1:5000/) in your browser.

## Manage inventory

- Select **Add item** to create a record. Item name and quantity are required. A quantity of zero is valid.
- Use **Search** to find partial matches in item names, categories, storage locations, and notes. Search ignores case and matches every word you enter. Select **Clear search** to see all items again.
- Select **Edit** beside a record to update it or open the deletion confirmation.

The app automatically creates `instance/inventory.sqlite3` on first use. Records persist when the app restarts. Stop the app before copying that file as a backup. Set `INVENTORY_DATABASE` to use a different file.

The included server listens on localhost. To reuse form sessions across restarts, set `INVENTORY_SECRET_KEY` to a persistent random secret in the environment.
