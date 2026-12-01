# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc6, review 5) in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  a credential nested past the scanner's depth is held (SCAN_ERROR), never dispatched -- also for an exempt
    source and with the filter off (the leak check)
S1  ordinary developer code does not hold (the credential rows read values, not code; bare digests pass)
S2  an empty X-Bifrost-Egress value holds
and a user message whose content is a list of parts no longer 500s (it reached `str.startswith`).
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_POSTS = RIG + r'''
import hashlib
SK = "sk-" + "ant-" + "api03-" + "Zq9Kx4Lm2" * 4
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


def test_image_deep_secret_is_held_under_every_override():
    out = _run(_POSTS + r'''
res = {}
res["d3"] = code(post(parts(3), "MODERATE", "CLOUD_ONLY"))
res["d40"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY"))
os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
res["d40_exempt"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"}))
os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
os.environ["BIFROST_PRIVACY_FILTER"] = "off"
res["d40_off"] = code(post(parts(40), "MODERATE", "CLOUD_ONLY"))
res["d3_off"] = code(post(parts(3), "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    for k in ("d3", "d40", "d40_exempt", "d40_off", "d3_off"):
        assert out[k][0] == 503 and out[k][1] == [] and out[k][2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, out[k])
    assert out["d40_off"][3] == "leak" and out["d3_off"][3] == "leak", out


def test_image_list_content_is_routed_not_500():
    out = _run(_POSTS + r'''
res = {"clean_parts": code(post([{"type": "text", "text": "Explain binary search"}], "MODERATE", "CLOUD_ONLY"))}
print(json.dumps(res))
''')
    assert out["clean_parts"][0] == 200 and out["clean_parts"][1] == ["3-fast"], out


def test_image_ordinary_code_is_routed():
    out = _run(_POSTS + r'''
hx = hashlib.sha256(b"digest").hexdigest()
res = {}
for i, t in enumerate(["const token = await getToken();", "token = response.token",
                       "password: ${{ secrets.DB_PASSWORD }}", "apiKey: import.meta.env.VITE_API_KEY",
                       "PASSWORD=$(openssl rand -hex 16)", "token = 'Bearer ' + t", hx + "  ubuntu.iso",
                       "Digest: " + hx, "UPDATE tokens SET revoked = true WHERE token = $1"]):
    res[str(i)] = code(post(t, "MODERATE", "CLOUD_ONLY"))
res["control_credential"] = code(post("DB_PASSWORD=" + "Zq8Kx4Lm2", "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    for k, v in out.items():
        if k == "control_credential":
            assert v[0] == 503 and v[1] == [], v          # CONTROL: a real credential still holds
        else:
            assert v[0] == 200 and v[1] == ["3-fast"], (k, v)


def test_image_empty_egress_header_holds():
    out = _run(_POSTS + r'''
res = {"empty": code(post("Explain binary search", "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Egress": ""})),
       "trailing_comma": code(post("Explain binary search", "MODERATE", "CLOUD_ONLY",
                                   headers={"X-Bifrost-Egress": "cloud,"})),
       "control_none": code(post("Explain binary search", "MODERATE", "CLOUD_ONLY"))}
print(json.dumps(res))
''')
    for k in ("empty", "trailing_comma"):
        assert out[k][:4] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER", "directed"], (k, out[k])
    assert out["control_none"][0] == 200, out
