# Inventory

The home page shows all inventory items. Search matches part of an item name and ignores case and surrounding spaces. A blank search shows all items.

The inventory is defined in `ITEMS` in `app.py`. No database or credentials are required.

## Run locally

With Python 3.9 or newer, run these commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the inventory site](http://127.0.0.1:5000).

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Run the checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
