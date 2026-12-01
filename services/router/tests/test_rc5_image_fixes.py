# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc5, review 4) fixes in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  camelCase / glued / short credential assignments hold (503 in a cloud-only band, nothing dispatched)
S1  the leak check, ON by default: a credential holds even for an exempt source or with the filter off
    (the image has no mask), and dispatch_to_tier refuses a cloud send that still carries one
S2  every X-Bifrost-Egress field is read, in either order
NIT one version; no 192.168.x placeholder in config
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_POSTS = RIG + r'''
PW = "Zq8" + "Kx4" + "Lm2"
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
'''


def test_image_b1_credentials_hold():
    out = _run(_POSTS + r'''
res = {}
res["camel"] = code(post('my config: {"clientSecret": "' + PW + '"} why does login fail?', "MODERATE", "CLOUD_ONLY"))
res["glued"] = code(post("PGPASSWORD=" + PW + " psql -h db -U app", "MODERATE", "CLOUD_ONLY"))
res["short"] = code(post("DB_PASSWORD=admin please review my compose file", "MODERATE", "CLOUD_ONLY"))
res["flag"] = code(post("mysql -u root --password " + PW, "MODERATE", "CLOUD_ONLY"))
res["prose"] = code(post("password: my dog is called Rex, is that a good password?", "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    for k in ("camel", "glued", "short", "flag"):
        assert out[k][:3] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER"], (k, out[k])
    assert out["prose"][0] == 200 and out["prose"][1] == ["3-fast"], out["prose"]   # CONTROL: prose passes


def test_image_leak_check_holds_exempt_source_and_filter_off():
    out = _run(_POSTS + r'''
res = {}
os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
res["exempt_cred"] = code(post("DB_PASSWORD=" + PW, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}))
res["exempt_path"] = code(post(PRIVATE, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}))
os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
os.environ["BIFROST_PRIVACY_FILTER"] = "off"
res["off_cred"] = code(post("DB_PASSWORD=" + PW, "MODERATE", "CLOUD_ONLY"))
os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "0"
res["off_cred_noenforce"] = code(post("DB_PASSWORD=" + PW, "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    assert out["exempt_cred"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER", "leak"], out
    assert out["off_cred"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER", "leak"], out
    # CONTROLS: an exemption still lets private CONTEXT out; enforcement off lets the credential out
    assert out["exempt_path"][:2] == [200, ["3-fast"]], out
    assert out["off_cred_noenforce"][:2] == [200, ["3-fast"]], out


def test_image_dispatch_refuses_a_cloud_send_with_a_credential():
    out = _run(r'''
import main
from config import Tier, TIER_BACKENDS
cloud = next(t for t, b in TIER_BACKENDS.items() if b.get("type") != "ollama")
res = {}
try:
    asyncio.run(main.dispatch_to_tier(tier=cloud, messages=[{"role": "user", "content": "DB_PASSWORD=" + "Zq8Kx4Lm2"}],
                                      stream=False, temperature=0.0, max_tokens=8))
    res["raised"] = None
except main.EgressLeakRefused as e:
    res["raised"] = e.kinds
except Exception as e:
    res["raised"] = "other:" + type(e).__name__
print(json.dumps(res))
''')
    assert out["raised"] == ["KEYVALUE"], out


def test_image_repeated_egress_header_fields():
    out = _run(_POSTS + r'''
from starlette.datastructures import Headers
import privacy_filter as pf
res = {}
for order in (("cloud", "local"), ("local", "cloud"), ("cloud", "cloud")):
    h = Headers(raw=[(b"x-bifrost-egress", order[0].encode()), (b"x-bifrost-egress", order[1].encode())])
    res["/".join(order)] = pf.directive(pf.egress_header(h))
    main.settings.current_mode = OperatingMode("CLOUD_ONLY")
    st["dispatched"].clear()
    r = client.post("/v1/chat/completions", headers=[("X-Complexity-Hint", "MODERATE"),
                    ("X-Bifrost-Egress", order[0]), ("X-Bifrost-Egress", order[1])],
                    json={"messages": [{"role": "user", "content": CLEAN}], "stream": False})
    res["http " + "/".join(order)] = [r.status_code, list(st["dispatched"])]
print(json.dumps(res))
''')
    assert out["cloud/local"] == "local" and out["local/cloud"] == "local" and out["cloud/cloud"] == "cloud"
    assert out["http cloud/local"] == [503, []] and out["http local/cloud"] == [503, []]
    assert out["http cloud/cloud"] == [200, ["3-fast"]]                     # CONTROL


def test_image_version_and_no_lan_placeholder():
    out = _run(r'''
import main, config
src = open(config.__file__, encoding="utf-8").read()
print(json.dumps({"v": main.app.version, "lan": "192.168" in src}))
''')
    assert out == {"v": "1.1.0", "lan": False}
