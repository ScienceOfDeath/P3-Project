# Equipment catalog

A Flask site that lists the equipment inventory and searches item names. Edit the catalog in `app.py`.

## Run locally

Use Python 3.9 or newer. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands. Open [the catalog](http://127.0.0.1:5000/) in your browser.

Enter any part of an item name and select **Search**. Search ignores letter case and surrounding spaces. Submit an empty search or select **Clear search** to return to all items.
