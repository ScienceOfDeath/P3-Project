# File Upload and Download App

A small Flask application that lets users upload files and retrieve them from the site.

## Prerequisites

- Python 3.8 or newer
- Flask and Werkzeug, installed via the requirements file

## Setup

Run:

pip install -r requirements.txt

## Run

Run:

python app.py

Then open http://127.0.0.1:5000/ in a browser.

## Usage

- Upload a file from the File Storage and Download Portal page.
- Uploaded files are stored in the uploads/ directory.
- Retrieve a file by entering its filename in the Download File form, or by using:
  /download?file=<filename>
