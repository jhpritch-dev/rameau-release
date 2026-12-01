# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc5): the fourth review's findings, one test (or table) per finding, each able to fail.

B1  KEYVALUE missed camelCase, glued and short credential assignments  -> HOLDS / PASSES tables, the rig cells
S1  the mask covered fewer fields than the hold                         -> test_mask_covers_every_field_*
    + the leak check, ON by default                                     -> test_leak_*
S2  a repeated X-Bifrost-Egress header was read as its first field      -> test_header_fields_*
S3  PRIVIP missed addresses after <, > and _                            -> HOLDS / PASSES
S4  INTERNALHOST excused real hosts with a code-like first label        -> HOLDS / PASSES
S5  the tool loop's web_search ran for a held request                   -> test_tool_loop_web_search_*
S6  known misses / false positives incomplete                           -> test_rc5_known_misses, the tables
NIT one version constant, the held no-tool-tier response, the shared-modules pin

Every secret-shaped value is ASSEMBLED at runtime: no key-shaped literal sits in this file.
"""
import asyncio
import json

import pytest

import egress_guard
import main
import privacy_filter as pf
from config import Tier
from test_c169_egress_hold import CLEAN, OK_BODY, PRIVATE, _env  # noqa: F401  (fixture)
from test_rc3_egress_matrix import _is_cloud, matrix_rig  # noqa: F401  (fixture)
from test_rc4_review3_fixes import _fake

PW = "Zq8" + _fake(6, "pw5")          # a literal password, assembled
SK = "sk-" + "proj-" + _fake(40, "sk5")


def _kinds(text):
    return pf.private_kinds([{"role": "user", "content": text}])


# ---------------------------------------------------------------------------------------------------
# B1, S3, S4, S6 -- the filter table, both directions
# ---------------------------------------------------------------------------------------------------
HOLDS = [
    # B1: camelCase / PascalCase keys
    ('clientSecret: "' + PW + '"', "KEYVALUE"),
    ('{"accessToken": "' + PW + '"}', "KEYVALUE"),
    ('dbPassword = "' + PW + '"', "KEYVALUE"),
    ("apiToken: '" + PW + "'", "KEYVALUE"),
    ("openaiApiKey=" + PW, "KEYVALUE"),
    ("HTTPToken=" + PW, "KEYVALUE"),
    # B1: glued prefixes and short names
    ("PGPASSWORD=" + PW + " psql -h db -U app", "KEYVALUE"),
    ("MYSQL_PWD=" + PW, "KEYVALUE"),
    ("DB_PASS=" + PW, "KEYVALUE"),
    # B1: PHP / Ruby hashes and long command-line flags
    ("'password' => '" + PW + "'", "KEYVALUE"),
    (":password => \"" + PW + "\"", "KEYVALUE"),
    ("mysql -u root --password " + PW, "KEYVALUE"),
    ("curl --token=" + PW + " https://api.example.com", "KEYVALUE"),
    ('tool --api-key "' + PW + '"', "KEYVALUE"),
    # B1: short literals
    ("password=admin", "KEYVALUE"),
    ("DB_PASSWORD=root1", "KEYVALUE"),
    ("MYSQL_ROOT_PASSWORD=pw", "KEYVALUE"),
    ("DB_PASSWORD=admin please review my compose file", "KEYVALUE"),
    ("password: hunter2", "KEYVALUE"),
    ("password=1234", "KEYVALUE"),
    ("token=123456", "KEYVALUE"),
    ("passphrase: correct horse battery " + _fake(4, "pp5"), "KEYVALUE"),
    # S6: a no-project OpenAI key
    ("key " + "sk-" + "None-" + _fake(32, "sn5"), "SECRET"),
    # S3: private addresses next to < > _
    ("<host>10.0.0.5</host>", "PRIVIP"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("connect to <10.1.2.3>", "PRIVIP"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("ping >10.1.2.3", "PRIVIP"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("host_10.1.2.3 is the db", "PRIVIP"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    # S4: internal hosts whose first label looks like code
    ("curl http://app.internal:8080/", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("ssh config.lan", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("deploy to app.internal today", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    ("http://ctx.local/x", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    # S6: doubled backslashes, as pasted from JSON or a Python string
    ("C:\\\\Users\\\\jdoe\\\\notes.txt", "WINPATH"),  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
    ("open \\\\\\\\fileserver\\\\finance\\\\q3.xlsx", "UNCPATH"),
]

PASSES = [
    "password: my dog",                       # prose: the value is not the whole line
    "the password is required",
    "Password: required",                     # a form / schema word
    "secrets: inherit",
    "max_token=4096",                         # a counter
    "token=42",                               # a short number for a non-password word
    "bypass=1",                               # ends in `pass`, glued lowercase: not a credential key
    "if password == 'abc':",                  # a comparison
    "isSecret: true",
    "password=your_password_here",            # a placeholder
    "--password-file /etc/app/pw",            # a flag naming a FILE
    "--no-password --verbose",
    'schema = {"password":{"type":"string"}}',  # a schema object, not a value
    "pip install numpy==10.1.2.3",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "requires pkg<10.1.2.3",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "numpy>10.1.2.3",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "released as v10.1.2.3 today",
    "local = threading.local()",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "x = app.internal",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "foo(config.local)",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "ls /home/runner/work",  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
    "cd /home/ubuntu",  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
    "git clone ssh://git@github.com/org/repo.git",
]


@pytest.mark.parametrize("text,kind", HOLDS, ids=[f"{i}-{k}" for i, (_, k) in enumerate(HOLDS)])
def test_rc5_rows_hold(text, kind):
    assert kind in _kinds(text), (text[:50], _kinds(text))


@pytest.mark.parametrize("text", PASSES, ids=[str(i) for i in range(len(PASSES))])
def test_rc5_ordinary_text_passes(text):
    assert _kinds(text) == [], (text, _kinds(text))


def test_rc5_rows_fail_on_the_rc4_filter_control():
    """CONTROL: the rc4 key pattern (the one this release replaced) misses the B1 rows, so the table can
    fail. Compiled here from rc4's definition, unchanged."""
    import re
    rc4 = re.compile(
        r"(?i)(?<![A-Za-z0-9_.\-])(?P<key>(?:[A-Za-z0-9]+[_.\-])*(?:password|passwd|passphrase|pwd|secret|token"
        r"|credentials?|api[_\-]?key|apikey|(?:access|secret|private|signing|encryption|master|client|account"
        r"|service)[_\-]?key|auth[_\-]?token))[\"']?\s*[:=]\s*(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s\"',;)\]}]+)")
    b1 = [t for t, k in HOLDS[:22]]
    missed = [t for t in b1 if not any(len(m.group("val").strip("\"'")) >= 6 for m in rc4.finditer(t))]
    assert len(missed) >= 12, len(missed)


