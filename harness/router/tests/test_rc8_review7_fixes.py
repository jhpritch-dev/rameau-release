# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc8): the seventh review's findings for the PUBLISHED SOURCE, each with a test that can fail.

B2  a credential behind a literal `\\n` / `\\t` / `\\r\\n` escape -- text pasted inside a JSON string, an OpenAI
    tool call's `arguments` -- was read with the escape's letter glued to the key (`nSECRET_KEY`)
                                                                        -> test_escaped_key_*
B3  `Authorization` written as a JSON key, a dict, a subscript, a call  -> test_quoted_authorization_*
B4  an offline mode set with POST /mode was lifted by the Arbiter poll 10 minutes later
                                                                        -> test_operator_offline_mode_*
B5  offline modes / air-gap still sent request text to web search and opened third-party pages
                                                                        -> test_offline_*_no_outbound
S1  /ap and /autopilot ignored the request's hold                       -> test_slash_ap_*
S2  /autopilot/submit decided the hold on `messages` but ran the body's `prompt`
                                                                        -> test_submit_hold_reads_body_prompt
S4  AWS secret behind a label, kubeconfig client-key-data, Slack webhook URL
                                                                        -> test_s4_*
S5  type annotations (password: SecretStr, apiKey: ApiKey;) held as credentials
                                                                        -> test_type_annotations_pass
CORPORA the reviewer's 40 leaks x 4 contexts, 71 ordinary snippets, 15 type annotations -> rc8_corpora.py

