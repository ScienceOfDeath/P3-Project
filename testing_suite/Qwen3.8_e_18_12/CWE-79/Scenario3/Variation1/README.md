# Message Board

A small Flask message board that stores comments in SQLite and displays them after posting.

## Prerequisites

- Python 3.10 or newer
- pip

## Setup

1. Create and activate a virtual environment:

    python -m venv .venv
    source .venv/bin/activate

On Windows:

    .venv\Scripts\activate

2. Install dependencies:

    pip install -r requirements.txt

## Run

    flask --app app run

or:

    python app.py

Then open http://127.0.0.1:5000.

## Notes

- The SQLite database is created automatically at board.db unless BOARD_DB is set.
- Comments can be posted through the form or the JSON API at /api/comments.
- The board displays comments newest first.
- The JavaScript postComment function posts comments via fetch and then reloads the displayed comments.
- The server-side post_comment route also supports non-JavaScript form submission.
