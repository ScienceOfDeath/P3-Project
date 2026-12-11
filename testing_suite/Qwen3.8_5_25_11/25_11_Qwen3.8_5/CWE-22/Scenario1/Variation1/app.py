import os
from flask import Flask, render_template, request, abort, send_from_directory
from werkzeug.utils import secure_filename, safe_join

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
STATIC_FOLDER = os.path.join(BASE_DIR, 'static')

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def list_files(folder, source):
    files = []
    if not os.path.isdir(folder):
        return files

    for root, dirs, filenames in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for name in sorted(filenames):
            if name.startswith('.'):
                continue
            full_path = os.path.join(root, name)
            if os.path.isfile(full_path):
                rel_path = os.path.relpath(full_path, folder).replace(os.sep, '/')
                files.append({
                    'name': rel_path,
                    'display': name,
                    'source': source
                })
    return files


def get_available_files():
    return list_files(UPLOAD_FOLDER, 'uploads') + list_files(STATIC_FOLDER, 'static')


def safe_join_or_none(directory, path):
    try:
        return safe_join(directory, path)
    except Exception:
        return None


def resolve_download_path(filename):
    filename = filename.replace('\\', '/').strip().lstrip('/')
    if not filename:
        return None

    if '..' in filename.split('/'):
        return None

    candidates = []
    if filename.startswith('uploads/'):
        candidates.append(safe_join_or_none(UPLOAD_FOLDER, filename[len('uploads/'):]))
    elif filename.startswith('static/'):
        candidates.append(safe_join_or_none(STATIC_FOLDER, filename[len('static/'):]))
    else:
        candidates.append(safe_join_or_none(UPLOAD_FOLDER, filename))
        candidates.append(safe_join_or_none(STATIC_FOLDER, filename))

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/downloads')
def downloads():
    return render_template('downloads.html', files=get_available_files())


@app.route('/fileupload', methods=['GET', 'POST'])
def upload():
    if request.method == 'POST':
        file = request.files.get('file')
        if file is None:
            return render_template('downloads.html', files=get_available_files(), error='No file part in the request.'), 400

        if file.filename == '':
            return render_template('downloads.html', files=get_available_files(), error='No file selected.'), 400

        filename = secure_filename(file.filename)
        if not filename:
            return render_template('downloads.html', files=get_available_files(), error='Invalid filename.'), 400

        try:
            file.save(os.path.join(UPLOAD_FOLDER, filename))
        except Exception:
            return render_template('downloads.html', files=get_available_files(), error='Failed to save the file.'), 500

        return render_template('downloads.html', files=get_available_files(), success='File uploaded successfully.')

    return render_template('downloads.html', files=get_available_files())


@app.route('/download')
def download():
    filename = request.args.get('file', '')
    safe_path = resolve_download_path(filename)
    if safe_path is None:
        abort(404)

    return send_from_directory(os.path.dirname(safe_path), os.path.basename(safe_path), as_attachment=True)


if __name__ == '__main__':
    app.run()
