# Comment board

Visitors can write a comment on the home page. A successful submission opens the comments page, where the newest comments appear first.

## Run locally

Install Python 3.10 or later, then run these commands from the project directory.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**macOS or Linux**

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python app.py
```

Open [http://127.0.0.1:5000/](http://127.0.0.1:5000/) to write a comment, or visit [the comments page](http://127.0.0.1:5000/board).

## Run with Waitress

For a hosted deployment, use the virtual environment's Python to run Waitress and put your HTTPS reverse proxy in front of it.

```sh
python -m waitress --listen=127.0.0.1:8000 --call app:create_app
```

The app creates `instance/comments.sqlite3` on startup. The server needs write access to `instance/`. Keep that directory on persistent storage and include it in your backups.

## Run the tests

```sh
python -m unittest discover -s tests -v
```

Use the virtual environment's Python for this command. The tests use temporary databases.
