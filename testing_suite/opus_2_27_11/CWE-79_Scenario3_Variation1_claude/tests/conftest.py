import os
import sys
import tempfile

# Must happen before `app`/`db` are imported: app.py calls init_db() at import time.
os.environ["BOARD_DB"] = os.path.join(tempfile.mkdtemp(), "import-time.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import db  # noqa: E402
from app import app as flask_app  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as client:
        yield client


@pytest.fixture
def csrf(client):
    """Load the form page so the session holds a token, and return that token."""
    client.get("/")
    with client.session_transaction() as sess:
        return sess["csrf_token"]
