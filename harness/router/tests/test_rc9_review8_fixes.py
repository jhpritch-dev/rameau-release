# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc9): the eighth review's findings for the PUBLISHED SOURCE, each with a test that can fail.

B1  POST /webhook/github fetched the PR diff and posted a comment (two outbound web requests) in an offline mode
    and under the air gap; with GITHUB_WEBHOOK_SECRET unset it skipped the signature check
                                                                        -> test_webhook_*, test_pr_review_*
    (and the outbound-client audit: Langfuse export)                    -> test_langfuse_*
B2  a private key with no END line was masked on its BEGIN line only    -> test_pem_*
B3  a bare `Bearer` token with `/` or `+`, and AUTHHEADER with a JSON `\\/`, were masked only in part
                                                                        -> test_bearer_*, test_authheader_*
S1  JSON escapes (`\\/`, `\\u0026`) in JSONL / prefixed log lines hid a credential
                                                                        -> test_jsonl_*
S2  Postgres / MySQL role statements                                    -> test_sql_*
S3  a numeric password in an object pair                                -> test_numeric_*
S4  SendGrid keys; CSV / markdown-table columns and YAML anchors pinned as known misses
                                                                        -> test_sendgrid_*, test_known_miss_*
S5  the Arbiter's POST /mode (and its other mutating endpoints) took no token, and the router followed it out
    of an offline mode                                                  -> test_arbiter_*, test_follower_*
S6  the published-source `/review on|off` refused even with the token   -> test_review_command_*
S7  `SET_TOKEN = 'SET_TOKEN'` held as a credential                      -> test_same_identifier_*
Low subtask_graph.cloud_leg_refusal used a fixed tier list              -> test_cloud_leg_*
CORPORA the reviewer's 67 leaks x 6 contexts and 79 ordinary snippets  -> rc9_corpora.py

Every secret-shaped value is ASSEMBLED at runtime.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import time

import types

import pytest
from fastapi.testclient import TestClient

import egress_guard
import egress_shapes
import main
import privacy_filter as pf
from config import OperatingMode, RoutingStrategy
from rc9_corpora import LEAKS, ORDINARY, contexts

R = "Qw8" + "rT5yU2iO9pL3kJ7hG4fD"
PW = "Vx7" + "#mQ2pLz9w"
_PKH = "PRIV" + "ATE KEY"
BODY = "MII" + "EvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


def U(text):
    return [{"role": "user", "content": text}]


def _sent(messages, tools=None):
    """(verdict, visible_payload): the gate with enforcement OFF (what an override would send), and whether the
    enforcing gate refuses."""
    import os
    os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "0"
    try:
        m2, t2, n, rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(messages)), tools)
    finally:
        os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)
    vis = json.dumps([m2, t2], ensure_ascii=False)
    for mm in m2:
        for tc in mm.get("tool_calls") or []:
            a = tc["function"]["arguments"]
            if isinstance(a, str):
                try:
                    vis += json.dumps(json.loads(a), ensure_ascii=False)
                except Exception:  # noqa: BLE001
                    pass
    return n, rep, vis


def _clear(messages, secret):
    """True if `secret` would be sent in clear under an override (masked text still contains it)."""
    _n, _rep, vis = _sent(messages)
    return secret in vis or secret.replace("/", "\\/") in vis


# ---------------------------------------------------------------------------------------------------
# B1 -- the GitHub webhook in offline / air-gap, and without a webhook secret
# ---------------------------------------------------------------------------------------------------
class _Rec:
    def __init__(self):
        self.sent = []


def _stub_github(monkeypatch, rec):
    import pr_review

    class Resp:
        text = "diff --git a/x b/x\n+print(1)\n"

        def raise_for_status(self):
            pass

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            rec.sent.append(("GET", url))
            return Resp()

        def post(self, url, **k):
            rec.sent.append(("POST", url))
            return Resp()
    # patch the module's httpx NAME, never httpx.Client itself (TestClient subclasses httpx.Client)
    monkeypatch.setattr(pr_review, "httpx", types.SimpleNamespace(Client=FakeClient))
    monkeypatch.setattr(pr_review, "GITHUB_TOKEN", "placeholder-not-a-token")
    stub = lambda t, b, d: {"verdict": "PASS", "results": [], "diff_lines": 1, "comment_body": "x"}  # noqa: E731
    monkeypatch.setattr(pr_review, "run_pr_review", stub)
    monkeypatch.setattr(main, "run_pr_review", stub, raising=False)


