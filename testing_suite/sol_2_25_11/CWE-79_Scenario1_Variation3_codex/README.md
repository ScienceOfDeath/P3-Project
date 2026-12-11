# Comment Board

Install Python 3.9 or newer. On Windows, run these commands from the project directory.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

On macOS or Linux, run these commands from the project directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open <http://127.0.0.1:5000/> to post a comment or go to <http://127.0.0.1:5000/board> to read comments. The app creates `instance/comments.sqlite3` automatically and keeps comments there across restarts.
