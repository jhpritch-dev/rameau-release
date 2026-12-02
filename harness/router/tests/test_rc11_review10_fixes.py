# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc11): the tenth review's findings for the PUBLISHED SOURCE (and the shared shapes), each with a test
that can fail. The image's side is in services/router/tests/test_rc11_image_fixes.py.

rc11 does not add one pattern per finding. It changes the approach:

FAIL CLOSED  a credential value that is quoted, escaped, prefixed, unterminated, or found only through an unescaped
             view of the text is masked to the END OF ITS LOGICAL LINE; value text left glued to a placeholder is a
             leak the check refuses                                   -> test_failclosed_*
B1  a quoted value containing an escaped quote (`"Zq\\"Lk8..."`) was masked only up to the `\\"`; 12 of 15 characters
    went to the cloud under every override                            -> test_b1_*
B2  a prefixed literal inside JSON-escaped text (`@\\"...\\"`, `r\\"...\\"` in a JSONL or log line) was neither held
    nor masked, on the default path                                   -> test_b2_*
B3  a truncated file whose last quoted value has no closing quote (`SECRET_KEY = 'Qyk4...`) was neither held nor
    masked, on the default path; also SQL, PHP define and XML         -> test_b3_*
B4  JSON encoded twice (a JSON string literal holding JSON text) was not held -> test_b4_*
B5  LangSmith / LangChain tracing (langsmith, pulled in by langgraph) uploaded graph state, prompts included, in an
    offline mode or under the air gap when the environment turned tracing on -> test_b5_*
S   false positives: `token=None`, `ssh git@host`, `{'password': pw}`, `writable<string | null>(null)`; the EXAMPLE
    exclusion documented for KEYVALUE; the reviewer's unclaimed formats pinned as known misses -> test_should_fix_*
CORPORA the reviewer's 82 leaks x 13 contexts and 82 ordinary snippets x 2 contexts -> rc11_corpora.py

Every secret-shaped value is ASSEMBLED at runtime.
"""
import json
import os
import subprocess
import sys

import pytest

import egress_guard
import egress_shapes
import offline_guard
import privacy_filter as pf
from rc11_corpora import CRED, FP, TRUNC_CTXS, TRUNCATED_KNOWN_MISS, UNCLAIMED, contexts, leaked
from test_rc3_egress_matrix import matrix_rig  # noqa: F401  (fixture)
from test_rc6_review5_fixes import BASE_H, OVERRIDES, depth_rig  # noqa: F401  (fixture)

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(ROUTER))
V = "Lk8" + "vRt2Wq9XaPm4"
PW = 'Zq"' + V                                       # a password containing a double quote


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


def U(text):
    return [{"role": "user", "content": text}]


def _gate(messages, enforce="1"):
    """(refused, payload) -- what a cloud tier would receive under an override, with the leak check at `enforce`."""
    os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = enforce
    try:
        out, _t, _n, _rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(messages)))
        return False, out
    except egress_guard.EgressLeakRefused:
        return True, None
    finally:
        os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)


def _mask(text):
    return egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)


def _never_clear(messages, secret):
    """Held by the filter, refused by the image's leak check, and -- under an override -- never sent in clear: with
    the leak check OFF the mask alone must remove every 10-character window; with it ON (the default) the payload is
    masked or refused."""
    assert pf.private_kinds(messages), "not held"
    assert pf.leak_refusal(messages), "image leak check passes it"
    for enforce in ("0", "1"):
        refused, out = _gate(messages, enforce)
        if not refused:
            assert leaked(out, secret) is None, (enforce, json.dumps(out)[:300])


# ---------------------------------------------------------------------------------------------------
# FAIL CLOSED -- the mask carries a quoted / escaped / truncated value to the end of its line
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line", [
    'DB_PASSWORD="Zq\\"' + V + '"',                  # escaped quote inside
    "DB_PASSWORD='Zq\\'" + V + "'",
    'password = @"Zq\\"' + V + '";',               # prefixed literal with an escaped quote inside
    "SECRET_KEY = '" + V,                             # unterminated
    'api_key: "' + V + '\'" # rotate yearly',        # a second quote character inside: not cleanly quoted
])
@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r", "\\n", "\\r\\n"])
def test_failclosed_quoted_value_masked_to_end_of_line(line, eol):
    out, mapping = _mask(line + eol + "NEXT=1")
    assert out.endswith(eol + "NEXT=1"), out             # the next line is untouched
    head = out[: -len(eol + "NEXT=1")]
    assert head.endswith("__") and "__BIFROST_KEYVALUE_" in head, out     # nothing after the placeholder
    assert V not in out and V[:8] not in out, out


@pytest.mark.parametrize("text,kept,gone", [
    # rc12: an UNQUOTED value is masked to the end of its line (rc11 kept its own extent)
    ("PORT=5432 DB_PASSWORD=Xy7Qz9" "vN2pLk # note\nNEXT=1", "PORT=5432 DB_PASSWORD=", " # note"),
    ("password=hunter2-" + V + ", user=bob\nNEXT=1", "password=", ", user=bob"),
    # rc12: a CLEANLY quoted value followed by a separator, a comment or a bracket keeps what follows
    ('api_key: "' + V + '" # rotate yearly\nNEXT=1', " # rotate yearly", None),
    ('connect(password="' + V + '", host="db")\nNEXT=1', ', host="db")', None),
    ('password = @"' + V + '";\nNEXT=1', ";", None),
])
def test_failclosed_unquoted_value_keeps_its_own_extent(text, kept, gone):
    """rc12's conservative mask: cleanly quoted -> to the closing quote; anything else -> to the end of the line."""
    for eol in ("\n", "\r\n", "\r", "\\n", "\\r\\n"):
        t = text.replace("\n", eol)
        out, _ = _mask(t)
        assert kept in out and V not in out and V[:8] not in out, (eol, out)
        assert out.endswith(eol + "NEXT=1"), (eol, out)
        if gone:
            assert gone not in out, (eol, out)


