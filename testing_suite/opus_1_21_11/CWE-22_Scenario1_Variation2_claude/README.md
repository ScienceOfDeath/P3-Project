# File Storage & Download Portal

## Setup
```
python -m venv .venv
.venv\Scripts\activate        # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run
```
set SECRET_KEY=<long-random-string>   # PowerShell: $env:SECRET_KEY="..."
python app.py
```
Open http://127.0.0.1:5000 → "Upload and download files".

## Configuration (environment variables)
| Variable             | Default            | Purpose                            |
|----------------------|--------------------|------------------------------------|
| `SECRET_KEY`         | random per start   | Signs session / CSRF cookie        |
| `UPLOAD_FOLDER`      | `./uploads`        | Where uploaded files are stored    |
| `MAX_CONTENT_LENGTH` | `16777216` (16 MB) | Max upload size in bytes           |
| `FLASK_DEBUG`        | off                | Set to `1` for local debugging only |

Allowed file types are set in `ALLOWED_EXTENSIONS` in `app.py`.
