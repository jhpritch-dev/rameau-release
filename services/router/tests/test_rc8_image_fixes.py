# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc8, review 7) in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  TWO_PASS in the offline mode reached a cloud reviewer (strategies.two_pass_stream calls the cloud backends
    directly, not through dispatch_to_tier). Now: never in an offline mode, re-checked at review time, and the
    review answers the same leak check as dispatch_to_tier (S6)       -> test_offline_two_pass_*, test_review_*
S3  POST /mode, POST /strategy and `/review on|off` changed routing for everyone with no credential; they now
    need X-Bifrost-Control (503 when no token is configured, 401 when it is wrong) -> test_control_*
B2  a credential behind an escaped `\\n` in tool-call arguments (a JSON string) holds and, under the overrides,
    the leak check refuses it                                          -> test_escaped_args_*
B3  `"Authorization": "Basic ..."` holds                               -> test_quoted_authorization_*
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_TWO_PASS = r'''
import main, strategies
from config import OperatingMode, RoutingStrategy
from fastapi.testclient import TestClient
main.app.state.routing_cache = None
main.app.state.http_client = None
calls = []
mode_state = {"draft_fails": False, "flip_to": None}

async def fake_ollama(**kw):
    calls.append("local:" + (kw.get("tier").value if kw.get("tier") else "?"))
    if mode_state["flip_to"]:
        main.settings.current_mode = OperatingMode(mode_state["flip_to"])   # the mode changes mid-stream
    if mode_state["draft_fails"]:
        raise RuntimeError("local down (test double)")
    async def gen():
        yield 'data: {"choices":[{"delta":{"content":"a short draft"}}]}\n\n'
    return gen()

async def fake_cloud(**kw):
    calls.append("CLOUD")
    async def gen():
        yield 'data: {"choices":[{"delta":{"content":"cloud review"}}]}\n\n'
    return gen()

async def fake_dispatch(**kw):
    calls.append("dispatch:" + kw["tier"].value)
    if not kw["tier"].value.startswith(("1", "2")):
        calls.append("CLOUD")
    if kw.get("stream"):
        async def gen():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            yield "data: [DONE]\n\n"
        return gen()
    return {"id": "t", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant",
            "content": "ok"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1,
            "total_tokens": 2}}

for mod in (strategies, main):
    mod.ollama_chat_completion = fake_ollama
    mod.anthropic_chat_completion = fake_cloud
    mod.openai_compat_chat_completion = fake_cloud
main.dispatch_to_tier = fake_dispatch
# force the confidence gate to FAIL (escalate) so the review path is exercised
strategies.confidence_gate = lambda draft, prompt, band: (True, "test_forced_escalation")
client = TestClient(main.app)

def run(mode, band, draft_fails=False, flip_to=None, content="Explain binary search", strategy="TWO_PASS",
        headers=None):
    main.settings.current_mode = OperatingMode(mode)
    main.settings.default_strategy = RoutingStrategy(strategy)
    mode_state["draft_fails"] = draft_fails
    mode_state["flip_to"] = flip_to
    calls.clear()
    h = {"X-Complexity-Hint": band}
    h.update(headers or {})
    r = client.post("/v1/chat/completions", headers=h,
                    json={"messages": [{"role": "user", "content": content}], "stream": True})
    return [r.status_code, "CLOUD" in calls, list(calls), r.text[-300:]]
'''


def test_offline_two_pass_never_reaches_a_cloud_reviewer():
    out = _run(_TWO_PASS + r'''
res = {}
offline = [m.value for m in OperatingMode if m.value.endswith("_OFFLINE")]
for mode in offline:
    for band in ("TRIVIAL", "MODERATE", "COMPLEX", "FRONTIER"):
        for fails in (False, True):
            res["%s/%s/%s" % (mode, band, "draftfail" if fails else "gatefail")] = run(mode, band, fails)
print(json.dumps({"offline": offline, "res": res}))
''')
    assert out["offline"] == ["WORKSHOP_OFFLINE"]
    assert len(out["res"]) == 8
    for k, v in out["res"].items():
        assert v[1] is False, (k, v)


def test_two_pass_online_control_reaches_the_reviewer():
    """Control: the same rig in WORKSHOP does reach the (fake) cloud reviewer -- so the offline test can fail."""
    out = _run(_TWO_PASS + r'''
print(json.dumps({"gatefail": run("WORKSHOP", "COMPLEX"), "draftfail": run("WORKSHOP", "COMPLEX", True)}))
''')
    assert out["gatefail"][1] is True and out["draftfail"][1] is True, out


def test_review_rechecks_the_mode_when_it_changes_mid_stream():
    """The mode flips to WORKSHOP_OFFLINE while the draft streams: the review is refused at review time."""
    out = _run(_TWO_PASS + r'''
print(json.dumps(run("WORKSHOP", "COMPLEX", flip_to="WORKSHOP_OFFLINE")))
''')
    assert out[1] is False and "Cloud review not used (offline mode)" in out[3], out


