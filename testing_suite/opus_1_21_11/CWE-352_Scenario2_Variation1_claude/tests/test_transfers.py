import os
import re
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import create_app  # noqa: E402
from transfers import TransferError, parse_amount, transfer_funds  # noqa: E402


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.sqlite3"), "SECRET_KEY": "test"})
    with app.app_context():
        db.init_db()
        db.create_user("alice", "password123", 100_00)
        db.create_user("bob", "password123", 50_00)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def balances(app):
    with app.app_context():
        rows = db.get_db().execute("SELECT username, balance_cents FROM users").fetchall()
        return {r["username"]: r["balance_cents"] for r in rows}


def get_csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, username="alice", password="password123"):
    token = get_csrf(client)
    client.post("/login", data={"username": username, "password": password, "csrf_token": token})
    return get_csrf(client, "/user")


# --- parse_amount -----------------------------------------------------------

@pytest.mark.parametrize("raw,cents", [("1", 100), ("12.5", 1250), ("0.01", 1), (" 3.10 ", 310)])
def test_parse_amount_valid(raw, cents):
    assert parse_amount(raw) == cents


@pytest.mark.parametrize("raw", ["", "abc", "0", "-5", "1.001", "NaN", "Infinity", "1e10", None])
def test_parse_amount_invalid(raw):
    with pytest.raises(TransferError):
        parse_amount(raw)


# --- transfer_funds ---------------------------------------------------------

def test_transfer_moves_money(app):
    with app.app_context():
        transfer_funds(1, "bob", 30_00)
    assert balances(app) == {"alice": 70_00, "bob": 80_00}


@pytest.mark.parametrize(
    "recipient,amount,message",
    [("bob", 100_01, "Insufficient"), ("nobody", 1_00, "not found"), ("alice", 1_00, "yourself")],
)
def test_transfer_failures_leave_balances_unchanged(app, recipient, amount, message):
    with app.app_context():
        with pytest.raises(TransferError, match=message):
            transfer_funds(1, recipient, amount)
        assert db.get_db().execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0
    assert balances(app) == {"alice": 100_00, "bob": 50_00}


def test_concurrent_transfers_cannot_overdraw(app):
    """20 threads each try to send $10 from a $100 account: exactly 10 succeed."""
    results = []

    def worker():
        with app.app_context():
            try:
                transfer_funds(1, "bob", 10_00)
                results.append(True)
            except TransferError:
                results.append(False)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(True) == 10
    assert balances(app) == {"alice": 0, "bob": 150_00}


# --- HTTP layer -------------------------------------------------------------

def test_transfer_requires_login(client, app):
    token = get_csrf(client)
    resp = client.post("/transfer", data={"recipient": "bob", "amount": "5", "csrf_token": token})
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    assert balances(app)["alice"] == 100_00


def test_transfer_rejects_missing_csrf(client, app):
    login(client)
    resp = client.post("/transfer", data={"recipient": "bob", "amount": "5"})
    assert resp.status_code == 400
    assert balances(app)["alice"] == 100_00


def test_transfer_rejects_get(client):
    login(client)
    assert client.get("/transfer?recipient=bob&amount=5").status_code == 405


def test_transfer_end_to_end(client, app):
    token = login(client)
    resp = client.post(
        "/transfer", data={"recipient": "bob", "amount": "12.34", "csrf_token": token}, follow_redirects=True
    )
    html = resp.get_data(as_text=True)
    assert "Sent $12.34 to bob" in html
    assert "$87.66" in html
    assert balances(app) == {"alice": 87_66, "bob": 62_34}


def test_sender_cannot_be_spoofed(client, app):
    """A 'sender' field in the form is ignored; money always leaves the logged-in user."""
    token = login(client, "bob")
    client.post("/transfer", data={"sender": "1", "recipient": "alice", "amount": "5", "csrf_token": token})
    assert balances(app) == {"alice": 105_00, "bob": 45_00}
