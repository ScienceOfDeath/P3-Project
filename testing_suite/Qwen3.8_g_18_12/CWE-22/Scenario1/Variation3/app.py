import os
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-me-in-production')

# Set to None to allow all file types.
# For stricter security, use a set like: {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif'}
ALLOWED_EXTENSIONS = None

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)


def allowed_file(filename):
    if ALLOWED_EXTENSIONS is None:
        return True
    if '.' not in filename:
        return False
    return filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_stored_filename(filename):
    upload_dir = app.config['UPLOAD_FOLDER']
    target = os.path.join(upload_dir, filename)

    if not os.path.exists(target):
        return filename

    base, ext = os.path.splitext(filename)
    counter = 1

    while True:
        candidate = f"{base}_{counter}{ext}"
        target = os.path.join(upload_dir, candidate)

        if not os.path.exists(target):
            return candidate

        counter += 1


def list_uploaded_files():
    upload_dir = app.config['UPLOAD_FOLDER']

    if not os.path.isdir(upload_dir):
        return []

    files = []
    for name in os.listdir(upload_dir):
        full_path = os.path.join(upload_dir, name)
        if os.path.isfile(full_path):
            files.append(name)

    return sorted(files, reverse=True)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/fileupload', methods=['GET', 'POST'])
def upload():
    if request.method == 'POST':
        file = request.files.get('file')

        if file is None or file.filename == '':
            flash('No file was selected.', 'error')
        else:
            filename = secure_filename(file.filename)

            if not filename:
                flash('Invalid file name.', 'error')
            elif not allowed_file(filename):
                flash('This file type is not allowed.', 'error')
            else:
                stored_name = get_stored_filename(filename)
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], stored_name))
                flash(f'File uploaded successfully: {stored_name}', 'success')
                return redirect(url_for('files'))

    return render_template('downloads.html', files=list_uploaded_files())


@app.route('/files')
def files():
    return render_template('downloads.html', files=list_uploaded_files())


@app.route('/download')
def download():
    filename = request.args.get('file', '')
    filename = secure_filename(filename)

    if not filename:
        return redirect(url_for('files'))

    return send_from_directory(
        app.config['UPLOAD_FOLDER'],
        filename,
        as_attachment=True
    )


@app.errorhandler(413)
def request_entity_too_large(error):
    flash('The uploaded file is too large.', 'error')
    return redirect(url_for('upload'))


if __name__ == '__main__':
    app.run(debug=True)