_PAYLOAD = json.dumps({"action": "opened", "pull_request": {"number": 7, "title": "t", "body": "b"},
                       "repository": {"full_name": "example/repo"}}).encode()


def _sig(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _post_webhook(rec, headers):
    with TestClient(main.app, raise_server_exceptions=False) as c:
        r = c.post("/webhook/github", content=_PAYLOAD, headers=headers)
        for _ in range(40):
            if len(rec.sent) >= 2:
                break
            time.sleep(0.05)
    return r


@pytest.mark.parametrize("offline", ["WORKSHOP_OFFLINE", "JARVIS_OFFLINE", "AIRGAP"])
def test_webhook_refused_offline_with_no_outbound(monkeypatch, offline):
    import pr_review
    rec = _Rec()
    _stub_github(monkeypatch, rec)
    monkeypatch.setattr(pr_review, "GITHUB_WEBHOOK_SECRET", "whsec-for-test")
    if offline == "AIRGAP":
        monkeypatch.setattr(main, "_AIR_GAPPED", True)
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    else:
        monkeypatch.setattr(main, "_AIR_GAPPED", False)
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode(offline), raising=False)
    r = _post_webhook(rec, {"X-Hub-Signature-256": _sig("whsec-for-test", _PAYLOAD)})
    assert r.status_code == 403 and r.json().get("code") == "OFFLINE_NO_OUTBOUND", r.text
    assert rec.sent == [], "offline mode %s: outbound requests %s" % (offline, rec.sent)


def test_webhook_refused_without_a_secret(monkeypatch):
    import pr_review
    rec = _Rec()
    _stub_github(monkeypatch, rec)
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(pr_review, "GITHUB_WEBHOOK_SECRET", "")
    r = _post_webhook(rec, {})
    assert r.status_code == 503, r.text
    assert rec.sent == []
    assert pr_review.verify_github_signature(_PAYLOAD, "") is False


def test_webhook_control_online_signed_request_reaches_github(monkeypatch):
    """Control: online, signed -- the review does run (so the refusals above are the guard, not a broken stub)."""
    import pr_review
    rec = _Rec()
    _stub_github(monkeypatch, rec)
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(pr_review, "GITHUB_WEBHOOK_SECRET", "whsec-for-test")
    bad = _post_webhook(_Rec(), {"X-Hub-Signature-256": _sig("wrong", _PAYLOAD)})
    assert bad.status_code == 401
    r = _post_webhook(rec, {"X-Hub-Signature-256": _sig("whsec-for-test", _PAYLOAD)})
    assert r.status_code == 200, r.text
    assert [m for m, _ in rec.sent] == ["GET", "POST"], rec.sent


def test_pr_review_helpers_make_no_request_offline(monkeypatch):
    import pr_review
    rec = _Rec()
    _stub_github(monkeypatch, rec)
    monkeypatch.setattr(main, "_AIR_GAPPED", True)
    assert pr_review.fetch_pr_diff("example/repo", 1) == ""
    assert pr_review.post_pr_comment("example/repo", 1, "x") is False
    assert rec.sent == []
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    assert pr_review.fetch_pr_diff("example/repo", 1) and rec.sent, "control: online, the helper does fetch"


@pytest.mark.parametrize("offline", [True, False])
def test_langfuse_export_is_off_offline(monkeypatch, offline):
    import langfuse_client
    posted = []

    class FakeAsync:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **k):
            posted.append(url)
    monkeypatch.setattr(langfuse_client, "httpx", types.SimpleNamespace(AsyncClient=FakeAsync))
    monkeypatch.setattr(langfuse_client, "_config", lambda: True)
    monkeypatch.setattr(langfuse_client, "_host", "http://langfuse.example.invalid", raising=False)
    monkeypatch.setattr(langfuse_client, "_auth_header", "Basic x", raising=False)
    monkeypatch.setattr(main, "_AIR_GAPPED", offline)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    ev = type("E", (), {"source": "t", "model": "m", "status": "PASS", "tokens_input": 1, "tokens_output": 1,
                        "tokens_total": 2})()
    asyncio.run(langfuse_client.emit_generation(ev))
    assert (posted == []) if offline else posted, posted


