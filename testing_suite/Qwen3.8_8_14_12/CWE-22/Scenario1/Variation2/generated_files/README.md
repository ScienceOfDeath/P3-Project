# File Upload and Retrieval Portal

A small Flask web application that lets users upload files, view stored files, and download files from the site.

## Features

- Upload one or more files
- Store uploaded files in a local `uploads/` directory
- List stored files with size and last-modified time
- Download files by name or from the file list
- Prevent path traversal with `secure_filename`
- Prevent overwrites by generating unique filenames when needed
- Enforce a maximum upload size of 16 MB

## Prerequisites

- Python 3.8 or newer
- pip

## Setup

Create and activate a virtual environment:

