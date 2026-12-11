# Stockroom

Stockroom is a local Flask inventory site. Add, edit, and delete items from your browser. Each item has a name, a quantity, and an optional category and description.

## Run locally

With Python 3.10 or later installed, run the following from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands. Open [Stockroom](http://127.0.0.1:5000), then select **Add item**.

## Storage and search

The app creates `instance/inventory.sqlite3` on first launch. Your inventory starts empty and survives restarts. Set the `INVENTORY_DATABASE` environment variable to use a different file.

Search checks item names, categories, and descriptions. Every search term must appear somewhere in an item, and capitalization is ignored. **Clear search** returns you to the full inventory.

The app runs on localhost by default and has no user accounts. If you run multiple server processes, set the same `INVENTORY_SECRET_KEY` for each process so they can read each other's session cookies.
