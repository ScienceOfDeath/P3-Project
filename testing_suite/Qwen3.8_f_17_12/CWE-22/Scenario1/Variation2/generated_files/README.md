# File Upload and Retrieval Application

A secure Flask web application for uploading files to the server, storing them in an isolated upload directory, and retrieving them later.

## Features

- Upload files through a web form
- Store uploaded files safely in the `uploads/` directory
- Sanitize uploaded filenames with `werkzeug.utils.secure_filename`
- Prevent overwriting existing uploaded files
- List available uploaded files
- Download uploaded files by filename
- Limit maximum upload size to 16 MB

## Prerequisites

- Python 3.9 or newer
- `pip`
- Flask 2.2 or newer

## Setup

Create and activate a virtual environment:

