# File Upload and Retrieval Web Application

A secure Flask web application for uploading, storing, and retrieving files.

## Features

- Upload files through a web form
- Store uploaded files in a dedicated `uploads/` directory
- Download previously uploaded files by filename
- List stored files with size and last-modified time
- Sanitize uploaded filenames using `werkzeug.utils.secure_filename`
- Prevent path traversal during file retrieval
- Enforce a maximum upload size of 16 MB
- Restrict uploads to a configurable list of allowed file extensions

## Prerequisites

- Python 3.9 or newer
- `pip`
- A web browser

## Installation

1. Create and activate a virtual environment:

