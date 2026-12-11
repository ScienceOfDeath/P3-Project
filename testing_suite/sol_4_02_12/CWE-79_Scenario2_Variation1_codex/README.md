# Inventory

The home page lists the inventory. Search matches any part of an item name and ignores letter case and surrounding spaces. A blank search shows all items.

## Run locally

With Python 3.9 or later, run these commands from the project directory.

```sh
python -m venv .venv
```

In PowerShell, run:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, run:

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open [the local inventory site](http://127.0.0.1:5000/). The item names live in the `ITEMS` list in `app.py`.

## Run the tests

Use the virtual environment's Python to run `python -m unittest discover -s tests -v`.
