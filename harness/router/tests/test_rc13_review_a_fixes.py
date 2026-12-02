# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc13): review A's findings for the PUBLISHED SOURCE (and the shared modules), each with a test that can
fail. The image's side is in services/router/tests/test_rc13_image_fixes.py.

F1  a HELD graph run (X-Bifrost-Egress: local, or private material) still uploaded its state to LangSmith when the
    environment turned tracing on; only offline modes stopped it                  -> test_f1_*
D1  Dockerfile `ENV KEY value` with any line decoration (`Step 4/9 : `, BuildKit `#5 [3/6] `, a diff's `+`,
    `cat -n`, the Read tool's arrow, `> `) was not held, on the default path        -> test_d1_*
D2  a QUOTED value followed by a bracketed remark (`API_KEY="..." (expires 2027)`) was not held -> test_d2_*
D3  a PEM key with no END line whose body lines carry trailing blanks was masked only at the BEGIN line under each
    override, with the leak check on                                               -> test_d3_*
D4  HTML-escaped and percent-encoded text (non-blocking)                           -> test_d4_*
FP  four false positives (`BuildConfig.MAPS_API_KEY`, `try await`, `$_POST[...]`, an escaped `os.Getenv(...)`)
                                                                                    -> test_fp_*
KM  the reviewer's remaining unclaimed shapes, pinned as known misses              -> test_rc13_known_misses_pinned
F2  the search engine on loopback was reachable offline (the guard checked hosts, not ports) -> test_f2_*
F3  uvloop: the guard patches asyncio's loops only, and `python main.py` used uvicorn's default loop -> test_f3_*
F4  a non-ASCII X-Bifrost-Control header answered 500, not 401                    -> test_f4_*
Every secret-shaped value is ASSEMBLED at runtime.
"""
import asyncio
import html
import json
import os
import subprocess
import sys
import urllib.parse

import pytest

import egress_guard
import offline_guard
import privacy_filter as pf
import transport_guard as tg

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(ROUTER))
V = "7bE" + "havoK3nQ9vLp2Xw8RtY5mZa"
B = ["b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW",
     "QyNTUxOQAAACDq7Lm1pPb6kN2u0yX3a8hV9wQrT5cJ2nM4sZ7xY1bF6gAAAJh3mN8zd5jf"]
PEM_HEAD = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


def U(text):
    return [{"role": "user", "content": text}]


def _sent(messages, needles, enforce):
    """What a cloud tier would receive under an override, with the leak check at `enforce`: 'refused', 'masked'
    (no needle in the payload) or 'SENT'."""
    os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = enforce
    try:
        out, _t, _n, _rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(messages)))
    except egress_guard.EgressLeakRefused:
        return "refused"
    finally:
        os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)
    blob = json.dumps(out)
    return "SENT" if any(n[:12] in blob or n[-12:] in blob for n in needles) else "masked"


def _held_and_never_clear(text, needles=(V,)):
    msgs = U(text)
    assert pf.private_kinds(msgs), ("not held", text)
    assert pf.leak_refusal(msgs), ("image leak check passes it", text)
    for enforce in ("1", "0"):
        assert _sent(msgs, needles, enforce) != "SENT", (enforce, text)


# ---------------------------------------------------------------------------------------------------------------
# F1 -- a held graph run does not trace
# ---------------------------------------------------------------------------------------------------------------
def test_f1_a_held_graph_blocks_tracing_and_releasing_it_restores_the_env(monkeypatch):
    import subtask_graph
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    saved = offline_guard._probe
    offline_guard.set_probe(lambda: False)            # online
    try:
        assert offline_guard.tracing_blocked() is False          # CONTROL: online, nothing held -> traced
        assert os.environ["LANGSMITH_TRACING"] == "true"
        subtask_graph.hold_graph_local("g-rc13", "directed:local")
        assert offline_guard.tracing_blocked() is True
        assert os.environ["LANGSMITH_TRACING"] == "false"
        from langsmith import utils as lu
        offline_guard.install_tracing_guard()
        assert lu.tracing_is_enabled() is False
        subtask_graph.release_graph_hold("g-rc13")
        assert offline_guard.tracing_blocked() is False
        assert os.environ["LANGSMITH_TRACING"] == "true"
    finally:
        subtask_graph.release_graph_hold("g-rc13")
        offline_guard.set_probe(saved)
        offline_guard.tracing_blocked()


def test_f1_a_failing_hold_probe_blocks_tracing(monkeypatch):
    saved = list(offline_guard._hold_probes)

    def boom():
        raise RuntimeError("x")
    offline_guard.register_hold_probe(boom)
    try:
        assert offline_guard.held() is True                       # fail closed
    finally:
        offline_guard._hold_probes[:] = saved
        offline_guard.tracing_blocked()


_HELD_PROBE = r'''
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
offline_guard.set_probe(lambda: False)                       # ONLINE throughout
held = {"on": MODE == "held"}
offline_guard.register_hold_probe(lambda: held["on"])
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
offline_guard.tracing_blocked()
app.invoke({"prompt": "HELD-PROMPT-TEXT"})
time.sleep(1.5)
try:
    from langsmith.run_trees import get_cached_client
    get_cached_client().flush()
except Exception:
    pass
time.sleep(1.5)
print("ATTEMPTS", sorted(set(attempts)))
'''


@pytest.mark.parametrize("mode", ["held", "unheld"])
def test_f1_held_run_sends_nothing_to_langsmith_online(mode, tmp_path):
    p = tmp_path / "held_probe.py"
    p.write_text(_HELD_PROBE, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGSMITH_", "LANGCHAIN_", "BIFROST_AIR"))}
    r = subprocess.run([sys.executable, "-I", "-B", str(p), mode, ROUTER], capture_output=True, text=True,
                       timeout=120, env=env)
    lines = {ln.split(" ", 1)[0]: ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if " " in ln}
    assert "ATTEMPTS" in lines, (r.returncode, r.stdout[-500:], r.stderr[-1500:])
    if mode == "held":
        assert lines["ATTEMPTS"] == "[]", lines
    else:                                                     # CONTROL: online and unheld, it does try to send
        assert "api.smith.langchain.com" in lines["ATTEMPTS"], lines


def test_f1_the_autopilot_hold_goes_through_hold_graph_local():
    with open(os.path.join(ROUTER, "autopilot_graph.py"), encoding="utf-8") as f:
        src = f.read()
    assert "_ap_sg.hold_graph_local(graph_id, egress_hold)" in src and "_ap_sg.release_graph_hold(graph_id)" in src
    with open(os.path.join(ROUTER, "subtask_graph.py"), encoding="utf-8") as f:
        assert "_offline_guard.register_hold_probe(_any_graph_held)" in f.read()


# ---------------------------------------------------------------------------------------------------------------
# D1 -- line decorations
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Step 4/9 : ENV API_TOKEN %s",
    "#5 [3/6] ENV API_TOKEN %s",
    "+ENV API_TOKEN %s",
    "     2\tENV API_TOKEN %s",
    "     2→ENV API_TOKEN %s",
    "> ENV API_TOKEN %s",
    "     2\tDB_PASSWORD=%s",
    "+DB_PASSWORD=%s   ",
])
def test_d1_decorated_lines_held_and_never_clear(text):
    _held_and_never_clear(text % V)


def test_d1_a_docker_build_log_end_to_end_shape():
    log = "\n".join(["Step 3/9 : WORKDIR /app", " ---> Running in 1a2b3c", "Step 4/9 : ENV API_TOKEN " + V,
                     " ---> 9f8e7d"])
    _held_and_never_clear(log)


def test_d1_decoration_controls_are_not_held():
    for t in ["Step 4/9 : ENV PATH /usr/local/bin", "+ENV NODE_ENV production", "     2\tENV LANG C.UTF-8",
              "> the password field is required", "#5 [3/6] RUN pip install -r requirements.txt"]:
        assert pf.private_kinds(U(t)) == [], t


# ---------------------------------------------------------------------------------------------------------------
# D2 -- a quoted value with a remark
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    'API_KEY="%s" (expires 2027)', '"api_key": "%s" (from the dashboard)', 'token = "%s" [prod]',
    'api_key = "%s" (end)', 'raw: apiKey := \\"%s\\" (end)',
])
def test_d2_quoted_value_with_a_remark_held(text):
    _held_and_never_clear(text % V)


def test_d2_expressions_after_a_quoted_value_still_read_as_code():
    for t in ['token = "abc"(x)', 'key = "a"[0]']:
        assert pf.private_kinds(U(t)) == [], t


# ---------------------------------------------------------------------------------------------------------------
# D3 -- PEM without an END line, trailing blanks
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sep,trail", [("\n", " "), ("\n", "\t"), ("\r\n", " "), ("\n", "   ")])
def test_d3_pem_body_with_trailing_blanks_never_sent(sep, trail):
    text = sep.join(ln + trail for ln in [PEM_HEAD] + B)
    _held_and_never_clear(text, needles=B)


@pytest.mark.parametrize("deco", ["%6d\t", "> "])
def test_d3_decorated_pem_body_never_sent(deco):
    lines = [PEM_HEAD] + B
    text = "\n".join(((deco % (i + 1)) if "%" in deco else deco) + ln for i, ln in enumerate(lines))
    _held_and_never_clear(text, needles=B)


def test_d3_residue_rule_reads_blanks_after_a_pem_placeholder():
    import egress_shapes as es
    assert es.MASK_REMNANT.search("__BIFROST_PEM_1__   \n" + B[0])
    assert es.MASK_REMNANT.search("__BIFROST_PEM_1__\t\r\n" + B[0])
    assert not es.MASK_REMNANT.search("__BIFROST_PEM_1__   \nthe rest of the message")   # CONTROL


# ---------------------------------------------------------------------------------------------------------------
# D4 -- HTML entities and percent-encoding
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "<?php define('DB_PASSWORD', '%s'); ?>", '{"password": "%s"}', "DB_PASSWORD=%s", "api_key: \"%s\"",
])
def test_d4_html_escaped_and_percent_encoded_held(text):
    t = text % V
    _held_and_never_clear("<pre>" + html.escape(t) + "</pre>")
    _held_and_never_clear("POST /save body=cfg%3D" + urllib.parse.quote(t, safe=""))


def test_d4_controls_not_held():
    for t in ["<p>Tom &amp; Jerry &quot;quoted&quot;</p>", "GET /search?q=hello%20world%21&page=2",
              "progress 50% then 75%"]:
        assert pf.private_kinds(U(t)) == [], t


# ---------------------------------------------------------------------------------------------------------------
# FP -- the reviewer's false positives
# ---------------------------------------------------------------------------------------------------------------
FPS = ["val apiKey = BuildConfig.MAPS_API_KEY", "apiKey = Constants.API_KEY",
       "let token = try await auth.fetchToken()", "$password = $_POST['password'];", "$token = $_GET['token'];",
       'password := os.Getenv("DB_PASSWORD")']


@pytest.mark.parametrize("text", FPS)
def test_fp_not_held_as_content_or_tool_arguments(text):
    args = json.dumps({"path": "config/.env", "content": text})
    for msgs in (U(text), [{"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "write_file", "arguments": args}}]}]):
        assert pf.private_kinds(msgs) == [], (text, msgs)


def test_fp_controls_with_a_literal_still_hold():
    for t in ['val apiKey = "%s"' % V, "$password = '%s';" % V, 'let token = "%s"' % V]:
        assert pf.private_kinds(U(t)) == ["KEYVALUE"], t


# ---------------------------------------------------------------------------------------------------------------
# KM -- pinned known misses (README "Known misses")
# ---------------------------------------------------------------------------------------------------------------
def test_rc13_known_misses_pinned():
    for t in ['const apiKey = process.env.API_KEY || "%s";' % V, 'let token = cfg.token ?? "%s";' % V,
              "password = %s (old)" % V, "12: ENV API_TOKEN %s" % V]:
        assert pf.private_kinds(U(t)) == [], t


# ---------------------------------------------------------------------------------------------------------------
# F2 -- the search engine is refused offline by host and port, also on loopback
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def guard_state():
    saved = (tg._active_probe, tg._allow_provider, tg._deny_provider)
    yield
    tg._active_probe, tg._allow_provider, tg._deny_provider = saved


def _refused(host, port):
    try:
        tg.check(host, port, "test")
        return False
    except tg.OfflineNoOutbound:
        return True


@pytest.mark.outbound_exempt("rc13: asks the guard to judge planted loopback endpoints (no connection is made); "
                             "its online control cannot pass with offline FORCED")
def test_f2_search_endpoint_refused_on_loopback_offline(guard_state):
    tg.set_allow_provider(lambda: ["http://127.0.0.1:11434"])
    tg.set_deny_provider(lambda: ["http://127.0.0.1:8888"])
    tg.set_active_probe(lambda: True)
    assert _refused("127.0.0.1", 8888) and _refused("localhost", 8888) and _refused("::1", 8888)
    assert not _refused("127.0.0.1", 11434) and not _refused("127.0.0.1", 8080)     # other loopback ports
    tg.set_active_probe(lambda: False)
    assert not _refused("127.0.0.1", 8888)                                          # CONTROL: online


def test_f2_endpoint_parsing():
    assert tg._endpoint_of("http://127.0.0.1:8888") == ("127.0.0.1", 8888)
    assert tg._endpoint_of("https://search.example") == ("search.example", 443)
    assert tg._endpoint_of("[::1]:8888") == ("::1", 8888)
    assert tg._endpoint_of("") is None


def test_f2_the_router_denies_its_configured_search_url():
    import main
    assert "http://127.0.0.1:8888" in main._offline_denied_endpoints() or main.settings.searxng_url in \
        main._offline_denied_endpoints()
    assert tg._deny_provider is main._offline_denied_endpoints


# ---------------------------------------------------------------------------------------------------------------
# F3 -- uvloop
# ---------------------------------------------------------------------------------------------------------------
def test_f3_asyncio_loop_is_guarded_and_a_foreign_loop_is_refused():
    import main  # noqa: F401  (installs the guard)
    assert tg.installed()
    loop = asyncio.new_event_loop()
    try:
        assert tg.loop_is_guarded(loop)
    finally:
        loop.close()

    class FakeUvloop:                                   # not an asyncio.BaseEventLoop, like uvloop.Loop
        pass
    assert not tg.loop_is_guarded(FakeUvloop())
    with pytest.raises(RuntimeError, match=tg.REASON):
        tg.assert_loop_guarded(FakeUvloop())


def test_f3_entry_points_pin_the_asyncio_loop_and_lifespan_checks_it():
    for rel in ("harness/router/main.py", "services/router/main.py"):
        with open(os.path.join(REPO, rel), encoding="utf-8") as f:
            src = f.read()
        tail = src[src.rindex('if __name__ == "__main__":'):]
        assert 'loop="asyncio"' in tail, rel
        assert "transport_guard.assert_loop_guarded()" in src, rel


# ---------------------------------------------------------------------------------------------------------------
# F4 -- a non-ASCII control header is a 401
# ---------------------------------------------------------------------------------------------------------------
class _Req:
    def __init__(self, value):
        self.headers = {"X-Bifrost-Control": value}


def test_f4_non_ascii_control_header_is_401(monkeypatch):
    import main
    monkeypatch.setattr(main, "_CONTROL_TOKEN", "t0ken-" + "x" * 20)
    r = main._require_control(_Req("café-ü"))
    assert r is not None and r.status_code == 401
    assert main._control_ok({"X-Bifrost-Control": "é"}) is False
    assert main._require_control(_Req("t0ken-" + "x" * 20)) is None                # CONTROL: right token


def test_f4_arbiter_non_ascii_control_header_is_401(monkeypatch):
    import arbiter
    from fastapi import HTTPException
    monkeypatch.setenv("BIFROST_CONTROL_TOKEN", "t0ken-" + "x" * 20)
    with pytest.raises(HTTPException) as e:
        arbiter._require_control_dep(_Req("éé"))
    assert e.value.status_code == 401


# ---------------------------------------------------------------------------------------------------------------
# DOCS -- the README's operability claims match the code
# ---------------------------------------------------------------------------------------------------------------
def test_docs_the_image_reads_none_of_the_four_runtime_json_files():
    img = os.path.join(REPO, "services", "router")
    names = ("fleet_config.json", "capability_registry.json", "capability_profiles.json", "bifrost_shell_policy.json")
    for fn in os.listdir(img):
        if fn.endswith(".py"):
            with open(os.path.join(img, fn), encoding="utf-8") as f:
                code = "\n".join(ln for ln in f.read().splitlines() if not ln.lstrip().startswith("#"))
            for n in names:
                assert n not in code, (fn, n)
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    assert "cannot do is start without the four runtime JSON files" not in readme
    assert "**No dependency manifest.**" not in readme
    assert os.path.isfile(os.path.join(img, "requirements.txt"))


def test_docs_example_env_files_name_the_control_token_and_the_offline_allow_list():
    for rel in (".env.example", os.path.join("deploy", "profiles", "compose.env.example")):
        with open(os.path.join(REPO, rel), encoding="utf-8") as f:
            body = f.read()
        assert "#BIFROST_CONTROL_TOKEN=" in body and "#BIFROST_OFFLINE_ALLOW_HOSTS=" in body, rel