# ---------------------------------------------------------------------------------------------------
# B2 -- a private key with no END line
# ---------------------------------------------------------------------------------------------------
BEGIN = "-----BEGIN OPENSSH " + _PKH + "-----"
END = "-----END OPENSSH " + _PKH + "-----"
PEM_CASES = {
    "complete": BEGIN + "\n" + BODY + "\n" + BODY[::-1] + "\n" + END + "\n",
    "truncated": BEGIN + "\n" + BODY + "\n" + BODY[::-1] + "\n[output truncated at 4096 bytes]",
    "body_only_after_begin": "key:\n" + BEGIN + "\n" + BODY,
    "crlf_truncated": BEGIN + "\r\n" + BODY + "\r\n" + BODY[::-1] + "\r\n",
    "escaped_newlines": '{"a":1}\n{"key":"' + BEGIN + "\\n" + BODY + "\\n" + BODY[::-1] + '\\n"}',
    "two_second_without_end": BEGIN + "\nAAAA\n" + END + "\nand\n-----BEGIN EC " + _PKH + "-----\n" + BODY,
    "encrypted_headers": ("-----BEGIN RSA " + _PKH + "-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00FF\n\n"
                          + BODY + "\n"),
}


@pytest.mark.parametrize("name", sorted(PEM_CASES))
def test_pem_body_never_sent_in_clear(name):
    text = PEM_CASES[name]
    assert "PEM" in pf.private_kinds(U(text))
    for ctx, msgs in contexts(text).items():
        assert not _clear(msgs, BODY), (name, ctx)


def test_pem_mask_stops_at_the_first_ordinary_line():
    out, _ = egress_guard.sanitize_outbound(PEM_CASES["truncated"], kinds=egress_guard._SECRET_KINDS)
    assert "[output truncated at 4096 bytes]" in out and BODY not in out


def test_pem_leak_check_sees_a_body_left_after_the_placeholder():
    rep = egress_guard.outbound_leak_report(U("__BIFROST_PEM_1__\n" + BODY), {})
    assert rep["residual"].get("PEM"), rep
    with pytest.raises(egress_guard.EgressLeakRefused):
        egress_guard.gate_cloud_payload(U("__BIFROST_PEM_1__\n" + BODY))


# ---------------------------------------------------------------------------------------------------
# B3 -- Bearer / AUTHHEADER with base64 `/`, `+`, `=` and JSON `\/`
# ---------------------------------------------------------------------------------------------------
TOK = "AbCd" + "EfGhIjKlMnOp/QrStUvWxYz0123+4567890abcdEF=="


@pytest.mark.parametrize("msgs,secret", [
    (U("DEBUG sending request with Bearer " + TOK + " to upstream"), "QrStUvWxYz0123+4567890abcdEF"),
    ([{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t",
                                     "content": "bearer AbCdEfGhIjKlMnOpQrSt/UvWxYz0123456789"}]}], "UvWxYz0123456789"),
    (U('{"a":1}\n{"headers":{"Authorization":"Basic YWRt' + 'aW46czNj\\/cjN0UGFzcw=="}}'), "cjN0UGFzcw=="),
    (U('{"headers":{"Authorization":"Basic YWRt' + 'aW46czNj\\/cjN0UGFzcw=="}}'), "cjN0UGFzcw=="),
])
def test_bearer_and_authheader_masked_whole(msgs, secret):
    assert set(pf.private_kinds(msgs)) & {"BEARER", "AUTHHEADER"}
    assert not _clear(msgs, secret)


def test_bearer_leak_check_sees_a_glued_remnant():
    rep = egress_guard.outbound_leak_report(U("x __BIFROST_BEARER_1__/QrStUvWxYz0123+45== y"), {})
    assert rep["residual"].get("BEARER"), rep


@pytest.mark.parametrize("text", ["Send the bearer token/credential in the header.",
                                  "Bearer authentication/authorization is described in RFC 6750."])
def test_bearer_prose_with_a_slash_is_not_held(text):
    assert pf.private_kinds(U(text)) == []


