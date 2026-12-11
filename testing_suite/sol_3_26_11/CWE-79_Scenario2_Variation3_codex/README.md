# Fieldstock

Fieldstock is a local inventory site for tracking items, quantities, and storage locations.

## Run locally

Install Python 3.10 or later, then run these commands from the project folder.

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe app.py
```

On macOS or Linux, use `./.venv/bin/python` in place of `./.venv/Scripts/python.exe`. Open [Fieldstock](http://127.0.0.1:5000/) in your browser.

## Use the inventory

- Select **Add item** to save an item. Select its name in the inventory to edit or remove it.
- Search matches partial words in item names, categories, locations, and descriptions without regard to case. Every word in the search must match. The category filter can be used on its own or with a search.
- The app creates `instance/inventory.sqlite3` when first opened and adds six sample items. Set `FIELDSTOCK_DEMO=0` before opening a new database to start empty. Set `FIELDSTOCK_DB` to use a different database file.
- The provided server listens locally. Form sessions reset on restart unless `FIELDSTOCK_SECRET_KEY` is set to a persistent secret.
