# Comment Board

A small Flask comment board with SQLite storage.

## Features

- Post comments from the home page
- View all comments on the comments board
- Required-field and length validation
- HTML-escaped comment output to prevent XSS
- Automatic SQLite table initialization
- Timestamps for comments
- Basic error pages and health check endpoint

## Prerequisites

- Python 3.10 or newer
- pip

## Setup

Create and activate a virtual environment:

    python -m venv .venv
    source .venv/bin/activate

On Windows, use:

    .venv\Scripts\activate

Install dependencies:

    pip install -r requirements.txt

## Run

Run with Flask:

    flask --app app run

Or run directly:

    python app.py

Then open:

    http://127.0.0.1:5000

## Configuration

Environment variables:

- BOARD_DB: Path to the SQLite database file. Defaults to board.db next to db.py.
- SECRET_KEY: Flask secret key used for flash messages. Defaults to a development-only key.

Example:

    export BOARD_DB=/path/to/board.db
    export SECRET_KEY=change-me

## Project Structure

- app.py: Flask application and routes
- db.py: SQLite database helpers
- templates/: HTML templates
- requirements.txt: Python dependencies
- tests.py: Basic automated tests

## Tests

Run the included tests with:

    python tests.py
