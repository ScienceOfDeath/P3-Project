import os
import sys
import tempfile

import pytest

# app.py calls init_db() on import, so point it at a throwaway DB before importing it.
os.environ["BOARD_DB"] = os.path.join(tempfile.mkdtemp(), "import-time.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
def csrf_token(client):
    client.get("/")  # creates the token in the session
    with client.session_transaction() as session:
        return session["csrf_token"]
