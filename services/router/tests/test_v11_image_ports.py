# SPDX-License-Identifier: Apache-2.0
"""v1.1 fixes as they land in the SHIPPED router (services/router), run in the image's layout.

Every leg runs in a subprocess whose sys.path is services/router alone (the same isolation as
test_routing_cache_shipped.py), so the module under test is the one the image ships and not
its namesake under harness/router. Each behavior has a CONTROL leg that must come out the
other way, so a check that cannot fail would show up as a control failure.

  egress hold      private material / X-Bifrost-Egress: local never reach a cloud tier;
                   nothing local left is a 503; TWO_PASS does not review a held request in
                   the cloud. Control: the same request without private material does.
  think control    think_for_tier's table, BIFROST_THINK_OMIT_MODELS, and the value reaching
                   the ollama backend. Control: an undeclared tier omits think (v1 behavior).
  native path      think != None goes to /api/chat; an all-reasoning reply is promoted to
                   content on BOTH the streaming and non-streaming paths, never when cut off
                   ("length"). Control: think None stays on the /v1 passthrough.
  finish_reason    TWO_PASS forwards the backend's finish_reason. Control: "stop" stays "stop".
  metrics guard    a metrics failure after a tier answered does not escalate.
  /v1/models       descriptions name the model the tier is configured with.
No network: every backend is a recorder or an httpx MockTransport.
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
SHIPPED = ROOT / "services" / "router"
NETGUARD = ROOT / "shared" / "netguard.py"

PRELUDE = r'''
import sys, json, asyncio, os
_ng = {}; exec(compile(open(%r, encoding="utf-8").read(), "netguard", "exec"), _ng); _ng["install"]()
sys.path.insert(0, %r)
for _v in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
           "BIFROST_THINK_OMIT_MODELS", "BIFROST_ROUTING_CACHE_SERVE", "BIFROST_EGRESS_LEAK_ENFORCE"):
    os.environ.pop(_v, None)
PRIVATE = "Read C:/Users/someone/notes.txt and summarize the design"  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
CLEAN = "Explain what a binary search does"
''' % (str(NETGUARD), str(SHIPPED))

RIG = r'''
import main
from config import OperatingMode, RoutingStrategy, Tier
from fastapi.testclient import TestClient
main.app.state.routing_cache = None
main.app.state.http_client = None
OK = {"id": "t", "object": "chat.completion",
      "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
st = {"dispatched": [], "fail": set(), "kw": []}
async def _dispatch(**kw):
    st["dispatched"].append(kw["tier"].value)
    st["kw"].append({k: v for k, v in kw.items() if k == "caller_thinking"})
    if kw["tier"].value in st["fail"]:
        raise RuntimeError("backend down (test double)")
    return json.loads(json.dumps(OK))
main.dispatch_to_tier = _dispatch
client = TestClient(main.app)
def post(content, band, mode="WORKSHOP", headers=None, body=None):
    main.settings.current_mode = OperatingMode(mode)
    st["dispatched"].clear()
    h = {"X-Complexity-Hint": band}
    h.update(headers or {})
    b = {"messages": [{"role": "user", "content": content}], "stream": False}
    b.update(body or {})
    r = client.post("/v1/chat/completions", headers=h, json=b)
    return r.status_code, list(st["dispatched"]), r.json()
'''


def _run(snippet, env_extra=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    proc = subprocess.run([sys.executable, "-I", "-B", "-c", PRELUDE + snippet],
                          capture_output=True, text=True, env=env, timeout=180)
    assert proc.returncode == 0, "STDOUT:\n%s\nSTDERR:\n%s" % (proc.stdout, proc.stderr[-3000:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---- privacy filter in the image (no egress_guard module there) ---------------------------------
def test_image_filter_uses_its_builtin_patterns_and_detects():
    out = _run(r'''
import privacy_filter as pf
try:
    import egress_guard; eg = True
except Exception:
    eg = False
print(json.dumps({"egress_guard_importable": eg,
                  "private": pf.private_kinds([{"content": PRIVATE}]),
                  "lan": pf.private_kinds([{"content": "the box at " + "192.168" + ".1.20 is down"}]),
                  "clean": pf.private_kinds([{"content": CLEAN}]),
                  "sha": pf.private_kinds([{"content": "commit " + "a" * 40}])}))
''')
    assert out["egress_guard_importable"] is False
    assert "WINPATH" in out["private"] and out["lan"] == ["PRIVIP"]
    assert out["clean"] == [] and out["sha"] == []          # false-positive controls


# ---- egress hold, end to end through the shipped chat_completions ------------------------------
def test_egress_hold_end_to_end():
    out = _run(RIG + r'''
res = {}
# CLOUD_ONLY: every tier is cloud. Private -> 503 and nothing dispatched; clean -> a cloud tier.
res["cloud_only_private"] = post(PRIVATE, "MODERATE", "CLOUD_ONLY")
res["cloud_only_clean"] = post(CLEAN, "MODERATE", "CLOUD_ONLY")
# WORKSHOP MODERATE ends in a cloud tier. All local tiers failing: private must stop locally,
# clean (the control) falls through to the cloud tier as v1 always did.
st["fail"] = {"1a-hearth", "1a-coder", "1b"}
res["moderate_private_locals_down"] = post(PRIVATE, "MODERATE")
res["moderate_clean_locals_down"] = post(CLEAN, "MODERATE")
st["fail"] = set()
# The caller's directive holds even clean text.
res["directive"] = post(CLEAN, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Egress": "local"})
# Exempt source: only when configured.
os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "my-bot"
res["exempt"] = post(PRIVATE, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "my-bot"})
os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
# Kill switch.
os.environ["BIFROST_PRIVACY_FILTER"] = "off"
res["off"] = post(PRIVATE, "MODERATE", "CLOUD_ONLY")
os.environ.pop("BIFROST_PRIVACY_FILTER")
print(json.dumps({k: [v[0], v[1], (v[2].get("error") or {}).get("code")] for k, v in res.items()}))
''')
    assert out["cloud_only_private"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER"]
    assert out["cloud_only_clean"][0] == 200 and out["cloud_only_clean"][1] == ["3-fast"]
    s, seq, _ = out["moderate_private_locals_down"]
    assert s == 502 and seq == ["1a-hearth", "1a-coder", "1b"], (s, seq)
    s, seq, _ = out["moderate_clean_locals_down"]
    assert s == 200 and seq == ["1a-hearth", "1a-coder", "1b", "3-fast"], (s, seq)
    assert out["directive"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER"]
    assert out["exempt"][0] == 200 and out["exempt"][1] == ["3-fast"]
    assert out["off"][0] == 200 and out["off"][1] == ["3-fast"]


TWO_PASS_STUBS = r'''
# TWO_PASS's draft calls the ollama helper DIRECTLY (not dispatch_to_tier), so stubbing the
# dispatcher alone let the control leg load a real model on any machine running ollama. Every
# ollama tier points at an unresolvable host and every backend helper strategies.py imports is a
# recorder; netguard (PRELUDE) turns any call that still escapes into an error.
import strategies
from config import TIER_BACKENDS
for _b in TIER_BACKENDS.values():
    if isinstance(_b, dict) and _b.get("type") == "ollama":
        _b["base_url"] = "http://ollama.invalid:11434"
main.settings.ollama_base_url = "http://ollama.invalid:11434"
st["backend"] = []
async def _draft(**kw):
    st["backend"].append(("ollama", kw["tier"].value))
    async def _gen():
        yield 'data: {"choices": [{"delta": {"content": "ok"}, "index": 0}]}\n\n'
        yield 'data: {"choices": [{"delta": {}, "index": 0, "finish_reason": "stop"}]}\n\n'
    return _gen()
async def _cloud(*a, **kw):
    st["backend"].append(("cloud", None))
    raise RuntimeError("no cloud in tests (recorder)")
strategies.ollama_chat_completion = _draft
strategies.openai_compat_chat_completion = _cloud
strategies.anthropic_chat_completion = _cloud
'''


def test_two_pass_does_not_review_a_held_request_in_the_cloud():
    out = _run(RIG + TWO_PASS_STUBS + r'''
main.settings.default_strategy = RoutingStrategy.TWO_PASS
main.settings.two_pass_min_band = "MODERATE"
s1, seq1, _ = post(PRIVATE, "MODERATE")
held_backend = list(st["backend"])
r = client.post("/v1/chat/completions", headers={"X-Complexity-Hint": "MODERATE"},
                json={"messages": [{"role": "user", "content": CLEAN}], "stream": False})
print(json.dumps({"held": [s1, seq1], "held_backend": held_backend,
                  "control_strategy": r.headers.get("X-Bifrost-Strategy"),
                  "control_backend": st["backend"][len(held_backend):]}))
''')
    assert out["held"] == [200, ["1a-hearth"]]                 # INTERACTIVE, first local tier
    assert out["held_backend"] == []                           # no TWO_PASS draft or review for a held request
    assert out["control_strategy"] == "TWO_PASS"               # the same request, clean, does go TWO_PASS
    assert out["control_backend"] and out["control_backend"][0][0] == "ollama"   # ...through the STUB


def test_netguard_refuses_a_local_ollama_connection():
    # CONTROL for the guard itself: the same kind of unstubbed call the TWO_PASS test used to make
    # must now ERROR rather than reach whatever listens on the developer's machine.
    out = _run(r'''
import socket, httpx
res = {}
for name, fn in {
    "socket": lambda: socket.create_connection(("127.0.0.1", 11434), timeout=1),
    "httpx_localhost": lambda: httpx.get("http://localhost:11434/api/tags", timeout=1),
    "httpx_async_ip": lambda: asyncio.run(httpx.AsyncClient(timeout=1).get("http://127.0.0.1:11438/api/version")),
}.items():
    try:
        fn()
        res[name] = "CONNECTED"
    except Exception as e:
        chain, x = [], e
        while x is not None and len(chain) < 10:
            chain.append(x)
            x = x.__cause__ or x.__context__
        res[name] = "netguard" if any("netguard" in repr(c) for c in chain) else type(e).__name__
def probe(host, port):
    try:
        socket.getaddrinfo(host, port)
        return "allowed"
    except Exception as e:
        return "netguard" if "netguard" in repr(e) else type(e).__name__
# v1.1-rc3 (review 2, SF7): every local service a config names, the v4-mapped loopback form, this
# machine's own name, and LAN / CGNAT / unique-local addresses on any port are refused ...
refused = {
    "llama_server_8003": probe("127.0.0.1", 8003),
    "n8n_5678": probe("localhost", 5678),
    "kb_8091": probe("127.0.0.1", 8091),
    "mapped_v4": probe("::ffff:127.0.0.1", 8091),
    "own_hostname": probe(socket.gethostname(), 80),
    "lan_rfc1918": probe("192.168.7.20", 80),   # rameau-scan: allow -- test fixture: the guard must refuse this shape
    "lan_cgnat": probe("100.101.2.3", 443),     # rameau-scan: allow -- test fixture: the guard must refuse this shape
    "lan_ula": probe("fd12::1", 80),
    # v1.1.0 (rc5): a high loopback port another process runs is refused too
    "high_port_other_process": probe("127.0.0.1", 50123),
}
# ... while a high port THIS process listens on (asyncio's self-pipe, a test server on port 0) and
# names that are not local stay untouched -- `.invalid` fails in the resolver, not in the guard.
_srv = socket.socket(); _srv.bind(("127.0.0.1", 0)); _srv.listen(1)
allowed = {
    "own_listener": probe("127.0.0.1", _srv.getsockname()[1]),
    "invalid_name": probe("ollama.invalid", 11434),
}
_srv.close()
print(json.dumps({"res": res, "refused": refused, "allowed": allowed}))
''')
    assert out["res"] == {"socket": "netguard", "httpx_localhost": "netguard", "httpx_async_ip": "netguard"}, out
    assert set(out["refused"].values()) == {"netguard"}, out["refused"]
    assert out["allowed"]["own_listener"] == "allowed", out
    assert out["allowed"]["invalid_name"] not in ("netguard", "allowed"), out   # resolver error, not the guard


# ---- think control --------------------------------------------------------------------------------
def test_think_for_tier_table():
    out = _run(r'''
import main
from config import Tier, TIER_BACKENDS
t = Tier.T1A_CODER
def think(model, declared, caller, omit=None):
    TIER_BACKENDS[t] = {"type": "ollama", "model": model, "base_url": "http://x:1"}
    if declared is not None:
        TIER_BACKENDS[t]["thinking"] = declared
    if omit is None:
        os.environ.pop("BIFROST_THINK_OMIT_MODELS", None)
    else:
        os.environ["BIFROST_THINK_OMIT_MODELS"] = omit
    return main.think_for_tier(t, caller)
rows = {
  "undeclared_default": think("m-a", None, None),
  "undeclared_caller_true": think("m-a", None, True),
  "undeclared_caller_false": think("m-a", None, False),
  "capable_default": think("m-a", True, None),
  "capable_caller_true": think("m-a", True, True),
  "off_default": think("m-a", False, None),
  "off_caller_true": think("m-a", False, True),
  "listed_default": think("Example-Mellum-x", True, None, omit=" other , mellum "),
  "listed_caller_false": think("Example-Mellum-x", True, False, omit="mellum"),
  "listed_control_unset": think("Example-Mellum-x", True, None),
  "gptoss_default": think("gpt-oss:20b", False, None),
  "gptoss_caller_false": think("gpt-oss:20b", True, False),
  "gptoss_capable_caller_true": think("gpt-oss:20b", True, True),
}
print(json.dumps(rows))
''')
    assert out == {
        "undeclared_default": None, "undeclared_caller_true": None, "undeclared_caller_false": False,
        "capable_default": False, "capable_caller_true": True,
        "off_default": False, "off_caller_true": False,
        "listed_default": None, "listed_caller_false": False, "listed_control_unset": False,
        "gptoss_default": None, "gptoss_caller_false": None, "gptoss_capable_caller_true": True,
    }


def test_thinking_field_reaches_dispatch_only_as_a_json_boolean():
    out = _run(RIG + r'''
seen = {}
for name, extra in {"false": {"thinking": False}, "true": {"thinking": True}, "absent": {},
                    "zero": {"thinking": 0}, "null": {"thinking": None}, "empty": {"thinking": ""}}.items():
    st["kw"].clear()
    post(CLEAN, "TRIVIAL", body=extra)
    seen[name] = st["kw"][-1].get("caller_thinking", "MISSING")
print(json.dumps(seen))
''')
    assert out == {"false": False, "true": True, "absent": None, "zero": None, "null": None, "empty": None}


def test_dispatch_sends_think_to_the_ollama_backend():
    out = _run(r'''
import main
from config import Tier, TIER_BACKENDS
calls = []
async def _rec(**kw):
    calls.append(kw.get("think", "MISSING"))
    return {}
main.ollama_chat_completion = _rec
t = Tier.T1A_CODER
def go(declared, caller):
    TIER_BACKENDS[t] = {"type": "ollama", "model": "m-a", "base_url": "http://x:1"}
    if declared is not None:
        TIER_BACKENDS[t]["thinking"] = declared
    asyncio.run(main.dispatch_to_tier(tier=t, messages=[{"role": "user", "content": "q"}], stream=False,
                                      temperature=0, max_tokens=8, caller_thinking=caller))
    return calls[-1]
print(json.dumps({"declared_off": go(False, None), "undeclared": go(None, None), "caller_on": go(True, True)}))
''')
    assert out == {"declared_off": False, "undeclared": None, "caller_on": True}


# ---- native /api/chat translation and reasoning promotion ----------------------------------------
BACKEND_RIG = r'''
import httpx
import backends.ollama as bo
from config import Tier, TIER_BACKENDS
TIER_BACKENDS[Tier.T1A_CODER] = {"type": "ollama", "model": "m-a", "base_url": "http://ollama.invalid:11434"}
seen = []
REPLY = {}
def handler(request):
    body = json.loads(request.content)
    seen.append({"path": request.url.path, "think": body.get("think", "ABSENT")})
    if request.url.path == "/api/chat" and body.get("stream"):
        lines = [json.dumps({"message": {"role": "assistant", "content": "", "thinking": p}, "done": False})
                 for p in REPLY["thinking_parts"]]
        lines += [json.dumps({"message": {"role": "assistant", "content": c}, "done": False})
                  for c in REPLY["content_parts"]]
        lines.append(json.dumps({"message": {"role": "assistant", "content": ""}, "done": True,
                                 "done_reason": REPLY["done_reason"], "prompt_eval_count": 3, "eval_count": 5}))
        return httpx.Response(200, text="\n".join(lines))
    if request.url.path == "/api/chat":
        return httpx.Response(200, json={"message": {"role": "assistant",
                                                     "content": "".join(REPLY["content_parts"]),
                                                     "thinking": "".join(REPLY["thinking_parts"])},
                                         "done": True, "done_reason": REPLY["done_reason"],
                                         "prompt_eval_count": 3, "eval_count": 5})
    return httpx.Response(200, json={"id": "v1", "object": "chat.completion",
                                     "choices": [{"index": 0, "message": {"role": "assistant", "content": "v1"},
                                                  "finish_reason": "stop"}]})
_Real = httpx.AsyncClient
bo.httpx.AsyncClient = lambda *a, **k: _Real(transport=httpx.MockTransport(handler))
def call(stream, think, thinking_parts=(), content_parts=(), done_reason="stop"):
    REPLY.update(thinking_parts=list(thinking_parts), content_parts=list(content_parts), done_reason=done_reason)
    async def go():
        r = await bo.ollama_chat_completion(messages=[{"role": "user", "content": "q"}], tier=Tier.T1A_CODER,
                                            stream=stream, temperature=0, max_tokens=16, think=think)
        if not stream:
            return r
        content, promoted, finish = "", False, None
        async for line in r:
            if not line.startswith("data: ") or "[DONE]" in line:
                continue
            obj = json.loads(line[6:])
            ch = obj["choices"][0]
            content += ch["delta"].get("content", "")
            promoted = promoted or bool(obj.get("_bifrost_reasoning_promoted"))
            finish = ch.get("finish_reason") or finish
        return {"content": content, "promoted": promoted, "finish": finish}
    return asyncio.run(go())
'''


def test_native_path_promotion_on_both_paths():
    out = _run(BACKEND_RIG + r'''
res = {}
r = call(False, False, thinking_parts=["The answer ", "is 4."])
res["nonstream_promoted"] = [r["choices"][0]["message"]["content"], bool(r.get("_bifrost_reasoning_promoted")),
                             r["choices"][0]["finish_reason"]]
r = call(False, False, thinking_parts=["half a tho"], done_reason="length")
res["nonstream_length"] = [r["choices"][0]["message"]["content"], bool(r.get("_bifrost_reasoning_promoted")),
                           r["choices"][0]["finish_reason"]]
r = call(False, False, thinking_parts=["mull"], content_parts=["4"])
res["nonstream_has_content"] = [r["choices"][0]["message"]["content"], bool(r.get("_bifrost_reasoning_promoted"))]
res["stream_promoted"] = call(True, False, thinking_parts=["The answer ", "is 4."])
res["stream_length"] = call(True, False, thinking_parts=["half"], done_reason="length")
res["stream_has_content"] = call(True, False, thinking_parts=["mull"], content_parts=["4"])
res["paths"] = [s["path"] for s in seen]
res["thinks"] = sorted({str(s["think"]) for s in seen})
seen.clear()
r = call(False, None)
res["control_v1"] = [seen[-1]["path"], seen[-1]["think"], r["choices"][0]["message"]["content"]]
print(json.dumps(res))
''')
    assert out["nonstream_promoted"] == ["The answer is 4.", True, "stop"]
    assert out["nonstream_length"] == ["", False, "length"]
    assert out["nonstream_has_content"] == ["4", False]
    assert out["stream_promoted"] == {"content": "The answer is 4.", "promoted": True, "finish": "stop"}
    assert out["stream_length"] == {"content": "", "promoted": False, "finish": "length"}
    assert out["stream_has_content"] == {"content": "4", "promoted": False, "finish": "stop"}
    assert set(out["paths"]) == {"/api/chat"} and out["thinks"] == ["False"]
    assert out["control_v1"] == ["/v1/chat/completions", "ABSENT", "v1"]


# ---- TWO_PASS forwards finish_reason ------------------------------------------------------------
def test_two_pass_forwards_the_draft_finish_reason():
    out = _run(r'''
import strategies
from config import ComplexityBand, Tier
def mk(fr):
    async def _draft(**kw):
        async def gen():
            yield 'data: ' + json.dumps({"choices": [{"index": 0, "delta": {"content": "draft text"}, "finish_reason": None}]}) + "\n\n"
            yield 'data: ' + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": fr}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        return gen()
    return _draft
strategies.confidence_gate = lambda draft, prompt, band: (False, "test")
def last_finish(fr):
    strategies.ollama_chat_completion = mk(fr)
    async def go():
        out = None
        async for line in strategies.two_pass_stream(messages=[{"role": "user", "content": "q"}],
                                                     band=ComplexityBand.COMPLEX, local_tier=Tier.T1A_CODER,
                                                     temperature=0, max_tokens=8):
            f = strategies.sse_finish_reason(line)
            out = f or out
        return out
    return asyncio.run(go())
print(json.dumps({"length": last_finish("length"), "stop": last_finish("stop"),
                  "parse": [strategies.sse_finish_reason("data: [DONE]"), strategies.sse_finish_reason("junk"),
                            strategies.sse_finish_reason('data: {"choices": []}')]}))
''')
    assert out == {"length": "length", "stop": "stop", "parse": [None, None, None]}


# ---- a metrics failure after an answer does not escalate ----------------------------------------
def test_metrics_failure_does_not_escalate():
    out = _run(RIG + r'''
calls = {"n": 0}
_real = main.metrics.record
def boom(ev):
    calls["n"] += 1
    if ev.success:
        raise TypeError("metrics double")
    return _real(ev)
main.metrics.record = boom
s, seq, body = post(CLEAN, "MODERATE")
print(json.dumps({"status": s, "seq": seq, "content": body["choices"][0]["message"]["content"]}))
''')
    assert out == {"status": 200, "seq": ["1a-hearth"], "content": "ok"}


# ---- /v1/models names the configured model ------------------------------------------------------
def test_v1_models_names_the_configured_models():
    out = _run(RIG + r'''
from config import TIER_BACKENDS
a = {m["id"]: m["description"] for m in client.get("/v1/models").json()["data"]}
TIER_BACKENDS[Tier.T1A_CODER] = dict(TIER_BACKENDS[Tier.T1A_CODER], model="example-coder:1b")
b = {m["id"]: m["description"] for m in client.get("/v1/models").json()["data"]}
print(json.dumps({"coder": a["bifrost-coder"], "cloud": a["bifrost-cloud"], "coder_after": b["bifrost-coder"],
                  "coder_model": "qwen2.5-coder:7b", "claude_model": main.TIER_BACKENDS[Tier.T3_CLAUDE]["model"]}))
''')
    assert out["coder_model"] in out["coder"]
    assert out["claude_model"] in out["cloud"]
    assert "example-coder:1b" in out["coder_after"]


# ---- version: one constant, everywhere (review SF6) ------------------------------------------------
def test_metrics_root_and_openapi_report_the_same_version():
    out = _run(r'''
import main
from fastapi.testclient import TestClient
main.settings.ollama_base_url = "http://ollama.invalid:11434"   # lifespan's /api/tags probe goes nowhere
with TestClient(main.app) as c:
    m = c.get("/metrics").text
    root = c.get("/").json()["version"]
line = [l for l in m.splitlines() if l.startswith("bifrost_router_info{")]
print(json.dumps({"const": main.ROUTER_VERSION, "app": main.app.version, "root": root, "info": line}))
''')
    v = out["const"]
    assert v == "1.1.0" and out["app"] == v and out["root"] == v
    assert len(out["info"]) == 1 and ('version="%s"' % v) in out["info"][0], out["info"]


def test_two_pass_review_failure_keeps_the_draft_finish_reason():
    # review NIT: the gate escalates, the cloud review raises, the caller is left with the draft --
    # which ended at "length". Control: a review that succeeds reports its own finish_reason.
    out = _run(r'''
import strategies
from config import ComplexityBand, Tier
async def _draft(**kw):
    async def gen():
        yield 'data: ' + json.dumps({"choices": [{"index": 0, "delta": {"content": "draft text"}, "finish_reason": None}]}) + "\n\n"
        yield 'data: ' + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}) + "\n\n"
    return gen()
async def _review_fails(**kw):
    raise RuntimeError("review down (test double)")
async def _review_ok(**kw):
    async def gen():
        yield 'data: ' + json.dumps({"choices": [{"index": 0, "delta": {"content": "reviewed"}, "finish_reason": "stop"}]}) + "\n\n"
    return gen()
strategies.ollama_chat_completion = _draft
strategies.confidence_gate = lambda draft, prompt, band: (True, "test")
def last_finish(review):
    strategies.anthropic_chat_completion = review
    strategies.openai_compat_chat_completion = review
    async def go():
        out = None
        async for line in strategies.two_pass_stream(messages=[{"role": "user", "content": "q"}],
                                                     band=ComplexityBand.COMPLEX, local_tier=Tier.T1A_CODER,
                                                     temperature=0, max_tokens=8):
            out = strategies.sse_finish_reason(line) or out
        return out
    return asyncio.run(go())
print(json.dumps({"failed": last_finish(_review_fails), "ok": last_finish(_review_ok)}))
''')
    assert out == {"failed": "length", "ok": "stop"}
