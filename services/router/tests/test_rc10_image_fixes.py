# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc10, review 9) in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  an unquoted `key: value` ending in CRLF (compose `environment:`, a k8s `stringData:`, nested YAML, INI
    `password:`, an HTTP `X-Api-Key:` header, a tab-indented pair) was not held and passed the leak check
                                                                        -> test_crlf_*
B4  a payload nested past the scanner's depth (SCAN_ERROR) was dispatched to a cloud tier with
    BIFROST_EGRESS_LEAK_ENFORCE=0 for an exempt source or with the filter off; now held and refused whatever the
    setting                                                             -> test_deep_*
S   `/bifrost light|dual|heavy` changed the process-wide profile with no credential; it now needs the control
    token                                                               -> test_bifrost_profile_*
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_CASES = RIG + r'''
V = "Zq7" + "vN2pLk9Rt4WxQ81"
SIX = {
    "compose": "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_USER: app\n      POSTGRES_PASSWORD: " + V + "\n",
    "k8s_api_key": "apiVersion: v1\nkind: Secret\nstringData:\n  api-key: " + V + "\n",
    "k8s_password": "kind: Secret\nstringData:\n  password: " + V + "\n",
    "nested_yaml": "db:\n  password: " + V + "\n  host: x\n",
    "ini_colon": "[db]\npassword: " + V + "\n",
    "http_x_api_key": "GET /v1 HTTP/1.1\nHost: api.acme.io\nX-Api-Key: " + V + "\n\n",
    "tab_indented": "\tpassword:\t" + V + "\n",
}
ENDINGS = {"LF": lambda t: t, "CRLF": lambda t: t.replace("\n", "\r\n"),
           "escCRLF": lambda t: t.replace("\n", "\\r\\n")}
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
'''


def test_crlf_reviewer_six_held_in_the_image_every_ending():
    out = _run(_CASES + r'''
import privacy_filter as pf
res = {}
for name, t in SIX.items():
    for e, f in ENDINGS.items():
        text = f(t)
        msgs = [{"role": "user", "content": text}]
        res[name + "/" + e] = [pf.private_kinds(msgs), pf.credential_kinds(msgs),
                               code(post(text, "MODERATE", "CLOUD_ONLY"))]
        os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"     # the leak check still holds it
        res[name + "/" + e].append(code(post(text, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"})))
        os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
res["control"] = code(post("Explain binary search", "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    assert out["control"][0] == 200 and out["control"][1], out["control"]       # the rig does dispatch
    for k, v in out.items():
        if k == "control":
            continue
        hold, creds, plain, exempt = v
        assert hold and creds, (k, v)
        assert plain[0] == 503 and plain[1] == [] and plain[2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, v)
        assert exempt[0] == 503 and exempt[1] == [] and exempt[3] == "leak", (k, v)


_DEEP = RIG + r'''
SK = "pass" + "word=" + "Zq7vN2pLk9Rt4WxQ81"
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
def nest(d, leaf):
    v = leaf
    for _ in range(d):
        v = {"a": v}
    return v
def parts(d):
    return [{"type": "text", "text": "hi"}, {"type": "text", "text": "x", "meta": nest(d, {"k": SK})}]
'''


def test_deep_nesting_held_with_the_leak_check_off():
    out = _run(_DEEP + r'''
os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "0"
res = {}
os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
res["exempt_d40"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}))
res["exempt_d3"] = code(post(parts(3), "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}))
os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
os.environ["BIFROST_PRIVACY_FILTER"] = "off"
res["off_d40"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY"))
res["off_d3"] = code(post(parts(3), "MODERATE", "CLOUD_ONLY"))
os.environ.pop("BIFROST_PRIVACY_FILTER")
res["default_d40"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    for k in ("exempt_d40", "off_d40", "default_d40"):
        assert out[k][0] == 503 and out[k][1] == [] and out[k][2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, out[k])
    assert out["exempt_d40"][3] == "leak" and out["off_d40"][3] == "leak", out
    # CONTROL: shallow, leak check off, filter skipped -> it IS dispatched (so the deep legs can fail)
    assert out["exempt_d3"][0] == 200 and out["exempt_d3"][1], out
    assert out["off_d3"][0] == 200 and out["off_d3"][1], out


def test_deep_dispatch_to_tier_refuses_scan_error_with_the_leak_check_off():
    """The last word before a cloud send (dispatch_to_tier) refuses an unreadable payload whatever the setting --
    a path that reached it without the hold above still cannot send it."""
    out = _run(_DEEP + r'''
import importlib
os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "0"
importlib.reload(main)        # the REAL dispatch_to_tier (RIG replaced it)
from config import Tier
sent = []
async def _cloud(**kw):
    sent.append(1)
    return {}
main.anthropic_chat_completion = _cloud
main.openai_compat_chat_completion = _cloud
cloud = [t for t in Tier if main.is_cloud_tier(t)][0]
res = {}
for name, msgs in (("deep", [{"role": "user", "content": parts(40)}]),
                   ("shallow_secret", [{"role": "user", "content": parts(3)}])):
    try:
        asyncio.run(main.dispatch_to_tier(cloud, msgs, False, 0.2, 16))
        res[name] = "sent"
    except main.EgressLeakRefused as e:
        res[name] = "refused:" + ",".join(e.kinds if hasattr(e, "kinds") else e.args[0])
    except Exception as e:  # noqa: BLE001
        res[name] = "error:" + type(e).__name__
res["sent"] = len(sent)
print(json.dumps(res))
''')
    assert out["deep"].startswith("refused") and "SCAN_ERROR" in out["deep"], out
    # CONTROL: with the leak check off a readable credential is NOT refused here (that is the documented setting)
    assert not out["shallow_secret"].startswith("refused"), out


def test_bifrost_profile_switch_needs_the_token():
    out = _run(RIG + r'''
import commands
os.environ["BIFROST_CONTROL_TOKEN"] = "t0k-test"
before = main.settings.bifrost_profile.value
r1 = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "/bifrost heavy"}]})
s1 = main.settings.bifrost_profile.value
r0 = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "/bifrost"}]})
r2 = client.post("/v1/chat/completions", headers={"X-Bifrost-Control": "t0k-test"},
                 json={"messages": [{"role": "user", "content": "/bifrost heavy"}]})
s2 = main.settings.bifrost_profile.value
print(json.dumps({"before": before, "s1": s1, "s2": s2, "c1": r1.status_code, "show": r0.status_code,
                  "t1": r1.text[-400:]}))
''')
    assert out["s1"] == out["before"] and "unchanged" in out["t1"], out
    assert out["show"] == 200, out
    assert out["s2"] != out["before"], out          # CONTROL: with the token it switches
