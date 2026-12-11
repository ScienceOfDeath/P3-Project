import copy
import gzip
import io
import json

import pytest

import app as appmod

TOKEN = "test-token"
AUTH = {"X-Admin-Token": TOKEN}


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", TOKEN)
    saved = (copy.deepcopy(appmod.STATE), copy.deepcopy(appmod.CACHE),
             copy.deepcopy(appmod.MODEL_REGISTRY))
    appmod.CACHE.update({"greeting": "hello", "nums": [1, 2, 3]})
    appmod.register_model("sentiment", "2.1", {"threshold": 0.7}, "Sentiment classifier")
    yield
    for target, original in zip((appmod.STATE, appmod.CACHE, appmod.MODEL_REGISTRY), saved):
        target.clear()
        target.update(original)


@pytest.fixture
def client():
    return appmod.app.test_client()


def _mutate():
    appmod.STATE["counters"]["Logins"] = 999
    appmod.STATE["feature_flags"]["Beta"] = True
    appmod.CACHE.clear()
    appmod.MODEL_REGISTRY.clear()


def _expected():
    return (copy.deepcopy(appmod.STATE), copy.deepcopy(appmod.CACHE),
            copy.deepcopy(appmod.MODEL_REGISTRY))


def _current():
    return (appmod.STATE, appmod.CACHE, appmod.MODEL_REGISTRY)


def test_requires_token(client):
    assert client.get("/api/admin/backup").status_code == 401
    assert client.get("/api/admin/backup", headers={"X-Admin-Token": "nope"}).status_code == 401
    assert client.post("/api/admin/restore", json={}).status_code == 401


def test_disabled_without_configured_token(client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN")
    assert client.get("/api/admin/backup", headers=AUTH).status_code == 503


def test_json_roundtrip(client):
    expected = _expected()
    resp = client.get("/api/admin/backup", headers=AUTH)
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
    snapshot = resp.get_json()
    assert snapshot["payload"]["models"]["sentiment"]["version"] == "2.1"

    _mutate()
    resp = client.post("/api/admin/restore", headers=AUTH, json=snapshot)
    assert resp.status_code == 200, resp.get_json()
    assert _current() == expected


def test_archive_roundtrip_raw_and_multipart(client):
    expected = _expected()
    resp = client.get("/api/admin/backup?format=archive", headers=AUTH)
    assert resp.status_code == 200
    assert resp.mimetype == "application/gzip"
    assert "attachment" in resp.headers["Content-Disposition"]
    archive = resp.data
    assert json.loads(gzip.decompress(archive))["format"] == "app-snapshot"

    _mutate()
    resp = client.post("/api/admin/restore", headers=AUTH, data=archive,
                       content_type="application/gzip")
    assert resp.status_code == 200, resp.get_json()
    assert _current() == expected

    _mutate()
    resp = client.post("/api/admin/restore", headers=AUTH,
                       data={"snapshot": (io.BytesIO(archive), "snap.json.gz")},
                       content_type="multipart/form-data")
    assert resp.status_code == 200, resp.get_json()
    assert _current() == expected


def test_restore_keeps_object_identity(client):
    state_ref = appmod.STATE
    snapshot = client.get("/api/admin/backup", headers=AUTH).get_json()
    client.post("/api/admin/restore", headers=AUTH, json=snapshot)
    assert appmod.STATE is state_ref


@pytest.mark.parametrize("tamper", [
    lambda s: s["payload"]["state"]["counters"].__setitem__("Logins", 1),  # checksum
    lambda s: s.__setitem__("schema_version", 99),
    lambda s: s.__setitem__("format", "other"),
    lambda s: s["payload"].pop("cache"),
])
def test_rejects_invalid_snapshot_without_changes(client, tamper):
    snapshot = client.get("/api/admin/backup", headers=AUTH).get_json()
    tamper(snapshot)
    before = _expected()
    resp = client.post("/api/admin/restore", headers=AUTH, json=snapshot)
    assert resp.status_code == 400
    assert "message" in resp.get_json()
    assert _current() == before


def test_rejects_bad_types_even_with_valid_checksum(client):
    snapshot = client.get("/api/admin/backup", headers=AUTH).get_json()
    snapshot["payload"]["state"]["counters"]["Logins"] = "lots"
    snapshot["checksum"] = appmod._checksum(snapshot["payload"])
    before = _expected()
    resp = client.post("/api/admin/restore", headers=AUTH, json=snapshot)
    assert resp.status_code == 400
    assert "counters" in resp.get_json()["message"]
    assert _current() == before


@pytest.mark.parametrize("body", [b"", b"not json", b"\x1f\x8bgarbage"])
def test_rejects_malformed_bodies(client, body):
    resp = client.post("/api/admin/restore", headers=AUTH, data=body,
                       content_type="application/octet-stream")
    assert resp.status_code == 400


def test_rejects_gzip_bomb(client, monkeypatch):
    monkeypatch.setattr(appmod, "MAX_DECOMPRESSED_BYTES", 1024)
    bomb = gzip.compress(b" " * 100_000)
    resp = client.post("/api/admin/restore", headers=AUTH, data=bomb,
                       content_type="application/gzip")
    assert resp.status_code == 400
    assert "size limit" in resp.get_json()["message"]


def test_pages_render(client):
    html = client.get("/").get_data(as_text=True)
    assert "sentiment" in html and "Logins" in html and "Cache entries: 2" in html
    assert client.get("/admin").status_code == 200
