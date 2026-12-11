# Inventory

This Flask site stores item names in SQLite. The front page lists all items, newest first. Search matches any part of an item name and ignores case.

## Run locally

Use Python 3.9 or later. In PowerShell, run these commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the inventory](http://127.0.0.1:5000/) and use **Add an item**. The app creates `instance/inventory.sqlite3` on first launch. Keep that file to retain your inventory across restarts.
