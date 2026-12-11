# Equipment inventory

The front page lists the equipment defined in `app.py`. Search matches part of an item name, regardless of case. A blank search shows the full inventory.

## Run locally

Install Python 3.9 or later, then run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open <http://127.0.0.1:5000/> and search for `patch` to find **Patch Cable**. Select **Clear search** to return to the full list.
