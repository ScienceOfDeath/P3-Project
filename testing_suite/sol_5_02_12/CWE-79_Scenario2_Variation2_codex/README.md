# Inventory Search

A Flask site for adding inventory items and searching them by name. SQLite is included with standard Python installations.

## Run locally

Use Python 3.9 or newer. From the project directory, create a virtual environment and start the app.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS and Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the inventory site](http://127.0.0.1:5000/) and add an item by name. The front page lists saved items in alphabetical order. Search matches any part of an item name regardless of case. An empty search shows the full inventory.

The app creates `instance/inventory.sqlite3` on first use and stores items there between runs. The directory must be writable by the Python process.
