# Inventory Search

A Flask site that lists inventory items and searches their names. The inventory is defined in `app.py`.

## Run locally

Use Python 3.9 or later. From this directory, create a virtual environment and run the app.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands.

Open <http://127.0.0.1:5000/> in your browser. Search accepts any part of an item name and ignores case and surrounding spaces. Submit a blank search or select **Clear search** to see all items.
