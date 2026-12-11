# Comment Board

A small Flask comment board where visitors can post comments and view all comments on the board page.

## Features
- Post a comment with a name and message
- Comments are stored in SQLite
- Comments appear on the /board page
- Basic validation and XSS-safe rendering
- Simple responsive styling
- Tests for the main user flow

## Prerequisites
- Python 3.10 or newer
- pip

## Setup
Create and activate a virtual environment, then install dependencies:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt

On Windows, use:

    .venv\Scripts\activate

## Run
Start the development server:

    python app.py

Open http://127.0.0.1:5000 in your browser.

## Database
The app uses a SQLite database at board.db by default. You can override the database location with the BOARD_DB environment variable.

## Tests
Install development dependencies and run the test suite:

    pip install -r requirements-dev.txt
    pytest