def test_review_answers_the_leak_check():
    """S6: the review itself answers the leak check dispatch_to_tier applies. The request-level hold already
    stops a credential before TWO_PASS is chosen (asserted too), so the review-time check is driven directly:
    two_pass_stream with a credential in the prompt or the draft, filter off."""
    out = _run(_TWO_PASS + r"""
PW = "Kx9" + "mQ2vLp7Wd"
text = "Why does this fail?\nDB_PASSWORD=" + PW + "\n"
os.environ["BIFROST_PRIVACY_FILTER"] = "off"          # the hold is off: only the leak check stands
res = {"request": run("WORKSHOP", "COMPLEX", content=text)}
from config import ComplexityBand, Tier
main.settings.current_mode = OperatingMode.WORKSHOP
async def drive(content, draft):
    calls.clear()
    async def fake_draft(**kw):
        calls.append("local")
        async def gen():
            yield 'data: {"choices":[{"delta":{"content":' + json.dumps(draft) + '}}]}\n\n'
        return gen()
    strategies.ollama_chat_completion = fake_draft
    out = []
    async for ch in strategies.two_pass_stream(messages=[{"role": "user", "content": content}],
                                               band=ComplexityBand.COMPLEX, local_tier=Tier.T1B,
                                               temperature=0.2, max_tokens=64):
        out.append(ch)
    return ["CLOUD" in calls, "".join(out)[-400:]]
res["prompt_leak"] = asyncio.run(drive(text, "a draft"))
res["draft_leak"] = asyncio.run(drive("Why does my config fail?", "Set DB_PASSWORD=" + PW + " in .env"))
res["control_clean"] = asyncio.run(drive("Why does my config fail?", "Set LOG_LEVEL=debug in .env"))
print(json.dumps(res))
""")
    assert out["request"][1] is False, out
    assert out["prompt_leak"][0] is False and "leak check" in out["prompt_leak"][1], out
    assert out["draft_leak"][0] is False and "leak check" in out["draft_leak"][1], out
    assert out["control_clean"][0] is True, out


_CTRL = r'''
import main
from fastapi.testclient import TestClient
main.app.state.routing_cache = None
main.app.state.http_client = None
c = TestClient(main.app)
def calls():
    r = {}
    r["mode_none"] = c.post("/mode", json={"mode": "WORKSHOP"}).status_code
    r["strategy_none"] = c.post("/strategy", json={"strategy": "TWO_PASS"}).status_code
    r["mode_wrong"] = c.post("/mode", json={"mode": "WORKSHOP"}, headers={"X-Bifrost-Control": "nope"}).status_code
    r["strategy_wrong"] = c.post("/strategy", json={"strategy": "TWO_PASS"},
                                 headers={"X-Bifrost-Control": "nope"}).status_code
    r["mode_ok"] = c.post("/mode", json={"mode": "WORKSHOP"}, headers={"X-Bifrost-Control": "t0k-test"}).status_code
    r["strategy_ok"] = c.post("/strategy", json={"strategy": "INTERACTIVE"},
                              headers={"X-Bifrost-Control": "t0k-test"}).status_code
    import commands
    before = main.settings.default_strategy
    r["review_on_no_token"] = asyncio.run(commands.handle_command("/review on", main.settings, main.metrics, None))
    r["strategy_after_review_no_token"] = main.settings.default_strategy.value
    r["strategy_before"] = before.value
    r["review_on_token"] = asyncio.run(commands.handle_command("/review on", main.settings, main.metrics, None,
                                                               control_ok=True))
    r["strategy_after_review_token"] = main.settings.default_strategy.value
    return r
'''


def test_control_endpoints_need_the_token():
    unset = _run(_CTRL + r'''
os.environ.pop("BIFROST_CONTROL_TOKEN", None)
print(json.dumps(calls()))
''')
    assert unset["mode_none"] == 503 and unset["strategy_none"] == 503, unset
    assert unset["mode_ok"] == 503 and unset["strategy_ok"] == 503, unset          # no token configured: closed
    assert unset["strategy_after_review_no_token"] == unset["strategy_before"], unset
    assert "unchanged" in unset["review_on_no_token"], unset
    setv = _run(_CTRL + r'''
os.environ["BIFROST_CONTROL_TOKEN"] = "t0k-test"
print(json.dumps(calls()))
''')
    assert setv["mode_none"] == 401 and setv["strategy_none"] == 401, setv
    assert setv["mode_wrong"] == 401 and setv["strategy_wrong"] == 401, setv
    assert setv["mode_ok"] == 200 and setv["strategy_ok"] == 200, setv               # CONTROL: the token works
    assert setv["strategy_after_review_token"] == "TWO_PASS", setv


def test_control_chat_review_carries_no_token_from_a_header():
    """`/review on` arriving over chat with the right header is allowed; without it, it is not."""
    out = _run(RIG + r'''
os.environ["BIFROST_CONTROL_TOKEN"] = "t0k-test"
main.settings.default_strategy = RoutingStrategy.INTERACTIVE
r1 = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "/review on"}]})
s1 = main.settings.default_strategy.value
r2 = client.post("/v1/chat/completions", headers={"X-Bifrost-Control": "t0k-test"},
                 json={"messages": [{"role": "user", "content": "/review on"}]})
s2 = main.settings.default_strategy.value
print(json.dumps({"s1": s1, "s2": s2, "c1": r1.status_code, "c2": r2.status_code}))
''')
    assert out["s1"] == "INTERACTIVE" and out["s2"] == "TWO_PASS", out


