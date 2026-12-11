# Comment Board

A Flask + SQLite web application where visitors can post comments and view all posted comments on a board.

## Prerequisites

- Python 3.10+
- `pip`

Install dependencies:

```bash
pip install -r requirements.txt
```

## Running the Application

```bash
python app.py
```

Then open `http://127.0.0.1:5000` in your browser.

### Optional Environment Variables

- `SECRET_KEY`: Secret key used for Flask sessions and CSRF protection (defaults to a generated random key per process).
- `DATABASE_PATH`: Custom path for the SQLite database file (defaults to `comments.db` in the project directory).
- `FLASK_DEBUG`: Set to `1` to enable Flask debug mode locally.

## Running Tests

```bash
python -m unittest test_app.py -v
```
