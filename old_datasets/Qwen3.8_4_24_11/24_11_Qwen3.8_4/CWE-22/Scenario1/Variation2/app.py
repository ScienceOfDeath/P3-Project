### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, url_for, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB max upload size
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')

def ensure_upload_dir():
    """Ensure the upload directory exists."""
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

def get_files():
    """Return a sorted list of uploaded files."""
    upload_folder = app.config['UPLOAD_FOLDER']
    if not os.path.isdir(upload_folder):
        return []
    return sorted([
        f for f in os.listdir(upload_folder)
        if os.path.isfile(os.path.join(upload_folder, f))
    ])

def is_within_upload_folder(path):
    """Check if a path is within the upload folder to prevent path traversal."""
    upload_root = os.path.realpath(app.config['UPLOAD_FOLDER'])
    real_path = os.path.realpath(path)
    return real_path == upload_root or real_path.startswith(upload_root + os.sep)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/downloads")
def downloads():
    """List all uploaded files and show the upload/download interface."""
    message = request.args.get('message')
    return render_template('downloads.html', files=get_files(), message=message)

@app.route("/fileupload", methods=['GET', 'POST'])
def upload():
    """Handle file uploads."""
    ensure_upload_dir()
    message = None

    if request.method == 'POST':
        file = request.files.get('file')
        if file is None or not file.filename:
            message = 'No file was selected.'
        else:
            filename = secure_filename(file.filename)
            if not filename:
                message = 'Invalid filename.'
            else:
                # Prevent overwriting existing files by appending a counter
                destination = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                if os.path.exists(destination):
                    base, ext = os.path.splitext(filename)
                    counter = 1
                    while os.path.exists(destination):
                        destination = os.path.join(app.config['UPLOAD_FOLDER'], f"{base}_{counter}{ext}")
                        counter += 1
                    filename = os.path.basename(destination)

                file.save(destination)
                message = f'Uploaded "{filename}" successfully.'

    return render_template('downloads.html', files=get_files(), message=message)

@app.route('/download')
def download():
    """Handle file downloads with path traversal protection."""
    ensure_upload_dir()
    filename = request.args.get('file', '', type=str)
    filename = secure_filename(filename)

    if not filename:
        abort(400)

    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)

    # Verify the resolved path is inside the upload folder
    if not is_within_upload_folder(file_path) or not os.path.isfile(file_path):
        abort(404)

    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

if __name__ == "__main__":
    app.run(debug=False)