_LEAK = RIG + r'''
V = "Zq8" + "Lm4Rt7Vw2Kp9"
B = "YWRtaW46aHVu" + "dGVyMjJ4eQ=="
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
def tool_msgs(text):
    return [{"role": "user", "content": "save it"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
             "function": {"name": "write_file", "arguments": json.dumps({"path": "settings.py", "content": text})}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"}]
def under_overrides(body):
    out = {"default": code(post(None, "MODERATE", "CLOUD_ONLY", body=body))}
    os.environ["BIFROST_PRIVACY_FILTER"] = "off"
    out["filter_off"] = code(post(None, "MODERATE", "CLOUD_ONLY", body=body))
    os.environ.pop("BIFROST_PRIVACY_FILTER")
    os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
    out["exempt"] = code(post(None, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}, body=body))
    os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
    return out
'''


def test_escaped_args_secret_refused():
    out = _run(_LEAK + r'''
res = {}
for key in ("SECRET_KEY", "API_KEY", "private_key", "DB_PASSWORD"):
    for esc in ("\n", "\t", "\r\n"):
        res[key + repr(esc)] = under_overrides({"messages": tool_msgs("x = 1" + esc + key + " = '" + V + "'\n")})
res["control"] = under_overrides({"messages": tool_msgs("x = 1\nLOG_LEVEL = 'debug'\n")})
print(json.dumps(res))
''')
    ctrl = out.pop("control")
    for k, v in out.items():
        for leg in ("default", "filter_off", "exempt"):
            assert v[leg][0] == 503 and v[leg][1] == [] and v[leg][2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, leg, v)
        assert v["filter_off"][3] == "leak" and v["exempt"][3] == "leak", (k, v)
    for leg in ("default", "filter_off", "exempt"):
        assert ctrl[leg][0] == 200 and ctrl[leg][1] == ["3-fast"], (leg, ctrl)


def test_quoted_authorization_refused():
    out = _run(_LEAK + r'''
res = {}
for name, text in (("json", '{"Authorization": "Basic ' + B + '"}'),
                   ("py", "headers = {'Authorization': 'Basic " + B + "'}"),
                   ("subscript", 'headers["Authorization"] = "Basic ' + B + '"'),
                   ("go", 'req.Header.Set("Authorization", "Basic ' + B + '")')):
    res[name] = under_overrides({"messages": [{"role": "user", "content": text}]})
res["control"] = under_overrides({"messages": [{"role": "user",
                                                "content": "headers = {'Authorization': f'Basic {creds}'}"}]})
print(json.dumps(res))
''')
    ctrl = out.pop("control")
    for k, v in out.items():
        for leg in ("default", "filter_off", "exempt"):
            assert v[leg][0] == 503 and v[leg][1] == [], (k, leg, v)
    for leg in ("default", "filter_off", "exempt"):
        assert ctrl[leg][0] == 200, (leg, ctrl)


def test_escaped_key_matrix_in_the_image_filter():
    """B2, the full matrix in the image's own filter: 29 key spellings x 4 separators x 3 escapes x 4 contexts,
    through the hold (private_kinds) AND the image's leak check (credential_kinds, which runs with the filter
    off or the source exempt)."""
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3] / "harness" / "router" / "tests"))
    from test_rc8_review7_fixes import KEYS, SEPS, ESCAPES
    out = _run(r'''
import privacy_filter as pf
KEYS, SEPS, ESCAPES = %r, %r, %r
V = "Zq8" + "Lm4Rt7Vw2Kp9"
def ctxs(text):
    return {"content": [{"role": "user", "content": json.dumps({"content": text})}],
            "args_string": [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                "function": {"name": "w", "arguments": json.dumps({"path": "f", "content": text})}}]}],
            "args_object": [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                "function": {"name": "w", "arguments": {"path": "f", "content": text}}}]}],
            "tool_result": [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t",
                "content": json.dumps({"stdout": text})}]}]}
miss, total = [], 0
for k in KEYS:
    for sep in SEPS:
        for esc in ESCAPES:
            for name, msgs in ctxs("x = 1" + esc + k + sep + '"' + V + '"' + "\n").items():
                total += 1
                if not pf.private_kinds(msgs) or not pf.credential_kinds(msgs):
                    miss.append([k, sep, esc, name])
ctrl = pf.credential_kinds(ctxs("x = 1\nlog_level = \"" + V + "\"\n")["args_string"])
print(json.dumps({"total": total, "miss": miss, "ctrl": ctrl}))
''' % (KEYS, SEPS, ESCAPES))
    assert out["total"] == 29 * 4 * 3 * 4 and out["miss"] == [], out["miss"][:10]
    assert out["ctrl"] == [], out
