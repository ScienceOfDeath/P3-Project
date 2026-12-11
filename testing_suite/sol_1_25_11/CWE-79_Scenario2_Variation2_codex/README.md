# Inventory Search

Run the site locally with Python 3.9 or newer. Python includes SQLite, and the app creates `instance/inventory.sqlite3` automatically on first use.

On Windows, run these commands from the project folder in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app add-item "Claw hammer" --description "Steel head and rubber grip"
.\.venv\Scripts\python.exe -m flask --app app run
```

Open [the local inventory](http://127.0.0.1:5000/). The home page lists all saved items. Search matches any part of an item name or description regardless of case. An empty search shows the full inventory.

Run `add-item` again to add more items. The description is optional. Items persist in the SQLite file across restarts.

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe` after creating the virtual environment.