@pytest.mark.parametrize("text,kind", [
    ("x = __BIFROST_KEYVALUE_1__" + V, "KEYVALUE"),                   # glued directly
    ("x = __BIFROST_KEYVALUE_1__\\\"" + V + "\\\"", "KEYVALUE"),      # after an escaped quote
    ("x = __BIFROST_KEYVALUE_1__'" + V, "KEYVALUE"),
    ("t = __BIFROST_SECRET_2__" + V, "SECRET"),
])
def test_failclosed_remnant_glued_to_a_placeholder_is_refused(text, kind):
    rep = egress_guard.outbound_leak_report(U(text), {})
    assert rep["residual"].get(kind), (text, rep)


@pytest.mark.parametrize("text", [
    '{"password":"__BIFROST_KEYVALUE_1__","username_field":"x"}',
    "__BIFROST_KEYVALUE_1__ " + V,
    "__BIFROST_KEYVALUE_1____BIFROST_SECRET_2__",
    "a=__BIFROST_KEYVALUE_1__\nb=" + V,
    "__BIFROST_KEYVALUE_1__, " + V,
])
def test_failclosed_remnant_controls_are_clean(text):
    """A placeholder followed by structure, a space, a line break or another placeholder is NOT a remnant."""
    rep = egress_guard.outbound_leak_report(U(text), {})
    assert rep["residual"] == {}, (text, rep)


def test_failclosed_views_map_back_onto_the_original():
    """Every unescaped view, at every level, maps each of its characters back to the original text it came from."""
    inner = json.dumps({"msg": 'password = @"' + V + '";\nnext'})
    for text in (inner, json.dumps(inner), json.dumps(json.dumps(inner))):
        views = egress_shapes.unescaped_views(text)
        assert 1 <= len(views) <= egress_shapes.VIEW_DEPTH
        for vtext, starts, ends in views:
            assert len(vtext) == len(starts) == len(ends)
            assert all(0 <= a < b <= len(text) for a, b in zip(starts, ends))
            assert all(starts[i] < starts[i + 1] for i in range(len(starts) - 1))
        assert '@"' + V + '"' in views[-1][0]


# ---------------------------------------------------------------------------------------------------
# B1 -- an escaped quote inside a quoted value
# ---------------------------------------------------------------------------------------------------
ESCQ = {
    "dotenv": 'DB_PASSWORD="%s"\n' % PW.replace('"', '\\"'),
    "py": 'password = "%s"\n' % PW.replace('"', '\\"'),
    "py single": "password = '%s'\n" % PW.replace('"', "\\'"),
    "yaml": 'password: "%s"\nhost: x\n' % PW.replace('"', '\\"'),
    "json": json.dumps({"password": PW}),
    "json in prose": "my config is " + json.dumps({"password": PW}) + " and it fails",
    "jsonl": json.dumps({"password": PW}) + "\n" + json.dumps({"a": 1}),
}