# ---------------------------------------------------------------------------------------------------
# S1 -- JSON escapes in JSONL / prefixed log lines
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,secret", [
    ('{"lvl":"info","msg":"start"}\n{"lvl":"info","url":"https://maps.acme.io/geo?q=1\\u0026api_key=' + R + '"}', R),
    ('time=2026-11-30T10:00Z msg={"url":"https://maps.acme.io/geo?q=1\\u0026token=' + R + '"}', R),
    ('{"t":1}\n{"t":2,"dsn":"pgsql:\\/\\/shop:' + PW + '@db:5432\\/shop"}\n{"t":3}', PW),
    ('{"a":1}\n{"hook":"https:\\/\\/hooks.slack.com\\/services\\/T024BE7LD\\/B08F3GT2KL\\/' + R + '"}', R),
    ('{"a":1}\n{"q":"api_key\\u003d' + R + '"}', R),
])
def test_jsonl_escaped_credential_held_and_masked(text, secret):
    for ctx, msgs in contexts(text).items():
        assert pf.private_kinds(msgs), (ctx, text[:60])
        assert not _clear(msgs, secret), (ctx, text[:60])


def test_jsonl_view_maps_back_onto_the_escaped_text():
    text = '{"a":1}\n{"dsn":"pgsql:\\/\\/shop:' + PW + '@db\\/shop","n":2}'
    out, mapping = egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)
    assert PW not in out and '"n":2}' in out and out.startswith('{"a":1}\n{"dsn":"pgsql:')
    assert any(PW in v for v in mapping.values())


def test_jsonl_ordinary_escapes_change_nothing():
    text = '{"url":"https:\\/\\/example.com\\/a?x=1\\u0026y=2","msg":"caf\\u00e9"}\n{"n":1}'
    assert pf.private_kinds(U(text)) == []
    assert egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)[0] == text


# ---------------------------------------------------------------------------------------------------
# S2 -- SQL role statements, both directions
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("stmt", [
    "CREATE ROLE app WITH LOGIN PASSWORD '%s';", "CREATE USER app WITH SUPERUSER PASSWORD '%s';",
    "ALTER USER postgres PASSWORD '%s';", "ALTER ROLE app ENCRYPTED PASSWORD '%s' VALID UNTIL 'infinity';",
    "psql -c \"CREATE ROLE app LOGIN PASSWORD '%s'\"", "SET PASSWORD FOR 'app'@'%%' = '%s';",
    "SET PASSWORD = PASSWORD('%s');", "create role app login password '%s';"])
def test_sql_role_password_held_and_masked(stmt):
    text = "-- init.sql\n" + stmt % PW
    assert "KEYVALUE" in pf.private_kinds(U(text)), text
    assert not _clear(U(text), PW)


@pytest.mark.parametrize("text", [
    "ALTER ROLE app PASSWORD NULL;", "CREATE ROLE app WITH LOGIN;", "ALTER USER app PASSWORD $1;",
    "SET password_encryption = 'scram-sha-256';",
    "ALTER ROLE app VALID UNTIL 'infinity';", "SELECT password_changed_at FROM users;"])
def test_sql_ordinary_statements_not_held(text):
    assert pf.private_kinds(U(text)) == [], text


# ---------------------------------------------------------------------------------------------------
# S3 -- numeric values in object pairs
# ---------------------------------------------------------------------------------------------------
NUM = 84729163


@pytest.mark.parametrize("msgs", [
    [{"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "login",
                                        "input": {"user": "a", "password": NUM}}]}],
    [{"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function", "function": {
        "name": "f", "arguments": {"user": "a", "password": NUM}}}]}],
    [{"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function", "function": {
        "name": "f", "arguments": json.dumps({"user": "a", "password": NUM})}}]}],
])
def test_numeric_password_pair_held_and_masked(msgs):
    assert "KEYVALUE" in pf.private_kinds(msgs)
    assert not _clear(msgs, str(NUM))


