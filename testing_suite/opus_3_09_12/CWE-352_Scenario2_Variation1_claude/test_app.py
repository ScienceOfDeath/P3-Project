import re
import uuid

import pytest
from werkzeug.security import generate_password_hash

from app import app as flask_app, get_db, init_db, parse_amount, TransferError


@pytest.fixture
def client(tmp_path):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    with flask_app.app_context():
        init_db()
        db = get_db()
        for name, cents in (("alice", 100_00), ("bob", 50_00)):
            db.execute(
                "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
                (name, generate_password_hash("password123"), cents),
            )
    return flask_app.test_client()


def csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, username="alice"):
    return client.post(
        "/login",
        data={"username": username, "password": "password123", "csrf_token": csrf(client)},
    )


def send(client, recipient, amount, key=None, note=""):
    return client.post(
        "/transfer",
        data={
            "recipient": recipient,
            "amount": amount,
            "note": note,
            "idempotency_key": key or uuid.uuid4().hex,
            "csrf_token": csrf(client, "/user"),
        },
        follow_redirects=True,
    )


def balances():
    with flask_app.app_context():
        rows = get_db().execute("SELECT username, balance_cents FROM users").fetchall()
        return {r["username"]: r["balance_cents"] for r in rows}


def test_successful_transfer(client):
    login(client)
    resp = send(client, "bob", "25.50", note="lunch")
    assert b"Sent 25.50 to bob." in resp.data
    assert balances() == {"alice": 74_50, "bob": 75_50}
    assert b"lunch" in resp.data


def test_insufficient_funds_changes_nothing(client):
    login(client)
    resp = send(client, "bob", "100.01")
    assert b"Insufficient funds." in resp.data
    assert balances() == {"alice": 100_00, "bob": 50_00}


def test_exact_balance_allowed(client):
    login(client)
    send(client, "bob", "100")
    assert balances() == {"alice": 0, "bob": 150_00}


@pytest.mark.parametrize(
    "recipient, amount, message",
    [
        ("alice", "1", b"cannot transfer money to yourself"),
        ("nobody", "1", b"Recipient not found."),
        ("bob", "0", b"greater than zero"),
        ("bob", "-5", b"greater than zero"),
        ("bob", "abc", b"valid amount"),
        ("bob", "NaN", b"valid amount"),
        ("bob", "1.001", b"two decimal places"),
        ("bob", "1e999999", b"cannot exceed"),
    ],
)
def test_rejected_transfers(client, recipient, amount, message):
    login(client)
    resp = send(client, recipient, amount)
    assert message in resp.data
    assert balances() == {"alice": 100_00, "bob": 50_00}


def test_duplicate_submission_only_sends_once(client):
    login(client)
    key = uuid.uuid4().hex
    send(client, "bob", "10", key=key)
    resp = send(client, "bob", "10", key=key)
    assert b"already been submitted" in resp.data
    assert balances() == {"alice": 90_00, "bob": 60_00}


def test_requires_login(client):
    resp = client.post("/transfer", data={"csrf_token": csrf(client)})
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    assert client.get("/user").status_code == 302


def test_csrf_required(client):
    login(client)
    resp = client.post(
        "/transfer",
        data={"recipient": "bob", "amount": "10", "idempotency_key": uuid.uuid4().hex},
    )
    assert resp.status_code == 400
    assert balances() == {"alice": 100_00, "bob": 50_00}


def test_transfer_rejects_get(client):
    login(client)
    assert client.get("/transfer").status_code == 405


def test_register_and_login(client):
    client.post(
        "/register",
        data={"username": "carol", "password": "longenough", "csrf_token": csrf(client, "/register")},
    )
    resp = client.post(
        "/login",
        data={"username": "carol", "password": "longenough", "csrf_token": csrf(client)},
        follow_redirects=True,
    )
    assert b"Balance: <strong>0.00</strong>" in resp.data


def test_open_redirect_blocked(client):
    resp = client.post(
        "/login?next=//evil.example",
        data={"username": "alice", "password": "password123", "csrf_token": csrf(client)},
    )
    assert resp.headers["Location"] == "/user"


def test_parse_amount():
    assert parse_amount("12.5") == 12_50
    assert parse_amount(" 0.01 ") == 1
    assert parse_amount("1.000") == 1_00
    with pytest.raises(TransferError):
        parse_amount("Infinity")