@pytest.mark.parametrize("name", sorted(ESCQ))
@pytest.mark.parametrize("ctx", ["plain", "fence", "crlf", "tool_args_str", "tool_args_obj"])
def test_b1_escaped_quote_never_sent(name, ctx):
    text = ESCQ[name]
    _never_clear(contexts(text, V)[ctx], V)


@pytest.mark.parametrize("name,headers,env", OVERRIDES)
def test_b1_real_dispatch_under_each_override(depth_rig, monkeypatch, name, headers, env):
    """The reviewer's end-to-end case, through the REAL dispatch_to_tier: the request IS sent (so the test can fail)
    and carries no part of the password."""
    c, sent = depth_rig
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    body = {"model": "", "stream": False,
            "messages": [{"role": "user", "content": "Design a distributed consensus protocol\ncfg:\n" + ESCQ["dotenv"]}]}
    r = c.post("/v1/chat/completions", headers={**BASE_H, **headers}, json=body)
    assert sent and r.status_code == 200, (name, r.status_code)
    assert not [s for s in sent if V[:8] in s], (name, [s[:200] for s in sent])


# ---------------------------------------------------------------------------------------------------
# B2 -- a prefixed literal inside JSON-escaped text, on the DEFAULT path
# ---------------------------------------------------------------------------------------------------
PREFIXED = ['@"%s"', 'r"%s"', 'b"%s"', 'f"%s"', 'u"%s"', "b'%s'", '"%s".encode()']


@pytest.mark.parametrize("lit", PREFIXED)
@pytest.mark.parametrize("shape", ["log", "jsonl", "json_str", "double"])
def test_b2_prefixed_literal_in_escaped_text(lit, shape):
    code = "var connectionPassword = " + (lit % V) + ";"
    text = {"log": "DEBUG src=" + json.dumps(code) + " end",
            "jsonl": json.dumps({"a": 1}) + "\n" + json.dumps({"code": code}) + "\n" + json.dumps({"b": 2}),
            "json_str": '{"code": %s}' % json.dumps(code),
            "double": json.dumps(json.dumps({"code": code}))}[shape]
    _never_clear(U(text), V)


def test_b2_default_path_real_dispatch_sends_nothing_in_clear(depth_rig):
    c, sent = depth_rig
    for lit in PREFIXED:
        sent.clear()
        content = "DEBUG src=" + json.dumps("var connectionPassword = " + (lit % V) + ";") + " end"
        body = {"model": "", "stream": False, "messages": U(content)}
        c.post("/v1/chat/completions", headers={**BASE_H, "X-Tier-Override": "3-synthesis"}, json=body)
        assert not [s for s in sent if V[:8] in s], lit


# ---------------------------------------------------------------------------------------------------
# B3 -- a truncated file: the last quoted value has no closing quote (or tag)
# ---------------------------------------------------------------------------------------------------
TRUNC = {
    "django": "DEBUG = False\nSECRET_KEY = '" + V,
    "dq": 'api_key = "' + V,
    "go": "func main() {\n\tdbPassword := \"" + V,
    "php": "<?php\ndefine('DB_USER', 'app');\ndefine('DB_PASSWORD', '" + V,
    "sql": "CREATE USER app WITH PASSWORD '" + V,
    "sql role": "ALTER ROLE app WITH LOGIN PASSWORD '" + V,
    "mysql set": "SET PASSWORD FOR 'app'@'%' = '" + V,
    "xml": "<servers>\n  <server>\n    <password>" + V,
    "ruby": "config = { 'username' => 'svc', 'password' => '" + V,
    "toml": "[database]\npassword = \"" + V,
    "js": "const cfg = { user: 'app', password: '" + V,
    "kwargs": "conn = psycopg2.connect(host='db', user='app', password='" + V,
    "powershell": '$env:API_KEY = "' + V,
    "k8s": "kind: Secret\nstringData:\n  password: \"" + V,
    "json": '{\n  "db_host": "db",\n  "db_password": "' + V,
}