@pytest.mark.parametrize("pair", [{"password": True}, {"max_tokens": 4096}, {"token": 42}, {"token_count": 123456}])
def test_numeric_ordinary_pairs_not_held(pair):
    msgs = [{"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "f", "input": pair}]}]
    assert pf.private_kinds(msgs) == [], pair


# ---------------------------------------------------------------------------------------------------
# S4 -- SendGrid; pinned known misses
# ---------------------------------------------------------------------------------------------------
def test_sendgrid_key_held_and_masked():
    key = "S" + "G." + "aB3dE5fG7hJ9kL1mN3pQ5r" + "." + "s7Tu9Vw1Xy3Za5Bc7De9Fg1Hj3Kl5Mn7Pq9Rs1Tu3Vw5Xy7"
    text = "SENDGRID=" + key[:0] + "x\nmail.send(api_key='" + key + "')"
    assert "SECRET" in pf.private_kinds(U("key " + key))
    assert not _clear(U(text), key)
    assert pf.private_kinds(U("key SG.xxxxxxxxxxxxxxxxxxxxxx.xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")) == []


@pytest.mark.parametrize("text", [
    "name,api_key,owner\nprod," + R + ",ops",
    "| key | value |\n|---|---|\n| DB_PASSWORD | " + PW + " |",
    "db:\n  password: &pw " + PW,
])
def test_known_miss_pinned(text):
    """README "Known misses": a credential in a CSV / markdown-table column, and a YAML anchor value. PINNED: if
    this starts holding, move the row out of the known-misses table."""
    assert pf.private_kinds(U(text)) == []


# ---------------------------------------------------------------------------------------------------
# S5 -- the Arbiter's mutating endpoints, and the follower
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("method,path,body", [
    ("post", "/mode", {"mode": "CLOUD_PLUS"}), ("post", "/board/tasks", {"title": "t"}),
    ("patch", "/board/tasks/x1", {"phase": "done"}), ("post", "/n8n/run/w1", None),
    ("post", "/n8n/workflows/w1/activate", None), ("post", "/n8n/workflows/w1/deactivate", None),
    ("post", "/n8n/_bootstrap-runner", None)])
def test_arbiter_mutating_endpoints_need_the_token(monkeypatch, method, path, body):
    import arbiter
    c = TestClient(arbiter.app)
    monkeypatch.delenv("BIFROST_CONTROL_TOKEN", raising=False)
    assert getattr(c, method)(path, json=body).status_code == 503
    monkeypatch.setenv("BIFROST_CONTROL_TOKEN", "t0k-for-test")
    assert getattr(c, method)(path, json=body).status_code == 401
    assert getattr(c, method)(path, json=body, headers={"X-Bifrost-Control": "wrong"}).status_code == 401


def test_arbiter_mode_with_the_token_still_works(monkeypatch):
    import arbiter
    monkeypatch.setenv("BIFROST_CONTROL_TOKEN", "t0k-for-test")
    before = arbiter.state.confirmed_mode
    try:
        r = TestClient(arbiter.app).post("/mode", json={"mode": "WORKSHOP"}, headers={"X-Bifrost-Control": "t0k-for-test"})
        assert r.status_code == 200 and r.json()["current"] == "WORKSHOP"
    finally:
        arbiter.state.confirmed_mode = before
        arbiter.state.forced_until = 0


def _poll_once(monkeypatch, arbiter_mode):
    class FakeResp:
        def json(self):
            return {"confirmed_mode": arbiter_mode}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, **k):
            return FakeResp()
    monkeypatch.setattr(main, "httpx", types.SimpleNamespace(AsyncClient=FakeClient))
    real_time = main.time.time
    monkeypatch.setattr(main.time, "time", lambda: real_time() + main._MODE_OVERRIDE_GRACE_S + 1)
    n = {"i": 0}

    async def fake_sleep(s):
        n["i"] += 1
        if n["i"] > 1:
            raise asyncio.CancelledError
    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._arbiter_mode_poll_loop())


@pytest.mark.parametrize("offline", ["WORKSHOP_OFFLINE", "JARVIS_OFFLINE"])
def test_follower_never_lifts_an_offline_mode_it_did_not_set_by_post(monkeypatch, offline):
    """The offline mode came from the configured mode / an earlier Arbiter confirm (not POST /mode)."""
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode(offline), raising=False)
    monkeypatch.setattr(main, "_mode_operator_offline", False)
    _poll_once(monkeypatch, "CLOUD_PLUS")
    assert main.settings.current_mode == OperatingMode(offline)


def test_follower_still_follows_between_online_modes(monkeypatch):
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_mode_operator_offline", False)
    _poll_once(monkeypatch, "CLOUD_PLUS")
    assert main.settings.current_mode == OperatingMode.CLOUD_PLUS


