# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc13, review A) in the IMAGE (services/router), run in a subprocess like the other image tests.

D1-D4  decorated lines (docker build steps, a diff's `+`, `cat -n`, `> `), a quoted value with a remark, a PEM body
       with trailing blanks, HTML-escaped and percent-encoded text: held on the default path, and an exempt source's
       request is refused by the leak check                                   -> test_rc13_cases_*
FP     the reviewer's false positives dispatch                               -> test_rc13_false_positives_*
F4     the image's control check already compares bytes: a non-ASCII header is a 401 -> test_rc13_control_*
Every secret-shaped value is assembled at runtime.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_CASES = RIG + r'''
import html, urllib.parse
V = "7bE" + "havoK3nQ9vLp2Xw8RtY5mZa"
B = "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW"
HEAD = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"
CASES = {
    "d1_step": "Step 4/9 : ENV API_TOKEN " + V,
    "d1_buildkit": "#5 [3/6] ENV API_TOKEN " + V,
    "d1_diff": "+ENV API_TOKEN " + V,
    "d1_cat_n": "     2" + chr(9) + "ENV API_TOKEN " + V,
    "d1_quote": "> ENV API_TOKEN " + V,
    "d2_remark": 'API_KEY="' + V + '" (expires 2027)',
    "d3_pem_trailing": HEAD + " " + chr(10) + B + "  " + chr(10) + B[::-1] + " ",
    "d4_html": "<pre>" + html.escape('{"password": "' + V + '"}') + "</pre>",
    "d4_pct": "body=cfg%3D" + urllib.parse.quote("DB_PASSWORD=" + V, safe=""),
}
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
'''


def test_rc13_cases_held_on_the_default_path_and_refused_for_an_exempt_source():
    out = _run(_CASES + r'''
import privacy_filter as pf
res = {}
for name, text in CASES.items():
    msgs = [{"role": "user", "content": text}]
    res[name] = [pf.private_kinds(msgs), bool(pf.leak_refusal(msgs)), code(post(text, "MODERATE", "CLOUD_ONLY"))]
    os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"
    res[name].append(code(post(text, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"})))
    os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
res["control"] = code(post("Explain binary search", "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    assert out["control"][0] == 200 and out["control"][1], out["control"]
    for k, v in out.items():
        if k == "control":
            continue
        hold, refusal, plain, exempt = v
        assert hold and refusal, (k, v)
        assert plain[0] == 503 and plain[1] == [] and plain[2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, v)
        assert exempt[0] == 503 and exempt[1] == [] and exempt[3] == "leak", (k, v)


def test_rc13_false_positives_dispatch_in_the_image():
    out = _run(RIG + r'''
import privacy_filter as pf
res = {}
for t in ["val apiKey = BuildConfig.MAPS_API_KEY", "let token = try await auth.fetchToken()",
          "$password = $_POST['password'];", 'password := os.Getenv("DB_PASSWORD")',
          "Step 4/9 : ENV PATH /usr/local/bin", "<p>Tom &amp; Jerry</p>"]:
    res[t] = [pf.private_kinds([{"role": "user", "content": t}]), post(t, "MODERATE", "CLOUD_ONLY")[0]]
print(json.dumps(res))
''')
    for t, (kinds, status) in out.items():
        assert kinds == [] and status == 200, (t, kinds, status)


def test_rc13_control_header_non_ascii_is_401():
    out = _run(r'''
import control
os.environ["BIFROST_CONTROL_TOKEN"] = "t0ken-" + "x" * 20
res = {}
for name, v in (("non_ascii", "caf" + chr(233)), ("right", "t0ken-" + "x" * 20)):
    d = control.control_denial({"X-Bifrost-Control": v})
    res[name] = d[0] if d else None
print(json.dumps(res))
''')
    assert out["non_ascii"] == 401, out
    assert out["right"] is None, out