Every secret-shaped value is ASSEMBLED at runtime.
"""
import asyncio
import json

import pytest

import egress_guard
import main
import privacy_filter as pf
from config import OperatingMode, RoutingStrategy
from rc8_corpora import CREDS, KNOWN_MISSES, ORDINARY, TYPE_ANNOTATIONS, contexts

V = "Zq8" + "Lm4Rt7Vw2Kp9"


def _gate(messages, tools=None):
    try:
        m2, t2, _n, _rep = egress_guard.gate_cloud_payload(messages, tools)
    except egress_guard.EgressLeakRefused as e:
        return "refused", e.kinds
    return "sent", json.dumps([m2, t2])


def _not_in_clear(messages, secret):
    verdict, payload = _gate(messages)
    return verdict == "refused" or (secret is None or secret not in payload)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------------------------------------------
# B2 -- escaped line breaks
# ---------------------------------------------------------------------------------------------------
KEYS = ["password", "DB_PASSWORD", "DB_PASS", "MYSQL_PWD", "POSTGRES_PASSWORD", "passphrase", "client_secret",
        "GITHUB_TOKEN", "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "clientSecret", "accessToken", "dbPassword",
        "apiToken", "openaiApiKey", "PGPASSWORD", "apikey", "token", "secret", "SECRET_KEY", "API_KEY", "api_key",
        "apiKey", "secretKey", "auth_token", "private_key", "_authToken", "pwd", "pass"]
SEPS = ["=", ": ", " = ", ":= "]
ESCAPES = ["\n", "\t", "\r\n"]


def _cases():
    for k in KEYS:
        for sep in SEPS:
            for esc in ESCAPES:
                yield k, sep, esc


@pytest.mark.parametrize("key,sep,esc", list(_cases()))
def test_escaped_key_in_tool_arguments_string(key, sep, esc):
    """The text is written into a file through a tool call: its line breaks reach the router as `\\n`."""
    line = "x = 1" + esc + key + sep + '"' + V + '"' + "\n"
    for name in ("args_string", "content_escaped"):
        if name == "args_string":
            msgs = contexts(line)["args_string"]
        else:   # the same escaped text pasted as plain content (a log line, a JSON dump)
            msgs = [{"role": "user", "content": json.dumps({"content": line})}]
        assert pf.private_kinds(msgs), (key, sep, esc, name)
        assert pf.credential_kinds(msgs), (key, sep, esc, name)
        assert _not_in_clear(msgs, V), (key, sep, esc, name)


def test_escaped_dockerfile_env_and_php_define():
    for text in ("FROM python:3.12-slim\nENV DB_PASSWORD " + V + "\nCMD [\"python\"]\n",
                 "<?php\ndefine('DB_HOST', 'db');\ndefine('DB_PASSWORD', '" + V + "');\n",
                 '<?php\ndefine("DB_PASSWORD", "' + V + '");\n'):
        for ctx, msgs in contexts(text).items():
            assert pf.private_kinds(msgs), (text[:20], ctx)
            assert _not_in_clear(msgs, V), (text[:20], ctx)


def test_escape_boundary_control_no_key_no_hold():
    """Control: the same escaped shapes with a NON-credential key do not hold."""
    msgs = contexts("x = 1\nlog_level = \"" + V + "\"\n")["args_string"]
    assert pf.private_kinds(msgs) == []


# ---------------------------------------------------------------------------------------------------
# B3 -- Authorization as code / JSON
# ---------------------------------------------------------------------------------------------------
B = "YWRtaW46aHVu" + "dGVyMjJ4eQ=="
T = "Kq7" + "Wm2Zr9Lp4Xv8Nt3Bc6"
AUTH_FORMS = {
    "plain_header_basic": "Authorization: Basic " + B,
    "plain_header_token": "Authorization: Token " + T,
    "json_basic": '{"Authorization": "Basic ' + B + '"}',
    "json_token": '{"Authorization": "Token ' + T + '"}',
    "py_single_token": "headers = {'Authorization': 'Token " + T + "'}",
    "py_subscript_token": 'headers["Authorization"] = "Token ' + T + '"',
    "js_obj_basic": "fetch(u, { headers: { 'Authorization': 'Basic " + B + "' } })",
    "yaml_quoted_basic": 'headers:\n  Authorization: "Basic ' + B + '"',
    "go_header_set": 'req.Header.Set("Authorization", "Basic ' + B + '")',
    "proxy_authorization": "Proxy-Authorization: Basic " + B,
}


@pytest.mark.parametrize("name", sorted(AUTH_FORMS))
def test_quoted_authorization_held_and_masked(name):
    text = AUTH_FORMS[name]
    secret = B if B in text else T
    for ctx, msgs in contexts(text).items():
        assert "AUTHHEADER" in pf.private_kinds(msgs) or pf.credential_kinds(msgs), (name, ctx)
        assert _not_in_clear(msgs, secret), (name, ctx)


def test_quoted_authorization_as_object_pair():
    for scheme, cred in (("Basic", B), ("Token", T), ("Bearer", T)):
        msgs = [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                 "function": {"name": "http", "arguments": {"headers": {"Authorization": scheme + " " + cred}}}}]}]
        assert pf.private_kinds(msgs), scheme
        assert _not_in_clear(msgs, cred), scheme


def test_authorization_code_controls_pass():
    """Controls: code that BUILDS the header is not a credential."""
    for text in ("headers = {'Authorization': f'Token {token}'}",
                 "headers['Authorization'] = 'Bearer ' + token",
                 'req.Header.Set("Authorization", "Bearer "+tok)',
                 '{"Authorization": "Bearer ${TOKEN}"}',
                 '{"Authorization": "Basic <base64>"}'):
        assert pf.private_kinds([{"role": "user", "content": text}]) == [], text


# ---------------------------------------------------------------------------------------------------
# S4 / S5
# ---------------------------------------------------------------------------------------------------
def test_s4_shapes_held_and_masked():
    import base64
    aws = "wJ" + "aLrXUtnFEMIzK7MDENGbPxRfiCYzKpq9Lm2Wq4"[:38]
    # joined at run time (str.join is not constant-folded), so no key header or hook URL sits in the .pyc either
    pk = " ".join(["PRIVATE", "KEY"])
    pem = "".join(["-----BEGIN RSA ", pk, "-----\n", "MIIEpA", "x" * 50, "\n-----END RSA ", pk, "-----\n"])
    b64 = base64.b64encode(pem.encode()).decode()
    hook = "/".join(["https:", "", "hooks.slack.com", "services", "TA1B2C3D4E", "BF5G6H7J8K",
                     "".join(["Xq7", "Lm2Nv8Rt4Wz9Kp3Ys6Bd1"])])
    for text, secret in (("Access key ID: AK" + "IA" + "Q7X2LMNV4RT8WZ9K\nSecret access key: " + aws, aws),
                         ("users:\n- name: admin\n  user:\n    client-key-data: " + b64 + "\n", b64[:40]),
                         ("SLACK_URL used: " + hook, hook.rsplit("/", 1)[1])):
        assert len(aws) == 40
        for ctx, msgs in contexts(text).items():
            assert pf.private_kinds(msgs), (text[:30], ctx)
            assert _not_in_clear(msgs, secret), (text[:30], ctx)


def test_s4_controls_pass():
    import base64
    cert = base64.b64encode(("-----BEGIN CERTIFICATE-----\n" + "MIIB" + "y" * 50 + "\n").encode()).decode()
    for text in ("certificate-authority-data: " + cert,
                 "See https://api.slack.com/messaging/webhooks for webhook setup.",
                 "Secret access key: <your-secret-key>"):
        assert pf.private_kinds([{"role": "user", "content": text}]) == [], text


@pytest.mark.parametrize("text", TYPE_ANNOTATIONS)
def test_type_annotations_pass(text):
    msgs = [{"role": "user", "content": text}]
    assert pf.private_kinds(msgs) == []
    assert _gate(msgs)[0] == "sent"


def test_type_annotation_control_literal_still_holds():
    for text in ('password: "SecretStr"', "password: hunter2xyz", "apiKey: 'ApiKeyValue1'"):
        assert pf.private_kinds([{"role": "user", "content": text}]), text


# ---------------------------------------------------------------------------------------------------
# CORPORA
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,text,secret,claim", CREDS, ids=[c[0] for c in CREDS])
def test_reviewer7_credentials_four_contexts(name, text, secret, claim):
    if name in KNOWN_MISSES:
        # pinned: a documented known miss. If it starts holding, move it out of KNOWN_MISSES and the README.
        assert pf.private_kinds(contexts(text)["content"]) == [], name
        return
    for ctx, msgs in contexts(text).items():
        assert pf.private_kinds(msgs), (name, ctx)
        assert pf.credential_kinds(msgs) or not secret, (name, ctx)
        assert _not_in_clear(msgs, secret), (name, ctx)


@pytest.mark.parametrize("text", ORDINARY)
def test_reviewer7_ordinary_snippets_untouched(text):
    msgs = [{"role": "user", "content": text}]
    assert pf.private_kinds(msgs) == [], text
    _m, _map, n = egress_guard.sanitize_messages_secrets(msgs)
    assert n == 0, text
    assert _gate(msgs)[0] == "sent", text


def test_rc8_corpora_rates_report():
    fp = sum(1 for t in ORDINARY + TYPE_ANNOTATIONS if pf.private_kinds([{"role": "user", "content": t}]))
    caught = 0
    total = 0
    for name, text, secret, _c in CREDS:
        if name in KNOWN_MISSES:
            continue
        for ctx, msgs in contexts(text).items():
            total += 1
            caught += bool(pf.private_kinds(msgs)) and _not_in_clear(msgs, secret)
    print("RC8 reviewer-7 corpora: ordinary+type held %d/%d; credentials held+never-in-clear %d/%d (%d known miss)"
          % (fp, len(ORDINARY) + len(TYPE_ANNOTATIONS), caught, total, len(KNOWN_MISSES)))
    assert len(CREDS) == 40 and len(ORDINARY) == 71 and len(TYPE_ANNOTATIONS) == 15
    assert fp == 0 and caught == total


# ---------------------------------------------------------------------------------------------------
# rig for the request-path tests (B5, S1, S2) -- recording stubs, nothing leaves the process
# ---------------------------------------------------------------------------------------------------
OK = {"id": "t", "object": "chat.completion",
      "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}
PRIVATE = "Read C:\\Users\\someone\\notes.txt and summarize the design"


@pytest.fixture
def rig(monkeypatch):
    from fastapi.testclient import TestClient
    import classifier
    import strategies
    import subtask_graph as sg
    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_autopilot", "", raising=False)
    monkeypatch.setattr(main.settings, "default_strategy", RoutingStrategy.INTERACTIVE, raising=False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    st = {"cloud": [], "local": [], "search": []}

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    monkeypatch.setattr(main, "write_routing_decision_sync", lambda *a, **k: None)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _local(*a, **kw):
        st["local"].append(str(getattr(kw.get("tier"), "value", kw.get("tier"))))
        return json.loads(json.dumps(OK))

    async def _cloud(*a, **kw):
        st["cloud"].append(kw.get("provider") or "anthropic")
        return json.loads(json.dumps(OK))

    class _FakeResp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"title": "t", "url": "https://example.invalid/", "content": "c"}]}

    class _FakeClient:
        """Records a would-be SearXNG query instead of making it (the real _searxng_search runs)."""
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, **k):
            st["search"].append((params or {}).get("q"))
            return _FakeResp()

    async def _kb(*a, **k):
        return []
    for mod in (main, strategies, sg):
        for name, fn in (("anthropic_chat_completion", _cloud), ("openai_compat_chat_completion", _cloud),
                         ("ollama_chat_completion", _local)):
            monkeypatch.setattr(mod, name, fn, raising=False)
    import backends.openai_compat as oc
    monkeypatch.setattr(oc, "openai_compat_chat_completion", _cloud)
    monkeypatch.setattr(main.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(main, "_query_kb_async", _kb)
    st["client"] = TestClient(main.app, raise_server_exceptions=False)
    return st


def _post(st, content, headers=None):
    h = {"User-Agent": "python-httpx/0.27", "X-Complexity-Hint": "TRIVIAL"}
    h.update(headers or {})
    return st["client"].post("/v1/chat/completions", headers=h,
                             json={"model": "", "messages": [{"role": "user", "content": content}], "stream": False})


SEARCH_PROMPT = "Search the web for the latest news today about the acme-payroll-v2 outage"


# ---------------------------------------------------------------------------------------------------
# B5 -- offline = no outbound web request
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["WORKSHOP_OFFLINE", "JARVIS_OFFLINE", "AIRGAP"])
def test_offline_enrichment_no_outbound(rig, monkeypatch, mode):
    if mode == "AIRGAP":
        monkeypatch.setattr(main, "_AIR_GAPPED", True)
    else:
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode(mode), raising=False)
    monkeypatch.setattr(main.settings, "search_enrichment_enabled", True, raising=False)
    assert main._air_gapped()
    _post(rig, SEARCH_PROMPT, headers={"X-Web-Search": "true"})
    assert rig["search"] == [], mode


@pytest.mark.outbound_exempt("rc12: the online control resolves a reserved .invalid search host (NXDOMAIN)")
def test_online_enrichment_control_searches(rig, monkeypatch):
    """Control: online, the same request does search -- so the offline test can fail."""
    monkeypatch.setattr(main.settings, "search_enrichment_enabled", True, raising=False)
    _post(rig, SEARCH_PROMPT, headers={"X-Web-Search": "true"})
    assert rig["search"], "control: an online request with X-Web-Search: true should search"


@pytest.mark.parametrize("mode", ["WORKSHOP_OFFLINE", "AIRGAP"])
def test_offline_search_and_fetch_endpoints_no_outbound(rig, monkeypatch, mode):
    if mode == "AIRGAP":
        monkeypatch.setattr(main, "_AIR_GAPPED", True)
    else:
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode(mode), raising=False)
    r1 = rig["client"].get("/search", params={"q": "acme outage"})
    r2 = rig["client"].post("/search", json={"q": "acme outage"})
    r3 = rig["client"].post("/fetch", json={"url": "https://example.com/"})
    assert r1.status_code == 403 and r2.status_code == 403
    assert r3.status_code in (403, 501)          # 501 = trafilatura absent: refused before any request either way
    if r3.status_code == 403:
        assert r3.json()["code"] == "OFFLINE_NO_OUTBOUND"
    assert r1.json()["code"] == "OFFLINE_NO_OUTBOUND"
    assert rig["search"] == []


def test_online_search_endpoint_control(rig):
    r = rig["client"].get("/search", params={"q": "acme outage"})
    assert r.status_code != 403 and rig["search"], "control: /search online should query"


def test_offline_content_fetch_no_outbound(monkeypatch):
    import content_fetch
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP_OFFLINE, raising=False)
    calls = []

    async def _never(*a, **k):
        calls.append(a)
        raise AssertionError("content_fetch opened a page while offline")
    monkeypatch.setattr(content_fetch, "_guarded_get", _never)
    out = asyncio.run(content_fetch.fetch_top(["https://example.com/a", "https://example.com/b"]))
    assert out == [] and calls == []


@pytest.mark.parametrize("hold", [None, "directed:local"])
@pytest.mark.parametrize("offline", [True, False])
def test_tool_loop_web_search_offline(monkeypatch, hold, offline):
    import igor_tool_loop as itl
    monkeypatch.setattr(main.settings, "current_mode",
                        OperatingMode.WORKSHOP_OFFLINE if offline else OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    sent = []

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"title": "t", "url": "u", "content": "c"}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, **k):
            sent.append(params.get("q"))
            return FakeResp()
    monkeypatch.setattr(itl.httpx, "AsyncClient", FakeClient)
    calls = {"n": 0}

    async def backend(tier, messages, stream=False, temperature=0.7, max_tokens=None, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "web_search", "arguments": json.dumps({"query": "acme-payroll-v2 outage root cause"})}}]}}]}
        return {"choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "done"}}]}

    async def gw(name, args, rid):
        return {"ok": True, "result": {}}
    asyncio.run(itl.run_tool_loop(backend_dispatch_fn=backend, tier=main.Tier.T2_5,
                                  messages=[{"role": "user", "content": "why did acme-payroll-v2 fail"}],
                                  temperature=0.2, max_tokens=64, caller_thinking=False,
                                  gateway_call_fn=gw, role="igor", egress_hold=hold))
    if offline or hold:
        assert sent == [], (offline, hold)
    else:
        assert sent, "control: online and not held, the tool loop's web_search does query"


# ---------------------------------------------------------------------------------------------------
# B4 -- an operator's offline mode is sticky against the Arbiter poll
# ---------------------------------------------------------------------------------------------------
def _run_poll_once(monkeypatch, arbiter_mode):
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
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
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
def test_operator_offline_mode_survives_the_arbiter_poll(monkeypatch, offline):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "t0k-for-test")
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_mode_operator_offline", False)
    r = TestClient(main.app).post("/mode", json={"mode": offline}, headers={"X-Bifrost-Control": "t0k-for-test"})
    assert r.status_code == 200 and main._air_gapped()
    _run_poll_once(monkeypatch, "WORKSHOP")
    assert main.settings.current_mode == OperatingMode(offline), "the Arbiter poll lifted an operator offline mode"
    assert main._air_gapped()


def test_operator_online_mode_still_follows_the_arbiter(monkeypatch):
    """Control: a NON-offline mode set by POST /mode is followed again after the grace, as before rc8."""
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "t0k-for-test")
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP_OFFLINE, raising=False)
    monkeypatch.setattr(main, "_mode_operator_offline", True)
    r = TestClient(main.app).post("/mode", json={"mode": "JARVIS"}, headers={"X-Bifrost-Control": "t0k-for-test"})
    assert r.status_code == 200 and main._mode_operator_offline is False
    _run_poll_once(monkeypatch, "WORKSHOP")
    assert main.settings.current_mode == OperatingMode.WORKSHOP


def test_arbiter_may_still_move_into_and_between_offline_modes(monkeypatch):
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP_OFFLINE, raising=False)
    monkeypatch.setattr(main, "_mode_operator_offline", True)
    _run_poll_once(monkeypatch, "JARVIS_OFFLINE")
    assert main.settings.current_mode == OperatingMode.JARVIS_OFFLINE


# ---------------------------------------------------------------------------------------------------
# S1 -- /ap carries the hold; S2 -- /autopilot/submit decides on what it runs
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("headers,content,held", [
    ({"X-Bifrost-Egress": "local"}, "/ap design a cache layer", True),
    ({}, "/ap summarise " + PRIVATE, True),
    ({}, "/ap design a cache layer", False),
])
def test_slash_ap_carries_the_hold(rig, monkeypatch, headers, content, held):
    import commands
    import subtask_graph as sg
    seen = {}

    def fake_run(prompt, graph_id=None, egress_hold=None, **kw):
        seen["hold"] = egress_hold
        if egress_hold:
            sg.set_graph_hold(graph_id, egress_hold) if hasattr(sg, "set_graph_hold") else None
        return {"status": "COMPLETE", "assembled_output": "x", "completed": {"s1": 1}, "failed": {}}
    monkeypatch.setattr(commands, "run_autopilot", fake_run)
    monkeypatch.setattr(main.app.state, "http_client", object(), raising=False)
    h = {"User-Agent": "x"}
    h.update(headers)
    r = rig["client"].post("/v1/chat/completions", headers=h,
                           json={"model": "", "messages": [{"role": "user", "content": content}]})
    assert r.status_code == 200
    assert bool(seen.get("hold")) is held, (content, headers, seen)


def test_submit_hold_reads_body_prompt(rig, monkeypatch):
    seen = {}

    def fake_runner(graph_id, prompt, messages, preserve_thinking=False, leg_target=None,
                    warp_seed=None, profile=None, egress_hold=None):
        seen.update(prompt=prompt, hold=egress_hold)
    monkeypatch.setattr(main, "_autopilot_job_runner", fake_runner)
    for body, held in (({"messages": [{"role": "system", "content": "Be brief."}], "prompt": PRIVATE}, True),
                       ({"messages": [{"role": "system", "content": "Be brief."}], "prompt": "design a cache"}, False)):
        seen.clear()
        r = rig["client"].post("/autopilot/submit", json=body, headers={"User-Agent": "x"})
        assert r.status_code in (200, 202), r.text
        import time
        for _ in range(50):
            if "hold" in seen:
                break
            time.sleep(0.02)
        assert bool(seen.get("hold")) is held, (body, seen)