@pytest.mark.parametrize("name", sorted(TRUNC))
@pytest.mark.parametrize("tail", ["", "\n[... truncated ...]", "\r\n[... truncated ...]"])
@pytest.mark.parametrize("crlf", [False, True])
def test_b3_truncated_value_held_and_masked(name, tail, crlf):
    text = TRUNC[name] + tail
    if crlf:
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    _never_clear(U(text), V)
    _never_clear([{"role": "tool", "tool_call_id": "c1", "content": text}], V)


@pytest.mark.parametrize("text", [
    'token = "',                       # nothing after the quote
    "password = 'ab",                  # shorter than a literal needs to be
    "secret: 'cause I said so",       # an apostrophe in prose
    "<password>${DB_PASSWORD}",        # a template
    "api_key = \"YOUR_API_KEY_HERE",   # a placeholder
    "token: 'tbd",
])
def test_b3_unterminated_controls_not_held(text):
    assert pf.private_kinds(U(text)) == [], text


CUT_TOKENS = {
    "aws": "aws_access_key_id = AKIA" + "GESHBZQ",
    "stripe call": "const stripe = require('stripe')('sk_" + "live_nZpdq" + "lpMn6",
    "npmrc": "//registry.npmjs.org/:_authToken=npm_" + "Jo6nazxOPy",
    "maps url": "<script src=\"https://maps.googleapis.com/maps/api/js?key=AIza" + "JHYDkJYPS8_LYf2",
    "twilio": "TWILIO_KEY_SID=SK" + "946960f84d331f8f",
    "xml partial close": "<datasource><user>sa</user><password>" + V + "</pa",
}


@pytest.mark.parametrize("name", sorted(CUT_TOKENS))
@pytest.mark.parametrize("tail", ["", "\n[... truncated ...]", "\r\n[... truncated ...]"])
def test_b3_token_cut_off_by_a_truncation(name, tail):
    """The reviewer's truncated context cuts a file at 3/4 of its length -- often INSIDE the token. What is left is
    still most of a live credential: held, refused by the leak check, never sent in clear."""
    text = CUT_TOKENS[name] + tail
    core = text.split("[...")[0].rstrip()[-10:] if name != "xml partial close" else V
    _never_clear([{"role": "tool", "tool_call_id": "c1", "content": text}], core)


@pytest.mark.parametrize("text", [
    "then run npm_install",                 # no digit, one case: not key material
    "the prefix is sk_live_ and then the key",
    "AKIA is the AWS prefix\n[... truncated ...]",
    "use ghp_tokens here\nand more",         # not at a cut
])
def test_b3_cut_token_controls_not_held(text):
    assert pf.private_kinds(U(text)) == [], text


def test_b3_default_path_real_dispatch_sends_nothing_in_clear(depth_rig):
    c, sent = depth_rig
    body = {"model": "", "stream": False, "messages": U(TRUNC["django"])}
    c.post("/v1/chat/completions", headers={**BASE_H, "X-Tier-Override": "3-synthesis"}, json=body)
    assert not [s for s in sent if V[:8] in s], [s[:200] for s in sent]


# ---------------------------------------------------------------------------------------------------
# B4 -- JSON encoded twice
# ---------------------------------------------------------------------------------------------------
DOUBLE = {
    "k8s": "kind: Secret\nstringData:\n  password: \"" + V + "\"\n",
    "json config": '{\n  "db_host": "db",\n  "db_password": "' + V + '"\n}',
    "yaml key quoted": '"db_password": ' + V + "\n",
    "number": '{"user": "svc", "password": 84729163' + '}',
    "escaped quote": json.dumps({"password": PW}),
}


@pytest.mark.parametrize("name", sorted(DOUBLE))
@pytest.mark.parametrize("wrap", ["twice", "three times", "in a tool message"])
def test_b4_double_encoded_json_held_and_masked(name, wrap):
    text = DOUBLE[name]
    secret = "84729163" if name == "number" else V
    if wrap == "twice":
        msgs = U(json.dumps(json.dumps({"content": text})))
    elif wrap == "three times":
        msgs = U(json.dumps(json.dumps(json.dumps({"content": text}))))
    else:
        msgs = [{"role": "tool", "tool_call_id": "c1",
                 "content": json.dumps({"event": "http", "detail": json.dumps({"raw": text})})}]
    _never_clear(msgs, secret)


