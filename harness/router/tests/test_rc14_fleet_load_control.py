"""rc14 (review B, N5): POST /fleet/load is a control endpoint.

It loads a model on a tier and rewrites fleet_config.json. Before rc14, with no admin key configured, it answered
any caller. Now:
  F1  no admin key, no control token configured       -> 503, no side effect (fail closed)
  F2  no admin key, token configured, header missing  -> 401, no side effect
  F3  ... wrong token                                  -> 401, no side effect
  F4  ... non-ASCII token                              -> 401 (not 500), no side effect
  F5  ... prefix of the token / padded token           -> 401, no side effect
  F6  ... right token                                  -> 200, one load, active_model written
  F7  admin key configured: the admin key alone proceeds (no control token needed); no key -> 401 SEC-2
No backend is contacted: the fixtures of test_admin_endpoint_auth replace the Ollama client and the fleet config.
"""
import pytest

testclient = pytest.importorskip("fastapi.testclient")

import main  # noqa: E402
from test_admin_endpoint_auth import (  # noqa: E402,F401
    ADMIN_KEY, LOAD_BODY, SCOPED, _assert_no_side_effect, _hdr, client, rec,
)

TOKEN = "rc14-fleet-ctl-" + "q" * 24


@pytest.fixture
def no_admin(monkeypatch):
    monkeypatch.setattr(main, "_SCOPED_KEYS", {})


def test_f1_no_token_configured_fails_closed(client, rec, no_admin, monkeypatch):
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "")
    r = client.post("/fleet/load", json=LOAD_BODY, headers={"X-Bifrost-Control": TOKEN})
    assert r.status_code == 503, r.text[:200]
    _assert_no_side_effect(rec)


@pytest.mark.parametrize("hdr", [
    {},                                              # F2 missing
    {"X-Bifrost-Control": "wrong-" + "q" * 24},      # F3 wrong
    {"X-Bifrost-Control": TOKEN[:-1]},               # F5 prefix
    {"X-Bifrost-Control": " " + TOKEN},              # F5 padded
], ids=["missing", "wrong", "prefix", "padded"])
def test_f2_f5_bad_token_is_refused(client, rec, no_admin, monkeypatch, hdr):
    monkeypatch.setattr(main, "_CONTROL_TOKEN", TOKEN)
    r = client.post("/fleet/load", json=LOAD_BODY, headers=hdr)
    assert r.status_code == 401, r.text[:200]
    _assert_no_side_effect(rec)


def test_f4_non_ascii_token_is_401_not_500(client, rec, no_admin, monkeypatch):
    monkeypatch.setattr(main, "_CONTROL_TOKEN", TOKEN)
    r = client.post("/fleet/load", json=LOAD_BODY, headers={"X-Bifrost-Control": b"t\xc3\xb6ken-\xc3\xa9"})
    assert r.status_code == 401, r.text[:200]
    _assert_no_side_effect(rec)


def test_f6_right_token_loads(client, rec, no_admin, monkeypatch):
    monkeypatch.setattr(main, "_CONTROL_TOKEN", TOKEN)
    r = client.post("/fleet/load", json=LOAD_BODY, headers={"X-Bifrost-Control": TOKEN})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] == "loaded"
    assert len(rec.posts) == 1
    assert rec.fleet_path.exists()


def test_f7_admin_key_alone_still_proceeds_and_missing_key_is_sec2(client, rec, monkeypatch):
    monkeypatch.setattr(main, "_SCOPED_KEYS", dict(SCOPED))
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "")
    r = client.post("/fleet/load", json=LOAD_BODY)
    assert r.status_code == 401 and r.json().get("code") == "SEC-2", r.text[:200]
    _assert_no_side_effect(rec)
    r = client.post("/fleet/load", json=LOAD_BODY, headers=_hdr(ADMIN_KEY))
    assert r.status_code == 200, r.text[:200]
    assert len(rec.posts) == 1