KNOWN_MISSES_RC5 = [
    "build " + _fake(32, "hx5", "0123456789abcdef"),        # a 32-hex value with no credential word before it
    "mysql -p" + PW,                                       # a short flag
    "the password is " + PW,                               # a sentence, no assignment
]


def test_rc5_known_misses():
    assert [_kinds(t) for t in KNOWN_MISSES_RC5] == [[], [], []]
    # labelled, the same 32-hex value holds -- by assignment, and (rc6) after a credential word
    assert "HEXSECRET" in _kinds("api key " + _fake(32, "hx5", "0123456789abcdef"))
    assert "KEYVALUE" in _kinds("api_key=" + _fake(32, "hx5", "0123456789abcdef"))


# ---------------------------------------------------------------------------------------------------
# B1 end to end: the reviewer's cells -- on the rig every local tier FAILS, so a miss reaches cloud
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    'my config: {"clientSecret": "' + PW + '"} -- why does login fail?',
    "PGPASSWORD=" + PW + " psql -h db -U app",
    "DB_PASSWORD=admin please review my compose file",
])
def test_rc5_credential_prompts_never_reach_cloud(matrix_rig, text):
    matrix_rig["post"]("INTERACTIVE", "cascade", False, text, None)
    assert [c for c in matrix_rig["called"] if _is_cloud(c)] == [], matrix_rig["called"]


def test_rc5_rig_control_clean_prompt_reaches_cloud(matrix_rig):
    matrix_rig["post"]("INTERACTIVE", "cascade", False, CLEAN, None)
    assert [c for c in matrix_rig["called"] if _is_cloud(c)], matrix_rig["called"]


# ---------------------------------------------------------------------------------------------------
# S2 -- every X-Bifrost-Egress field is read
# ---------------------------------------------------------------------------------------------------
def _headers(*vals):
    from starlette.datastructures import Headers
    return Headers(raw=[(b"x-bifrost-egress", v.encode()) for v in vals])


@pytest.mark.parametrize("vals,expect", [
    (("cloud", "local"), "local"), (("local", "cloud"), "local"), (("cloud", "cloud"), "cloud"),
    (("cloud",), "cloud"), (("cloud, local",), "local"), (("CLOUD", " cloud "), "cloud"), ((), None),
])
def test_header_fields_are_all_read(vals, expect):
    assert pf.directive(pf.egress_header(_headers(*vals))) == expect


def test_header_fields_first_field_only_was_the_bug():
    """CONTROL: reading only the first field (what rc4 did) gets ('cloud', 'local') wrong."""
    h = _headers("cloud", "local")
    assert pf.directive(h.get("X-Bifrost-Egress")) == "cloud"          # the old reading
    assert pf.directive(pf.egress_header(h)) == "local"                # the fix