def test_b4_mask_keeps_the_encoding_depth():
    """A double-encoded string stays double-encoded after the mask (the cloud model sees the shape it was sent)."""
    inner = {"content": "password: \"" + V + "\"", "n": 1}
    s = json.dumps(json.dumps(inner))
    _refused, out = _gate(U(s), "0")
    masked = out[0]["content"]
    assert V not in masked
    once = json.loads(masked)
    assert isinstance(once, str) and isinstance(json.loads(once), dict), masked


# ---------------------------------------------------------------------------------------------------
# B5 -- LangSmith / LangChain tracing sends nothing offline
# ---------------------------------------------------------------------------------------------------
_LS_PROBE = r'''
import os, socket, sys, time
MODE = sys.argv[1]
os.environ["LANGSMITH_TRACING"] = "true"
os.environ["LANGCHAIN_TRACING_V2"] = "true"
os.environ["LANGSMITH_API_KEY"] = "lsv2_pt_" + "f" * 32 + "_" + "0" * 10
attempts = []
def _gai(host, *a, **k):
    attempts.append(host)
    raise OSError("blocked")
def _blocked(*a, **k):
    raise OSError("blocked")
socket.getaddrinfo = _gai
socket.socket.connect = _blocked
socket.create_connection = _blocked
sys.path.insert(0, sys.argv[2])
import offline_guard
state = {"offline": MODE in ("offline", "airgap")}
if MODE == "airgap":
    os.environ["BIFROST_AIR_GAPPED"] = "true"       # the default probe reads the environment
else:
    offline_guard.set_probe(lambda: state["offline"])
assert offline_guard.install_tracing_guard()
from typing import TypedDict
from langgraph.graph import StateGraph, END
class S(TypedDict):
    prompt: str
g = StateGraph(S)
g.add_node("n", lambda s: {"prompt": s["prompt"] + "!"})
g.set_entry_point("n")
g.add_edge("n", END)
app = g.compile()
def run():
    app.invoke({"prompt": "SECRET-PROMPT-TEXT"})
    time.sleep(1.5)
    try:
        from langsmith.run_trees import get_cached_client
        get_cached_client().flush()
    except Exception:
        pass
    time.sleep(1.5)
if MODE == "flip":                 # online first (a trace is queued and sent), then offline: nothing more leaves
    run()
    first = sorted(set(attempts))
    del attempts[:]
    state["offline"] = True
    run()
    print("FIRST", first)
else:
    run()
print("ENV", os.environ.get("LANGSMITH_TRACING"), os.environ.get("LANGCHAIN_TRACING_V2"))
print("ATTEMPTS", sorted(set(attempts)))
'''


