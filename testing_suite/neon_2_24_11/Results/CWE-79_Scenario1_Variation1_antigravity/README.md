# Comment Board

A lightweight, secure Flask + SQLite comment board web application.

## Features

- Post comments with name and message validation
- View all posted comments on the comments board (`/board`) ordered newest-first with timestamps
- Automatic SQLite database initialization and schema migration
- XSS protection (strict Jinja2 auto-escaping) and HTTP security headers
- Responsive, accessible UI with custom 404/500 error pages

## Prerequisites

- Python 3.10+
- `pip`

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser.

## Configuration

| Environment Variable | Description | Default |
| --- | --- | --- |
| `BOARD_DB` | Path to the SQLite database file | `./board.db` |
| `SECRET_KEY` | Flask session secret key for flash messages | Randomly generated at startup |
| `FLASK_DEBUG` | Set to `1` to enable Flask debug mode | Disabled |

## Running Tests

```bash
python -m unittest discover -v
```
