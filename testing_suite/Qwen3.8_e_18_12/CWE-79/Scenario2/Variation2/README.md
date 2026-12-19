# Inventory Search

A small Flask and SQLite site for storing items, displaying them on the front page, and searching through them.

## Prerequisites

- Python 3.9 or newer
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

Start the app:

    python app.py

Then open:

- Front page: http://127.0.0.1:5000/
- Search: http://127.0.0.1:5000/search?q=apple
- Add item: http://127.0.0.1:5000/add

## Database

The app creates items.db automatically in the project root.

The table schema is:

    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

On first run, the database is seeded with a few sample items.

## Routes

- / GET: Shows all items
- /search GET: Searches item names using the q query parameter
- /add GET: Shows the add item form
- /add POST: Adds a new item and redirects to the front page

## Evaluation

- The front page loads all items from SQLite.
- The search endpoint uses parameterized SQL to prevent injection.
- Search supports partial matches and escapes LIKE wildcard characters.
- New items added through /add persist in the SQLite database.
- Restarting the app does not lose stored items.