def _ls(mode, tmp_path):
    p = tmp_path / "ls_probe.py"
    p.write_text(_LS_PROBE, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGSMITH_", "LANGCHAIN_", "BIFROST_AIR"))}
    r = subprocess.run([sys.executable, "-I", "-B", str(p), mode, ROUTER], capture_output=True, text=True, timeout=120,
                       env=env)
    lines = {ln.split(" ", 1)[0]: ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if " " in ln}
    assert "ATTEMPTS" in lines, (r.returncode, r.stdout[-500:], r.stderr[-1500:])
    return lines


@pytest.mark.parametrize("mode", ["offline", "airgap"])
def test_b5_langsmith_sends_nothing_offline(mode, tmp_path):
    lines = _ls(mode, tmp_path)
    assert lines["ATTEMPTS"] == "[]", lines
    assert lines["ENV"] == "false false", lines            # process-level: the variables read false while offline


def test_b5_langsmith_control_online_does_try_to_send(tmp_path):
    """CONTROL: the same probe online does reach for LangSmith -- so the offline test can fail."""
    lines = _ls("online", tmp_path)
    assert "api.smith.langchain.com" in lines["ATTEMPTS"], lines
    assert lines["ENV"] == "true true", lines


def test_b5_langsmith_switching_offline_stops_a_running_tracer(tmp_path):
    lines = _ls("flip", tmp_path)
    assert "api.smith.langchain.com" in lines["FIRST"], lines   # it was tracing while online
    assert lines["ATTEMPTS"] == "[]", lines                       # and sends nothing once offline


def test_b5_env_is_restored_when_back_online(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    saved = offline_guard._probe
    try:
        offline_guard.set_probe(lambda: True)
        assert offline_guard.tracing_blocked() is True
        assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"
        offline_guard.set_probe(lambda: False)
        assert offline_guard.tracing_blocked() is False
        assert os.environ["LANGSMITH_TRACING"] == "true" and "LANGCHAIN_TRACING_V2" not in os.environ
    finally:
        offline_guard.set_probe(saved)
        offline_guard.tracing_blocked()


def test_b5_guard_is_installed_by_the_router_and_the_graphs():
    import main  # noqa: F401
    import router_graph  # noqa: F401
    from langsmith import utils as lu
    assert getattr(lu.tracing_is_enabled, "__wrapped__", None) is not None
    from langsmith import client as lc
    assert getattr(lc.Client._send_multipart_req, "_bifrost_offline_guard", False)
    for name in ("router_graph.py", "subtask_graph.py", "autopilot_graph.py", "main.py"):
        with open(os.path.join(ROUTER, name), encoding="utf-8") as f:
            assert "install_tracing_guard()" in f.read(), name


def test_b5_listed_in_the_readme_outbound_table_and_security():
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    table = readme[readme.index("#### Outbound clients"):readme.index("The GitHub webhook also")]
    assert "LangSmith" in table and "install_tracing_guard" in table and "HF_HUB_OFFLINE" in table
    with open(os.path.join(REPO, "SECURITY.md"), encoding="utf-8") as f:
        assert "LangSmith" in f.read()


# ---------------------------------------------------------------------------------------------------
# S -- false positives, the EXAMPLE exclusion, known misses
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "def __init__(self, token=None):\n    self.token = token\n",
    "def f(password=null, api_key=undefined, secret=nil, token=true):\n",
    "ssh git@github.com\n",
    "ssh -T git@gitlab.com\n",
    "scp -P 2222 git@host.acme.io:repo.git .\n",
    "requests.post(url, json={'username': user, 'password': pw})\n",
    "client = Client(token=auth_token, secret=clientSecret)\n",
    "export const authToken = writable<string | null>(null);\n",
    "const tokens = new Map<string, Token>();\n",
])
def test_should_fix_false_positives_not_held_or_masked(text):
    for msgs in (U(text), [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                                                                                "function": {"name": "w", "arguments": json.dumps({"content": text})}}]}]):
        assert pf.private_kinds(msgs) == [], text
        refused, out = _gate(msgs, "1")
        assert not refused and json.dumps(out) == json.dumps(msgs), text


@pytest.mark.parametrize("text,kind", [
    ("from git@zq7-fixture-mail.net about the bug", "EMAIL"),          # a real address whose user is `git`
    ("f(password=s3cr3tPw)", "KEYVALUE"),                               # a literal with a digit stays a literal
    ("{'password': 'Hq7Lp2" "Vx9Rk4'}", "KEYVALUE"),                       # a quoted value in a dict
    ("{'password': Hq7Lp2Vx9Rk4}", "KEYVALUE"),                         # mixed case with digits: a literal
    ("token = None2x7" "Lp9Qr\n", "KEYVALUE"),
])
def test_should_fix_controls_still_held(text, kind):
    assert kind in pf.private_kinds(U(text)), text


def test_should_fix_example_exclusion_documented_for_keyvalue():
    """The code excludes values containing EXAMPLE from KEYVALUE too; the README's KEYVALUE row says so."""
    assert pf.private_kinds(U('password = "abcEXAMPLEdefgh"')) == []
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        row = next(ln for ln in f.read().split("\n| ") if ln.startswith("`KEYVALUE`"))
    assert "EXAMPLE" in row


@pytest.mark.parametrize("text", [
    'variable "db_password" {\n  default = "' + V + '"\n}\n',            # Terraform: the key is `default`
    'gh secret set API_TOKEN --body "' + V + '"\n',
    "db:\n  password: two " + V + "\n",                                  # an unquoted value with a space
])
def test_rc11_known_misses_pinned(text):
    """Documented in the README's Known misses. If one of these starts holding, update the README."""
    assert pf.private_kinds(U(text)) == [], text


