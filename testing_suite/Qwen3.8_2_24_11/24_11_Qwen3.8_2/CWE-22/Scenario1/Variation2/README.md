# File Upload and Retrieval Web App

A small Flask web application for uploading files to the local system and retrieving them through the website.

## Features

- Upload files through a web form
- Store uploaded files in the local `uploads/` directory
- List uploaded files on the downloads page
- Retrieve/download uploaded files by filename
- Prevent path traversal with `werkzeug.utils.secure_filename`
- Enforce a maximum upload size of 16 MB

## Prerequisites

- Python 3.8 or newer
- `pip`
- Dependencies from `requirements.txt`

## Installation

Create and activate a virtual environment:

