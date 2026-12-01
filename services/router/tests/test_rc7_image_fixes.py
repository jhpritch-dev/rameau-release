# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc7, review 6) in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  a docker-compose paste with a password in its `environment:` map holds (it used to route to the cloud)
B2  an Anthropic/OpenAI tool call whose arguments are an OBJECT with a password holds -- and, with the filter
    off or for an exempt source, the leak check refuses it (`hold: leak`)
    the image's leak check reads the `role` too
B4  the offline mode (WORKSHOP_OFFLINE) has no cloud tier in any band
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_POSTS = RIG + r'''
PW = "Kx9" + "mQ2vLp7Wd"
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
COMPOSE = ("Why does my stack fail?\nservices:\n  db:\n    image: postgres:16\n    environment:\n"
           "      POSTGRES_PASSWORD: " + PW + "\n")
TOOL_MSGS = [{"role": "user", "content": "connect to the db"},
             {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
              "function": {"name": "db_connect", "arguments": {"host": "db", "password": PW}}}]},
             {"role": "tool", "tool_call_id": "c1", "content": "auth failed"}]
'''


def test_image_compose_paste_holds():
    out = _run(_POSTS + r'''
res = {"compose": code(post(COMPOSE, "MODERATE", "CLOUD_ONLY")),
       "control_clean": code(post(COMPOSE.replace("POSTGRES_PASSWORD: " + PW, "POSTGRES_DB: app"),
                                  "MODERATE", "CLOUD_ONLY"))}
print(json.dumps(res))
''')
    assert out["compose"][0] == 503 and out["compose"][1] == [] and \
        out["compose"][2] == "EGRESS_HOLD_NO_LOCAL_TIER", out
    assert out["control_clean"][0] == 200 and out["control_clean"][1] == ["3-fast"], out   # CONTROL


def test_image_object_tool_args_hold_and_leak_check_refuses_under_overrides():
    out = _run(_POSTS + r'''
res = {"default": code(post(None, "MODERATE", "CLOUD_ONLY", body={"messages": TOOL_MSGS}))}
os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
res["exempt"] = code(post(None, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"},
                          body={"messages": TOOL_MSGS}))
os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
os.environ["BIFROST_PRIVACY_FILTER"] = "off"
res["filter_off"] = code(post(None, "MODERATE", "CLOUD_ONLY", body={"messages": TOOL_MSGS}))
clean = json.loads(json.dumps(TOOL_MSGS))
clean[1]["tool_calls"][0]["function"]["arguments"]["password"] = "string"
res["control_filter_off_clean"] = code(post(None, "MODERATE", "CLOUD_ONLY", body={"messages": clean}))
print(json.dumps(res))
''')
    for k in ("default", "exempt", "filter_off"):
        assert out[k][0] == 503 and out[k][1] == [] and out[k][2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, out[k])
    assert out["exempt"][3] == "leak" and out["filter_off"][3] == "leak", out
    assert out["control_filter_off_clean"][0] == 200 and out["control_filter_off_clean"][1] == ["3-fast"], out


def test_image_role_is_read_by_the_leak_check():
    out = _run(_POSTS + r'''
import privacy_filter as pf
sk = "sk-" + "proj-" + "Zq9Kx4Lm2Vb7Wd3Ty8Pn5Rs1"
print(json.dumps({"role": pf.credential_kinds([{"role": "user token=" + sk, "content": "hi"}]),
                  "control": pf.credential_kinds([{"role": "user", "content": "hi"}])}))
''')
    assert "SECRET" in out["role"] and out["control"] == [], out


def test_image_offline_mode_has_no_cloud_tier():
    out = _run(_POSTS + r'''
from config import CASCADE_TABLES
bad = [[b.value, t.value] for b, ts in CASCADE_TABLES[OperatingMode.WORKSHOP_OFFLINE].items()
       for t in ts if main.is_cloud_tier(t)]
ctrl = [t.value for ts in CASCADE_TABLES[OperatingMode.WORKSHOP].values() for t in ts if main.is_cloud_tier(t)]
print(json.dumps({"bad": bad, "control": ctrl}))
''')
    assert out["bad"] == [] and out["control"], out
