# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc11, review 10) in the IMAGE (services/router), run in a subprocess like the other image tests.

B1  a password containing an escaped quote, sent by an EXEMPT source, passed the image's leak check
                                                                        -> test_b1_*
B2  a prefixed literal inside JSON-escaped text (a JSONL or log line)   -> test_b2_*
B3  a truncated SECRET_KEY / SQL / XML value with no closing quote or tag, and a token cut off inside itself, on the
    DEFAULT path                                                        -> test_b3_*
B4  JSON encoded twice                                                  -> test_b4_*
B5  the image installs no tracing SDK (no langsmith / langchain / langgraph / opentelemetry exporter) -> test_b5_*
Every secret-shaped value is assembled at runtime.
"""
import os
import re

from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

HERE = os.path.dirname(os.path.abspath(__file__))

_CASES = RIG + r'''
V = "Lk8" + "vRt2Wq9XaPm4"
ESC = 'DB_PASSWORD="Zq' + chr(92) + '"' + V + '"' + chr(10)
CASES = {
    "b1_escaped_quote": ESC,
    "b1_escaped_quote_json": json.dumps({"password": 'Zq"' + V}),
    "b2_prefixed_log": "DEBUG src=" + json.dumps('var connectionPassword = @"' + V + '";') + " end",
    "b2_prefixed_jsonl": json.dumps({"a": 1}) + chr(10) + json.dumps({"code": 'db_password = r"' + V + '"'}),
    "b3_django": "DEBUG = False" + chr(10) + "SECRET_KEY = '" + V,
    "b3_django_marker": "DEBUG = False" + chr(13) + chr(10) + "SECRET_KEY = '" + V + chr(13) + chr(10) + "[... truncated ...]",
    "b3_sql": "CREATE USER app WITH PASSWORD '" + V,
    "b3_xml": "<servers><server><password>" + V,
    "b3_cut_token": "TOKEN=gh" + "p_" + "Jo6nazxOPyDX" + chr(10) + "[... truncated ...]",
    "b4_double": json.dumps(json.dumps({"content": "password: " + chr(34) + V + chr(34)})),
}
def code(r):
    return [r[0], r[1], (r[2].get("error") or {}).get("code"), (r[2].get("error") or {}).get("hold")]
'''


def test_rc11_cases_held_on_the_default_path_and_refused_for_an_exempt_source():
    out = _run(_CASES + r'''
import privacy_filter as pf
res = {}
for name, text in CASES.items():
    msgs = [{"role": "user", "content": text}]
    res[name] = [pf.private_kinds(msgs), bool(pf.leak_refusal(msgs)), code(post(text, "MODERATE", "CLOUD_ONLY"))]
    os.environ["BIFROST_PRIVACY_EXEMPT_SOURCES"] = "trusted"     # the leak check still refuses it
    res[name].append(code(post(text, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Source": "trusted"})))
    os.environ.pop("BIFROST_PRIVACY_EXEMPT_SOURCES")
res["control"] = code(post("Explain binary search", "MODERATE", "CLOUD_ONLY"))
print(json.dumps(res))
''')
    assert out["control"][0] == 200 and out["control"][1], out["control"]       # the rig does dispatch
    for k, v in out.items():
        if k == "control":
            continue
        hold, refusal, plain, exempt = v
        assert hold and refusal, (k, v)
        assert plain[0] == 503 and plain[1] == [] and plain[2] == "EGRESS_HOLD_NO_LOCAL_TIER", (k, v)
        assert exempt[0] == 503 and exempt[1] == [] and exempt[3] == "leak", (k, v)


def test_rc11_false_positives_dispatch_in_the_image():
    out = _run(RIG + r'''
import privacy_filter as pf
res = {}
for t in ["def __init__(self, token=None):", "ssh git@github.com", "requests.post(u, json={'password': pw})",
          "export const authToken = writable<string | null>(null);", "then run npm_install"]:
    res[t] = [pf.private_kinds([{"role": "user", "content": t}]), post(t, "MODERATE", "CLOUD_ONLY")[0]]
print(json.dumps(res))
''')
    for t, (kinds, status) in out.items():
        assert kinds == [] and status == 200, (t, kinds, status)


def test_b5_image_installs_no_tracing_sdk():
    """The image's requirements name no SDK that exports by itself (the source's LangSmith guard is not needed)."""
    root = os.path.dirname(HERE)
    names = []
    for fn in os.listdir(root):
        if fn.startswith("requirements") and fn.endswith(".txt"):
            with open(os.path.join(root, fn), encoding="utf-8") as f:
                names += [re.split(r"[<>=\[;\s]", ln.strip(), maxsplit=1)[0].lower() for ln in f
                          if ln.strip() and not ln.lstrip().startswith("#")]
    assert names, "no requirements file found"          # CONTROL: the scan read something
    bad = [n for n in names if n.startswith(("langsmith", "langchain", "langgraph", "opentelemetry-exporter",
                                             "sentry", "posthog", "wandb", "mlflow", "datadog", "ddtrace"))]
    assert bad == [], bad