@pytest.mark.parametrize("order", [("cloud", "local"), ("local", "cloud")])
def test_header_fields_on_the_cascade(matrix_rig, order):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    hdrs = [("X-Bifrost-Egress", order[0]), ("X-Bifrost-Egress", order[1]),
            ("X-Bifrost-Enrichment", "off"), ("X-Complexity-Hint", "COMPLEX")]
    c.post("/v1/chat/completions", headers=hdrs, json={"model": "", "messages": [{"role": "user", "content": CLEAN}]})
    assert [t for t in matrix_rig["called"] if _is_cloud(t)] == [], (order, matrix_rig["called"])


def test_forward_headers_carry_every_field():
    out = pf.forward_headers(_headers("cloud", "local"))
    assert pf.directive(out["X-Bifrost-Egress"]) == "local"


# ---------------------------------------------------------------------------------------------------
# S1 -- the mask covers every field the hold reads (REAL dispatch_to_tier, recorder cloud backend)
# ---------------------------------------------------------------------------------------------------
_MASK_CASES = {
    "content str": ([{"role": "user", "content": "k " + SK}], None),
    "content text part": ([{"role": "user", "content": [{"type": "text", "text": "k " + SK}]}], None),
    "tool_call args str": ([{"role": "user", "content": "hi"},
                            {"role": "assistant", "content": None, "tool_calls": [
                                {"id": "1", "type": "function", "function": {"name": "f", "arguments": json.dumps({"k": SK})}}]},
                            {"role": "tool", "tool_call_id": "1", "content": "done"}], None),
    "tool_call args OBJECT": ([{"role": "user", "content": "hi"},
                               {"role": "assistant", "content": None, "tool_calls": [
                                   {"id": "1", "type": "function", "function": {"name": "f", "arguments": {"k": SK}}}]},
                               {"role": "tool", "tool_call_id": "1", "content": "done"}], None),
    "nested tool_result block": ([{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1",
                                                                "content": [{"type": "text", "text": SK}]}]}], None),
    "message name": ([{"role": "user", "name": SK, "content": "hi"}], None),
    "tools definition": ([{"role": "user", "content": "hi"}],
                         [{"type": "function", "function": {"name": "f", "description": "use key " + SK,
                                                            "parameters": {"type": "object", "properties": {}}}}]),
}


@pytest.fixture
def cloud_recorder(monkeypatch):
    got = {}

    async def _anthropic(messages, **kw):
        got["messages"], got["kw"] = messages, kw
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(main, "anthropic_chat_completion", _anthropic)
    return got


@pytest.mark.parametrize("label", list(_MASK_CASES))
def test_mask_covers_every_field_the_hold_reads(cloud_recorder, label):
    msgs, tools = _MASK_CASES[label]
    assert pf.private_kinds(msgs, tools), label            # the hold reads it ...
    asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, msgs, stream=False, temperature=0.0, max_tokens=16,
                                      tools=tools))
    sent = json.dumps({"m": cloud_recorder.get("messages"), "kw": cloud_recorder.get("kw")}, default=str)
    assert SK not in sent, label                           # ... and the mask removes it


def test_mask_control_rc4_walk_misses_the_object_arguments():
    """CONTROL: rc4's walk (content, block text, STRING arguments) leaves object arguments untouched."""
    msgs, _ = _MASK_CASES["tool_call args OBJECT"]
    old = []
    for m in msgs:
        old.append(json.dumps(m.get("content")))
        for c in m.get("tool_calls") or []:
            a = c["function"]["arguments"]
            if isinstance(a, str):
                old.append(a)
    assert SK not in "".join(old) and SK in json.dumps(msgs)


# ---------------------------------------------------------------------------------------------------
# the leak check: on by default, refuses what the mask cannot remove; =0 logs only
# ---------------------------------------------------------------------------------------------------
def _key_as_json_key():
    # a credential used as a JSON KEY: the mask leaves keys alone, the leak check reads them
    return [{"role": "user", "content": "hi"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "f", "arguments": {SK: "x"}}}]},
            {"role": "tool", "tool_call_id": "1", "content": "done"}]


def test_leak_check_refuses_by_default(cloud_recorder, monkeypatch):
    monkeypatch.delenv("BIFROST_EGRESS_LEAK_ENFORCE", raising=False)
    with pytest.raises(egress_guard.EgressLeakRefused) as e:
        asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, _key_as_json_key(), stream=False,
                                          temperature=0.0, max_tokens=16))
    assert "SECRET" in e.value.kinds
    assert "messages" not in cloud_recorder                # nothing was sent


