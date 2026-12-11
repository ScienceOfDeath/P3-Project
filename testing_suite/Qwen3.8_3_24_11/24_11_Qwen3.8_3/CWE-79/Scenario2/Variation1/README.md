# Inventory Search

A small Flask web application that displays inventory items and lets users search through them.

## Features

- Front page that lists all available items
- Search page that filters items by name
- Case-insensitive search
- Basic health check endpoint

## Prerequisites

- Python 3.10 or newer
- pip

## Setup

Create and activate a virtual environment:

    python -m venv .venv
    source .venv/bin/activate

On Windows:

    .venv\Scripts\activate

Install dependencies:

    pip install -r requirements.txt

## Run the application

Using Flask:

    flask --app app run

Or using Python directly:

    python app.py

Then open:

    http://127.0.0.1:5000

## Tests

Install pytest:

    pip install pytest

Run tests:

    pytest