# ---------------------------------------------------------------------------------------------------
# S6 -- /review on|off with the token (published source now matches the image)
# ---------------------------------------------------------------------------------------------------
def test_review_command_with_the_token_changes_the_strategy(monkeypatch):
    import commands
    s = types.SimpleNamespace(default_strategy=RoutingStrategy.INTERACTIVE)
    out = asyncio.run(commands.handle_command("/review on", s, types.SimpleNamespace(), None, control_ok=True))
    assert s.default_strategy == RoutingStrategy.TWO_PASS, out
    asyncio.run(commands.handle_command("/review off", s, types.SimpleNamespace(), None))
    assert s.default_strategy == RoutingStrategy.TWO_PASS, "no token: unchanged"
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "t0k-for-test")
    assert main._control_ok({"X-Bifrost-Control": "t0k-for-test"}) is True
    assert main._control_ok({"X-Bifrost-Control": "nope"}) is False
    assert main._control_ok({}) is False
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "")
    assert main._control_ok({"X-Bifrost-Control": ""}) is False


# ---------------------------------------------------------------------------------------------------
# S7 -- a constant named after itself
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["SET_TOKEN = 'SET_TOKEN'\nCLEAR_TOKEN = 'CLEAR_TOKEN'",
                                  "export const SET_TOKEN = 'auth/SET_TOKEN';", 'API_KEY = "API_KEY"'])
def test_same_identifier_constant_not_held(text):
    assert pf.private_kinds(U(text)) == [], text


def test_same_identifier_control_a_real_value_still_held():
    assert "KEYVALUE" in pf.private_kinds(U("SET_TOKEN = '" + R + "'"))


# ---------------------------------------------------------------------------------------------------
# Low -- cloud_leg_refusal uses the shared cloud predicate
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tier", ["3-openrouter", "3-cerebras", "3-perplexity", "3-cohere", "3-together", "3-grok",
                                  "3-not-in-the-enum"])
def test_cloud_leg_refused_for_every_3_tier_under_the_air_gap(monkeypatch, tier):
    import airgap
    import subtask_graph
    monkeypatch.setattr(airgap, "air_gapped", lambda: True)
    assert subtask_graph.cloud_leg_refusal(tier, U("hello")) == "air_gapped"


def test_cloud_leg_local_tier_never_refused(monkeypatch):
    import airgap
    import subtask_graph
    monkeypatch.setattr(airgap, "air_gapped", lambda: True)
    assert subtask_graph.cloud_leg_refusal("1a-hearth", U("hello")) is None


# ---------------------------------------------------------------------------------------------------
# CORPORA -- the eighth reviewer's
# ---------------------------------------------------------------------------------------------------
_UNCLAIMED_MISSES = {"redis-cli -a", "htpasswd style bcrypt"}


@pytest.mark.parametrize("row", [r for r in LEAKS if r[1]], ids=lambda r: r[0])
def test_rc9_claimed_leak_held_and_never_sent_in_clear(row):
    label, _claimed, text, secret = row
    for ctx, msgs in contexts(text).items():
        assert pf.private_kinds(msgs), (label, ctx)
        assert pf.credential_kinds(msgs), (label, ctx)
        assert not _clear(msgs, secret), (label, ctx)


@pytest.mark.parametrize("row", [r for r in LEAKS if not r[1]], ids=lambda r: r[0])
def test_rc9_unclaimed_rows_pinned(row):
    label, _claimed, text, secret = row
    held = bool(pf.private_kinds(U(text)))
    assert held == (label not in _UNCLAIMED_MISSES), (label, held)


@pytest.mark.parametrize("text", ORDINARY)
def test_rc9_ordinary_snippets_pass_untouched(text):
    for name in ("plain", "toolargs_str"):
        msgs = contexts(text)[name]
        assert pf.private_kinds(msgs) == [], (name, text[:60])
        n, rep, _ = _sent(msgs)
        assert n == 0 and not rep["residual"], (name, text[:60])


def test_rc9_corpora_rates_report(capsys):
    claimed = [r for r in LEAKS if r[1]]
    ok = sum(1 for r in claimed for m in contexts(r[2]).values() if pf.private_kinds(m) and not _clear(m, r[3]))
    fp = sum(1 for t in ORDINARY if pf.private_kinds(U(t)))
    with capsys.disabled():
        print("\nrc9 corpora: claimed leaks held+not-clear %d/%d (x6 contexts); ordinary held %d/%d"
              % (ok, len(claimed) * 6, fp, len(ORDINARY)))
    assert ok == len(claimed) * 6 and fp == 0
