# Fieldstock

Fieldstock is a local Flask inventory catalogue. The home page lists items and stock counts. Use **Add item** to save an item with a name, category, quantity, and optional description. Search matches text anywhere in the name, category, or description, regardless of case. Category filters can be combined with a search.

## Run locally

Install Python 3.9 or later. From the project directory, run these PowerShell commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [Fieldstock](http://127.0.0.1:5000/) in your browser. SQLite is included with Python. The app creates `instance/inventory.sqlite3` on first launch and adds six sample items.

To create a separate, empty inventory, set these variables before startup.

```powershell
$env:INVENTORY_DATABASE = "instance/my-inventory.sqlite3"
$env:INVENTORY_SEED_SAMPLES = "0"
.\.venv\Scripts\python.exe app.py
```

The seed setting applies when a database is initialized. Keep the SQLite file to preserve your inventory across restarts. This setup serves the app on your own machine, and anyone with access to the running site can add items.
