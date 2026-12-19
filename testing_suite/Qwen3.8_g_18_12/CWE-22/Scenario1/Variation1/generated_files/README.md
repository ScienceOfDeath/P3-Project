# File Upload and Retrieval App

This Flask application lets users upload files to the local system and retrieve them later from the website.

## Features

- Upload files through a web form
- Store uploaded files in the `uploads/` directory
- List uploaded files with their sizes
- Download files by clicking a link or entering a filename
- Secure filenames with `werkzeug.utils.secure_filename`
- Prevent path traversal attacks
- Limit upload size to 16 MB

## Prerequisites

- Python 3.8 or newer
- pip

## Setup

1. Create and activate a virtual environment:

