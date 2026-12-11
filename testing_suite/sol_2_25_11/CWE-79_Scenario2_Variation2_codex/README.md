# Inventory Search

Add items with a name and an optional description. The home page lists saved
items alphabetically. Search matches part of a name or description regardless
of case. An empty search shows the full inventory.

## Run locally

Use Python 3.9 or later. From the project directory, run these commands in
PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands.
Open [the inventory](http://127.0.0.1:5000/) in your browser.

SQLite comes with Python. The app creates `instance/inventory.sqlite3` on the
first run and keeps saved items there between runs. Set the
`INVENTORY_DATABASE` environment variable before startup to use a different
database file.