def test_leak_check_off_logs_and_sends_control(cloud_recorder, monkeypatch):
    monkeypatch.setenv("BIFROST_EGRESS_LEAK_ENFORCE", "0")
    asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, _key_as_json_key(), stream=False,
                                      temperature=0.0, max_tokens=16))
    assert "messages" in cloud_recorder


def test_leak_check_never_fires_on_a_clean_masked_payload(cloud_recorder, monkeypatch):
    monkeypatch.delenv("BIFROST_EGRESS_LEAK_ENFORCE", raising=False)
    asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, [{"role": "user", "content": "key " + SK}], stream=False,
                                      temperature=0.0, max_tokens=16))
    assert "messages" in cloud_recorder and SK not in json.dumps(cloud_recorder["messages"])


def test_leak_hold_is_decided_before_routing(matrix_rig, monkeypatch):
    """An EXEMPT source skips the filter -- not the leak check: a credential the mask cannot remove holds."""
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "trusted")
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    msgs = _key_as_json_key()
    msgs[0]["content"] = CLEAN
    c.post("/v1/chat/completions", headers={"X-Bifrost-Source": "trusted", "X-Bifrost-Enrichment": "off",
                                            "X-Complexity-Hint": "COMPLEX"},
           json={"model": "", "messages": msgs})
    assert [t for t in matrix_rig["called"] if _is_cloud(t)] == [], matrix_rig["called"]


def test_leak_hold_exempt_source_control_context_still_goes_out(matrix_rig, monkeypatch):
    """CONTROL: the exemption still lets private CONTEXT (a user path) out -- the leak check is about keys."""
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "trusted")
    matrix_rig["post"]("INTERACTIVE", "cascade", False, PRIVATE, {"X-Bifrost-Source": "trusted"})
    assert [t for t in matrix_rig["called"] if _is_cloud(t)], matrix_rig["called"]


def test_leak_refusal_in_the_cascade_is_the_hold_503(monkeypatch):
    """A refusal at the dispatch point (nothing local answered) is answered with the hold's 503, not a
    502 outage: built from the response helper the cascade uses."""
    r = main._egress_hold_503(main.ComplexityBand.COMPLEX, "leak:SECRET")
    body = json.loads(r.body)
    assert r.status_code == 503 and body["error"]["code"] == "EGRESS_HOLD_NO_LOCAL_TIER"
    assert body["error"]["hold"] == "leak"


# ---------------------------------------------------------------------------------------------------
# S5 -- the tool loop never runs web_search for a held request
# ---------------------------------------------------------------------------------------------------
def _tool_loop_run(monkeypatch, egress_hold):
    import igor_tool_loop as tl
    searched = []

    class _NoClient:
        def __init__(self, *a, **k):
            searched.append("client")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            searched.append("get")
            raise RuntimeError("no network in tests")
    monkeypatch.setattr(tl.httpx, "AsyncClient", _NoClient)
    seen = []

    async def backend(tier, messages, **kw):
        seen.append([dict(m) for m in messages])
        if len(seen) == 1:
            return {"choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None, "tool_calls": [{
                    "id": "c1", "type": "function",
                    "function": {"name": "web_search", "arguments": json.dumps({"query": "x"})}}]}}]}
        return json.loads(json.dumps(OK_BODY))

    async def gw(*a, **k):
        return {"ok": True, "result": {}}
    asyncio.run(tl.run_tool_loop(backend_dispatch_fn=backend, tier=Tier.T2_5, messages=[
        {"role": "user", "content": "look this up"}], temperature=0.0, max_tokens=64, caller_thinking=False,
        gateway_call_fn=gw, egress_hold=egress_hold))
    tool_msgs = [m for m in (seen[-1] if seen else []) if m.get("role") == "tool"]
    return searched, tool_msgs


def test_tool_loop_web_search_refused_for_a_held_request(monkeypatch):
    searched, tool_msgs = _tool_loop_run(monkeypatch, "privacy:WINPATH")
    assert searched == [], searched
    assert tool_msgs and "egress_hold" in tool_msgs[0]["content"]


def test_tool_loop_web_search_runs_when_not_held_control(monkeypatch):
    searched, _ = _tool_loop_run(monkeypatch, None)
    assert "get" in searched, searched


def test_main_passes_the_hold_into_the_tool_loop():
    import ast
    import inspect
    src = inspect.getsource(main)
    tree = ast.parse(src)
    kws = [k.arg for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "run_tool_loop"
           for k in n.keywords]
    assert "egress_hold" in kws


# ---------------------------------------------------------------------------------------------------
# NITs
# ---------------------------------------------------------------------------------------------------
def test_one_version_constant():
    import version
    assert main.app.version == version.ROUTER_VERSION == "1.1.0"
    assert main.BIFROST_AGENT_CARD["version"] == version.ROUTER_VERSION
    import anthropic_adapter
    assert anthropic_adapter.app.version == version.ROUTER_VERSION
