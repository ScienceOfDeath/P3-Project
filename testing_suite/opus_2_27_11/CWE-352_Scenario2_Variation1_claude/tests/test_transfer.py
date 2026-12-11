import re
import threading
import uuid

import pytest

import db
from app import create_app
from banking import TransferError, format_cents, parse_amount, transfer_funds


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "test", "DATABASE": str(tmp_path / "t.db")})
    with app.app_context():
        db.create_user("alice", "alice-password", 10_000)  # $100.00
        db.create_user("bob", "bob-password", 0)
    return app


def balances(app):
    with app.app_context():
        rows = db.get_db().execute("SELECT username, balance_cents FROM users").fetchall()
        return {r["username"]: r["balance_cents"] for r in rows}


def do_transfer(app, sender_id, recipient, cents, request_id=None, **kw):
    with app.app_context():
        return transfer_funds(db.get_db(), sender_id, recipient, cents,
                              request_id or str(uuid.uuid4()), **kw)


# ------------------------------------------------------------ unit tests

@pytest.mark.parametrize("raw,cents", [("25", 2500), ("25.5", 2550), ("0.01", 1), (" 1.99 ", 199)])
def test_parse_amount_valid(raw, cents):
    assert parse_amount(raw) == cents


@pytest.mark.parametrize("raw", ["", "0", "0.00", "-5", "1.234", "abc", "1e3", "NaN", "inf", "1,00"])
def test_parse_amount_invalid(raw):
    with pytest.raises(TransferError):
        parse_amount(raw)


def test_format_cents():
    assert format_cents(123456789) == "1,234,567.89"
    assert format_cents(5) == "0.05"


def test_successful_transfer(app):
    do_transfer(app, 1, "bob", 2500)
    assert balances(app) == {"alice": 7500, "bob": 2500}


def test_recipient_lookup_is_case_insensitive(app):
    do_transfer(app, 1, "BOB", 100)
    assert balances(app)["bob"] == 100


@pytest.mark.parametrize("recipient,cents,msg", [
    ("bob", 10_001, "Insufficient"),
    ("nobody", 100, "not found"),
    ("alice", 100, "yourself"),
    ("bob", 0, "greater than zero"),
    ("bob", -100, "greater than zero"),
])
def test_rejected_transfers_change_nothing(app, recipient, cents, msg):
    with pytest.raises(TransferError, match=msg):
        do_transfer(app, 1, recipient, cents)
    assert balances(app) == {"alice": 10_000, "bob": 0}


def test_limit_enforced(app):
    with pytest.raises(TransferError, match="maximum"):
        do_transfer(app, 1, "bob", 5000, limit_cents=4999)


def test_duplicate_request_id_applied_once(app):
    rid = str(uuid.uuid4())
    do_transfer(app, 1, "bob", 1000, request_id=rid)
    with pytest.raises(TransferError, match="already been submitted"):
        do_transfer(app, 1, "bob", 1000, request_id=rid)
    assert balances(app) == {"alice": 9000, "bob": 1000}


def test_concurrent_transfers_never_overdraw(app):
    """20 threads each try to send $10 from a $100 balance: exactly 10 succeed."""
    results = []

    def worker():
        try:
            do_transfer(app, 1, "bob", 1000)
            results.append(True)
        except TransferError:
            results.append(False)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 10
    assert balances(app) == {"alice": 0, "bob": 10_000}


# ------------------------------------------------------------ HTTP tests

def csrf_from(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, username="alice"):
    token = csrf_from(client.get("/login").get_data(as_text=True))
    return client.post("/login", data={"username": username, "password": f"{username}-password",
                                       "csrf_token": token})


def test_user_page_requires_login(app):
    resp = app.test_client().get("/user")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_transfer_via_form(app):
    client = app.test_client()
    login(client)
    page = client.get("/user").get_data(as_text=True)
    rid = re.search(r'name="request_id" value="([^"]+)"', page).group(1)
    resp = client.post("/transfer", data={"csrf_token": csrf_from(page), "request_id": rid,
                                          "recipient": "bob", "amount": "12.34", "note": "lunch"},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert "Sent $12.34" in html and "Balance: <strong>$87.66" in html and "lunch" in html
    assert balances(app) == {"alice": 8766, "bob": 1234}


def test_transfer_without_csrf_rejected(app):
    client = app.test_client()
    login(client)
    resp = client.post("/transfer", data={"request_id": str(uuid.uuid4()),
                                          "recipient": "bob", "amount": "5"})
    assert resp.status_code == 400
    assert balances(app)["alice"] == 10_000


def test_transfer_requires_login(app):
    client = app.test_client()
    token = csrf_from(client.get("/login").get_data(as_text=True))
    resp = client.post("/transfer", data={"csrf_token": token, "request_id": str(uuid.uuid4()),
                                          "recipient": "bob", "amount": "5"})
    assert resp.status_code == 302
    assert balances(app)["alice"] == 10_000