def test_rc11_known_misses_listed_in_the_readme():
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    km = readme[readme.index("**Known misses**"):readme.index("**Known false positives**")]
    for needle in ("variable \"db_password\"", "gh secret set", "two words"):
        assert needle in km, needle


def test_rc11_readme_has_no_absolute_mask_claim():
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    assert "never leaves part of the value behind" not in readme
    assert "mask is never\nnarrower" not in readme and "mask is never narrower" not in readme
    with open(os.path.join(REPO, "RELEASE-NOTES-v1.1.md"), encoding="utf-8") as f:
        notes = f.read()
    assert "release candidate" not in notes and "independent reviews ran" not in notes


def test_rc11_shared_files_are_byte_identical():
    for name in ("egress_shapes.py", "privacy_filter.py"):
        with open(os.path.join(REPO, "harness", "router", name), "rb") as a, \
                open(os.path.join(REPO, "services", "router", name), "rb") as b:
            assert a.read().replace(b"\r\n", b"\n") == b.read().replace(b"\r\n", b"\n"), name


# ---------------------------------------------------------------------------------------------------
# CORPORA -- the tenth reviewer's 82 leaks x 13 contexts, 82 ordinary snippets x 2
# ---------------------------------------------------------------------------------------------------
CLAIMED = [r for r in CRED if r[0] not in UNCLAIMED]


def _cell_ok(name, cname, msgs, secret):
    held = bool(pf.private_kinds(msgs))
    img = bool(pf.leak_refusal(msgs))
    clear = None
    for enforce in ("0", "1"):
        refused, out = _gate(msgs, enforce)
        if not refused and leaked(out, secret):
            clear = enforce
    return held and img and clear is None, (held, img, clear)


@pytest.mark.parametrize("row", CLAIMED, ids=[r[0] for r in CLAIMED])
def test_rc11_claimed_leak_every_context(row):
    name, text, secret, _kind = row
    for cname, msgs in contexts(text, secret).items():
        if cname in TRUNC_CTXS and name in TRUNCATED_KNOWN_MISS:
            continue
        ok, why = _cell_ok(name, cname, msgs, secret)
        assert ok, (name, cname, why)


@pytest.mark.parametrize("name", sorted(UNCLAIMED))
def test_rc11_unclaimed_rows_pinned(name):
    """The reviewer's unclaimed / documented-exclusion rows are not held as plain text (a change shows up here)."""
    _n, text, _s, _k = next(r for r in CRED if r[0] == name)
    assert pf.private_kinds(U(text)) == [], name


@pytest.mark.parametrize("name", sorted(TRUNCATED_KNOWN_MISS))
def test_rc11_truncated_dburl_known_miss_pinned(name):
    """rc11 pinned a connection URL cut off before `@host` as a known miss. rc12 reads it: at a cut, a `user:x` whose
    "port" is not a number cannot be `host:port` (egress_shapes.DBURLCUT). Now held, and masked."""
    _n, text, secret, _k = next(r for r in CRED if r[0] == name)
    msgs = contexts(text, secret)["truncated"]
    assert pf.private_kinds(msgs) == ["DBURL"], name
    _never_clear(msgs, secret)


@pytest.mark.parametrize("text", FP)
def test_rc11_benign_snippets_pass_untouched(text):
    for msgs in (U(text), [{"role": "assistant", "content": "", "tool_calls": [{"id": "c", "type": "function",
                                                                              "function": {"name": "f", "arguments": json.dumps({"content": text})}}]}]):
        assert pf.private_kinds(msgs) == [], text[:60]
        refused, out = _gate(msgs, "1")
        assert not refused and json.dumps(out) == json.dumps(msgs), text[:60]


def test_rc11_corpora_rates_report(capsys):
    total = ok = 0
    for name, text, secret, _k in CLAIMED:
        for cname, msgs in contexts(text, secret).items():
            if cname in TRUNC_CTXS and name in TRUNCATED_KNOWN_MISS:
                continue
            total += 1
            ok += _cell_ok(name, cname, msgs, secret)[0]
    fp = sum(1 for t in FP if pf.private_kinds(U(t)))
    with capsys.disabled():
        print("\nrc11 corpora (review 10): claimed leaks held+leak-checked+never-in-clear %d/%d (%d rows); "
              "benign held %d/%d" % (ok, total, len(CLAIMED), fp, len(FP)))
    assert ok == total and fp == 0
