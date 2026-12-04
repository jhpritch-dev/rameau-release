# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc10): the ninth review's findings for the PUBLISHED SOURCE (and the shared shapes), each with a test
that can fail. The image's side is in services/router/tests/test_rc10_image_fixes.py.

B1  an unquoted `key: value` ending in CRLF (a Windows-saved compose file, a k8s Secret, nested YAML, INI
    `password:`, an HTTP `X-Api-Key:` header, a tab-indented pair) was read as prose and not held, in both trees
                                                                        -> test_crlf_*
B2  an unquoted value with inner punctuation (`DB_PASSWORD=Xy7;Qz9...`) and a DB URL password containing `@`
    were masked only up to the punctuation / the first `@`; the rest went out in clear under an override, and
    the leak check did not see the remnant                              -> test_punct_*, test_dburl_*, test_remnant_*
B3  the tool loop's HA breach webhook (HA_WEBHOOK_URL) posted in an offline mode / under the air gap
                                                                        -> test_ha_notify_*
B4  (image) deep nesting with the leak check off; the source now HOLDS it too (it was refused only at
    dispatch)                                                           -> test_deep_*
S   Twilio `SK` keys, Azure `AccountKey=` / `SharedAccessKey=`, a percent-encoded or `:`-bearing Bearer, an XML
    value on its own line                                               -> test_should_fix_*
CORPORA the reviewer's 42 leaks x 9 contexts and 74 ordinary snippets x 2 contexts -> rc10_corpora.py

Every secret-shaped value is ASSEMBLED at runtime.
"""
import json
import types

import pytest

import egress_guard
import egress_shapes
import igor_tool_loop
import main
import offline_guard
import privacy_filter as pf
from config import OperatingMode
from rc10_corpora import BENIGN, C, CRLF_CASES, CTXS, PUNCT_CASES, S, contexts, core_left, survives
from test_rc3_egress_matrix import matrix_rig  # noqa: F401  (fixture)
from test_rc6_review5_fixes import BASE_H, OVERRIDES, depth_rig, _nest  # noqa: F401  (fixture)

V = "Zq7" + "vN2pLk9Rt4WxQ81"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


def U(text):
    return [{"role": "user", "content": text}]


def _visible(messages, enforce="0"):
    """What a cloud tier would receive under an override: the gate's output with the leak check at `enforce`
    ("refused" when it refuses), serialised with any string tool-call arguments decoded."""
    import os
    os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = enforce
    try:
        m2, t2, _n, rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(messages)), None)
    except egress_guard.EgressLeakRefused as e:
        return "refused", e.kinds
    finally:
        os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)
    vis = json.dumps(m2, ensure_ascii=False)
    for mm in m2:
        for tc in mm.get("tool_calls") or []:
            a = tc["function"]["arguments"]
            if isinstance(a, str):
                try:
                    vis += json.dumps(json.loads(a), ensure_ascii=False)
                except Exception:  # noqa: BLE001
                    pass
    return vis, rep


def _window(secret, text, w=8):
    """True if any `w`-character window of `secret` appears in `text` (a partial remnant counts)."""
    return any(secret[i:i + w] in text for i in range(0, max(len(secret) - w, 0) + 1))


def _never_clear(messages, secret):
    """The override path never sends `secret`, not even 8 characters of it: with the leak check OFF the mask
    alone must remove it; with it ON (the default) the payload is fully masked or refused."""
    vis, _ = _visible(messages, "0")
    if vis != "refused":
        assert not _window(secret, vis), vis[:300]
    vis1, _ = _visible(messages, "1")
    if vis1 != "refused":
        assert not _window(secret, vis1), vis1[:300]


# ---------------------------------------------------------------------------------------------------
# B1 -- CRLF line ends
# ---------------------------------------------------------------------------------------------------
REVIEWER_SIX = {
    "compose environment": "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_USER: app\n"
                           "      POSTGRES_PASSWORD: {v}\n",
    "k8s stringData api-key": "apiVersion: v1\nkind: Secret\nstringData:\n  api-key: {v}\n",
    "k8s stringData password": "kind: Secret\nstringData:\n  password: {v}\n",
    "nested yaml db.password": "db:\n  password: {v}\n  host: x\n",
    "ini password colon": "[db]\npassword: {v}\n",
    "http X-Api-Key": "GET /v1 HTTP/1.1\nHost: api.acme.io\nX-Api-Key: {v}\n\n",
    "tab-indented password": "\tpassword:\t{v}\n",
}
# Every KEYVALUE / YAML / INI / HTTP-header row of the README's filter table, followed by another line.
TABLE_ROWS = {
    "password=": "password={v}\nPORT=5432\n",
    "DB_PASSWORD=": "DB_PASSWORD={v}\nPORT=5432\n",
    "DB_PASS=": "DB_PASS={v}\nX=1\n",
    "MYSQL_PWD=": "MYSQL_PWD={v}\nX=1\n",
    "POSTGRES_PASSWORD:": "POSTGRES_PASSWORD: {v}\nX: 1\n",
    "passphrase:": "passphrase: {v}\nX: 1\n",
    "client_secret =": "client_secret = {v}\nx = 1\n",
    "GITHUB_TOKEN=": "GITHUB_TOKEN={v}\nX=1\n",
    "OPENAI_API_KEY=": "OPENAI_API_KEY={v}\nX=1\n",
    "\"api-key\": \"...\"": "{{\n  \"api-key\": \"{v}\",\n  \"x\": 1\n}}\n",
    "clientSecret:": "clientSecret: {v}\nx: 1\n",
    "accessToken:": "accessToken: {v}\nx: 1\n",
    "apiToken:": "apiToken: {v}\nx: 1\n",
    "PGPASSWORD=": "PGPASSWORD={v}\nX=1\n",
    "apikey:": "apikey: {v}\nx: 1\n",
    "'password' =>": "'password' => '{v}',\n'x' => 1\n",
    "--password X": "mysql --password {v}\necho done\n",
    "--token=X": "cli --token={v}\necho done\n",
    "yaml quoted": "  password: '{v}'\n  x: 1\n",
    "compose list form": "environment:\n  - POSTGRES_PASSWORD={v}\n  - X=1\n",
    "Go :=": "apiKey := \"{v}\"\nx := 1\n",
    "_authToken": "//registry.npmjs.org/:_authToken={v}\nx=1\n",
    "Dockerfile ENV": "FROM alpine\nENV DB_PASSWORD {v}\nRUN true\n",
    ".netrc": "machine api.acme.io\nlogin bot\npassword {v}\n",
    "XML": "<datasource>\n<password>{v}</password>\n</datasource>\n",
    "XML own line": "<password>\n  {v}\n</password>\n",
    "PHP define": "define('DB_PASSWORD', '{v}');\ndefine('X', 1);\n",
    "SQL IDENTIFIED BY": "CREATE USER app IDENTIFIED BY '{v}';\nSELECT 1;\n",
    "SQL role": "ALTER ROLE app WITH PASSWORD '{v}';\nSELECT 1;\n",
    "INI =": "[db]\npassword = {v}\nhost = x\n",
    "TOML": "[db]\npassword = \"{v}\"\nhost = \"x\"\n",
    "Authorization: Basic": "GET / HTTP/1.1\nAuthorization: Basic {b64}\nHost: x\n",
    "Authorization: Bearer": "GET / HTTP/1.1\nAuthorization: Bearer {v}{v}\nHost: x\n",
    "curl -H X-API-Key": "curl -H 'X-API-Key: {v}' https://api.acme.io\necho ok\n",
}
ENDINGS = {
    "LF": lambda t: t,
    "CRLF": lambda t: t.replace("\n", "\r\n"),
    "escaped CRLF": lambda t: t.replace("\n", "\\r\\n"),
}


def _fill(tmpl):
    import base64
    return tmpl.format(v=V, b64=base64.b64encode(("app:" + V).encode()).decode())


@pytest.mark.parametrize("ending", sorted(ENDINGS))
@pytest.mark.parametrize("name", sorted(REVIEWER_SIX) + sorted(TABLE_ROWS))
def test_crlf_every_row_held_leakchecked_and_masked(name, ending):
    text = ENDINGS[ending](_fill({**REVIEWER_SIX, **TABLE_ROWS}[name]))
    for ctx in ("plain", "toolargs_str"):
        msgs = contexts(text)[ctx]
        assert pf.private_kinds(msgs), (name, ending, ctx, "hold")
        assert pf.credential_kinds(msgs), (name, ending, ctx, "image leak check")
        _never_clear(msgs, V)


@pytest.mark.parametrize("ending", sorted(ENDINGS))
@pytest.mark.parametrize("text", ["password: my dog\nok: 1\n", "password: ${DB_PASSWORD}\nx: 1\n",
                                  "POSTGRES_PASSWORD: changeme\nX: 1\n", "password: SecretStr\nx: int\n",
                                  "token_type: bearer\nexpires_in: 3600\n"])
def test_crlf_controls_still_not_held(text, ending):
    """The line-end fix must not turn prose, templates, placeholders or type annotations into credentials."""
    assert pf.private_kinds(U(ENDINGS[ending](text))) == []


def test_crlf_reviewer_cases_from_the_review():
    for name, t in CRLF_CASES:
        msgs = U(t)
        assert pf.private_kinds(msgs) and pf.credential_kinds(msgs), name


def test_crlf_bare_cr_line_end():
    assert pf.private_kinds(U("db:\r  password: " + V + "\r  host: x\r"))


def test_crlf_shared_files_are_byte_identical():
    import pathlib
    root = pathlib.Path(egress_shapes.__file__).resolve().parents[2]
    for f in ("egress_shapes.py", "privacy_filter.py"):
        a = (root / "harness" / "router" / f).read_bytes()
        b = (root / "services" / "router" / f).read_bytes()
        assert a == b, f


# ---------------------------------------------------------------------------------------------------
# B2 -- the mask covers what the hold decided on
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,text", PUNCT_CASES, ids=[n for n, _ in PUNCT_CASES])
def test_punct_reviewer_table_never_sent_in_clear(name, text):
    msgs = U(text)
    assert pf.private_kinds(msgs), name
    _never_clear(msgs, S)


PUNCT = [";", ",", ")", "]", "}", "'", "\"", "`", "\\"]
FORMS = ["DB_PASSWORD={a}{p}{b}\nPORT=5432\n", "  password: {a}{p}{b}\n", "export API_TOKEN={a}{p}{b}\n",
         "{{\"cfg\": \"client_secret={a}{p}{b}\"}}"]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("p", PUNCT)
@pytest.mark.parametrize("a", ["X", "Xy7", "Xy7Qa9Lm"])
def test_punct_fuzz_value_is_masked_whole(form, p, a):
    b = S
    text = form.format(a=a, p=p, b=b)
    msgs = U(text)
    assert pf.private_kinds(msgs), text
    _never_clear(msgs, b)


@pytest.mark.parametrize("text", ["password: hunter2},", "f(password=s3cr3tPw)", "{password: hunter2, user: x}",
                                  "password=s3cr3tPw;"])
def test_punct_trailing_punctuation_is_not_masked(text):
    """rc10: trailing punctuation still ends the value the HOLD reads. rc12 (the conservative mask): an UNQUOTED value
    is masked from its start to the end of its line, so the trailing structure goes too -- one placeholder, nothing
    of the value before it, and nothing after it."""
    out, mapping = egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)
    assert len(mapping) == 1, (text, out)
    orig = list(mapping.values())[0]
    assert orig.startswith(("hunter2", "s3cr3tPw")), (text, orig)
    assert out.endswith(list(mapping)[0]), (text, out)


@pytest.mark.parametrize("pw", ["Pa@" + S, S + "@x", "a@b@" + S, "Xy7:" + S, "Xy7%40" + S, "Xy7#" + S, "Xy7?" + S])
@pytest.mark.parametrize("scheme", ["postgres", "mysql", "redis", "mongodb+srv"])
def test_dburl_password_with_at_masked_to_the_host(pw, scheme):
    text = "DATABASE_URL=%s://app:%s@db.acme.io:5432/app" % (scheme, pw)  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    msgs = U(text)
    assert "DBURL" in pf.private_kinds(msgs)
    vis, _ = _visible(msgs, "0")
    assert not _window(S, vis), vis
    assert "@db.acme.io:5432/app" in vis, "the host must survive the mask: " + vis


def test_dburl_ordinary_url_with_an_at_in_the_path_keeps_its_host():
    out, mapping = egress_guard.sanitize_outbound("see postgres://app:" + S + "@db.acme.io/app?x=1 and a@b.io",
                                                  kinds=egress_guard._SECRET_KINDS)
    assert list(mapping.values()) == [S] and "@db.acme.io/app?x=1" in out, out


@pytest.mark.parametrize("text,kind", [
    ("DB_PASSWORD=__BIFROST_KEYVALUE_1__;" + S, "KEYVALUE"),
    ("x = __BIFROST_KEYVALUE_3__)" + S, "KEYVALUE"),
    ("postgres://app:__BIFROST_DBURL_1__@" + S + "@db.acme.io/app", "DBURL"),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    ("Authorization: Bearer __BIFROST_AUTHHEADER_1__:" + S, "AUTHHEADER"),  # rameau-scan: allow bearer-opaque -- synthetic test fixture (review 9)
    ("Authorization: Bearer __BIFROST_AUTHHEADER_1__%2F" + S, "AUTHHEADER"),  # rameau-scan: allow bearer-opaque -- synthetic test fixture (review 9)
])
def test_remnant_leak_check_refuses_a_glued_remainder(text, kind):
    rep = egress_guard.outbound_leak_report(U(text), {})
    assert rep["residual"].get(kind), (text, rep)


@pytest.mark.parametrize("text", [
    "password=__BIFROST_KEYVALUE_1__,user=bob",
    "{\"password\": \"__BIFROST_KEYVALUE_1__\", \"description_of_field\": \"x\"}",
    "f(password=__BIFROST_KEYVALUE_1__), g(x)",
    "postgres://app:__BIFROST_DBURL_1__@db.acme.io/app?mail=a@b.io",  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    "cfg(token=__BIFROST_KEYVALUE_2__).encode(utf8encoding)",
])
def test_remnant_controls_are_clean(text):
    """A placeholder followed by ordinary structure is NOT a remnant -- the check would refuse clean payloads."""
    rep = egress_guard.outbound_leak_report(U(text), {})
    assert rep["residual"] == {}, (text, rep)


@pytest.mark.parametrize("text", ["DB_PASSWORD=Xy7;" + S + "\nPORT=5432\n",
                                  "DATABASE_URL=postgres://app:Pa@" + S + "@db.acme.io/app"])  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
def test_punct_real_dispatch_under_each_override(depth_rig, monkeypatch, text):
    """Through the REAL dispatch_to_tier, under each documented override, the value is never sent in clear,
    and the request IS sent (fully masked, so the leak check passes) -- so the test can fail."""
    c, sent = depth_rig
    for name, headers, env in OVERRIDES:
        sent.clear()
        with monkeypatch.context() as mp:
            for k, v in env.items():
                mp.setenv(k, v)
            body = {"model": "", "stream": False,
                    "messages": [{"role": "user", "content": "Design a distributed consensus protocol\n" + text}]}
            r = c.post("/v1/chat/completions", headers={**BASE_H, **headers}, json=body)
        assert not [s for s in sent if _window(S, s)], (name, r.status_code)
        assert sent and r.status_code == 200, (name, r.status_code)


# ---------------------------------------------------------------------------------------------------
# B3 -- the HA breach webhook makes no request offline
# ---------------------------------------------------------------------------------------------------
def _ha(monkeypatch):
    posted = []
    monkeypatch.setattr(igor_tool_loop, "httpx",
                        types.SimpleNamespace(post=lambda url, **k: posted.append(url)))
    monkeypatch.setenv("HA_WEBHOOK_URL", "https://ha.example.com/api/webhook/placeholder")
    return posted


@pytest.mark.parametrize("offline", ["WORKSHOP_OFFLINE", "JARVIS_OFFLINE", "AIRGAP", "PROBE_FAILS"])
def test_ha_notify_skipped_offline(monkeypatch, offline):
    posted = _ha(monkeypatch)
    if offline == "AIRGAP":
        monkeypatch.setattr(main, "_AIR_GAPPED", True)
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    elif offline == "PROBE_FAILS":
        def _boom():
            raise RuntimeError("probe down (test double)")
        monkeypatch.setattr(offline_guard, "_probe", _boom)
    else:
        monkeypatch.setattr(main, "_AIR_GAPPED", False)
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode(offline), raising=False)
    igor_tool_loop._ha_notify_breach("shell", "req-1")
    assert posted == [], (offline, posted)


def test_ha_notify_control_online_does_post(monkeypatch):
    posted = _ha(monkeypatch)
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    igor_tool_loop._ha_notify_breach("shell", "req-1")
    assert posted == ["https://ha.example.com/api/webhook/placeholder"]


def test_ha_notify_listed_in_the_readme_outbound_table():
    import pathlib
    readme = (pathlib.Path(egress_shapes.__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    sec = readme[readme.index("#### Outbound clients"):]
    sec = sec[:sec.index("\n\nThe GitHub webhook")]
    assert "HA_WEBHOOK_URL" in sec and "no SMTP, Telegram or other notifier" not in readme


# ---------------------------------------------------------------------------------------------------
# B4 (source side) -- an unreadable payload is HELD with the leak check off, not only refused at dispatch
# ---------------------------------------------------------------------------------------------------
def _deep_msgs(depth):
    return [{"role": "user", "content": [{"type": "text", "text": "hi"},
                                         {"type": "text", "text": "x", "meta": _nest(depth, {"k": "password=" + V})}]}]


@pytest.mark.parametrize("enforce", ["0", "1"])
@pytest.mark.parametrize("env", [{}, {"BIFROST_PRIVACY_FILTER": "off"},
                                 {"BIFROST_PRIVACY_EXEMPT_SOURCES": "trusted"}])
def test_deep_source_hold_with_the_leak_check_off(monkeypatch, enforce, env):
    monkeypatch.setenv("BIFROST_EGRESS_LEAK_ENFORCE", enforce)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert main._decide_hold(_deep_msgs(40), "trusted", None) is not None
    if env:      # CONTROL: shallow and clean with the filter skipped and the leak check off -> no hold
        if enforce == "0":
            assert main._decide_hold(_deep_msgs(3), "trusted", None) is None


def test_deep_source_real_dispatch_enforce_off(depth_rig, monkeypatch):
    c, sent = depth_rig
    monkeypatch.setenv("BIFROST_EGRESS_LEAK_ENFORCE", "0")
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    r = c.post("/v1/chat/completions", headers=BASE_H,
               json={"model": "", "messages": _deep_msgs(40), "stream": False})
    assert not sent and r.status_code in (502, 503), (r.status_code, len(sent))


# ---------------------------------------------------------------------------------------------------
# SHOULD-FIX -- cheap shapes
# ---------------------------------------------------------------------------------------------------
def test_should_fix_twilio_and_azure_held_and_masked():
    tw = "SK" + "0123456789abcdef" * 2
    az = "Ab9" * 28 + "Q=="
    for text, secret in [("TWILIO_KEY_SID=" + tw, tw),
                         ("DefaultEndpointsProtocol=https;AccountName=acme;AccountKey=" + az + ";EndpointSuffix=x", az),
                         ("Endpoint=sb://ns.servicebus.windows.net/;SharedAccessKeyName=root;SharedAccessKey="
                          + az + "", az)]:
        assert pf.private_kinds(U(text)), text
        _never_clear(U(text), secret[:-2])


@pytest.mark.parametrize("text", ["SKU-12345 in stock", "the SK" + "z" * 32 + " model", "AccountKey=${AZURE_KEY}",
                                  "SharedAccessKeyName=RootManageSharedAccessKey"])
def test_should_fix_controls_not_held(text):
    assert pf.private_kinds(U(text)) == []


@pytest.mark.parametrize("text", ["Authorization: Bearer abc%2F" + S, "Authorization: Bearer abcdefgh:" + S,  # rameau-scan: allow bearer-opaque -- synthetic test fixture (review 9)
                                  "curl -H 'Authorization: Bearer abc%2F" + S + "'", "Bearer abcdefgh:" + S + S,
                                  "<password>\r\n  " + S + "\r\n</password>", "<password>\\n  " + S + "\\n</password>"])
def test_should_fix_bearer_and_xml_masked_whole(text):
    assert pf.private_kinds(U(text)), text
    _never_clear(U(text), S)


# ---------------------------------------------------------------------------------------------------
# CORPORA -- the ninth reviewer's, as fixtures
# ---------------------------------------------------------------------------------------------------
_PINNED_MISSES = {"Cookie header (known miss)"}


def _evaluate(msgs, core):
    held = bool(pf.private_kinds(msgs))
    img = bool(pf.credential_kinds(msgs))
    import os
    os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)
    try:
        out, _t, _n, _rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(msgs)))
        surv = survives(core, out)
    except egress_guard.EgressLeakRefused:
        surv = False
    return held, img, surv


def _cells(name, text, core):
    """(context, messages) for every cell that has something to hold. rc11: the truncated context runs too; a cut
    that falls before the secret leaves nothing of it (skipped), and a DB URL cut before `@host` is a documented
    known miss (README, rc11)."""
    for cname, cf in CTXS:
        msgs = cf(text)
        if cname == "truncated" and (not core_left(msgs, core) or name in _TRUNCATED_DBURL):
            continue
        yield cname, msgs


_TRUNCATED_DBURL = frozenset({"postgres url in settings.py", "pg url with @ in password"})


@pytest.mark.parametrize("row", [r for r in C if r[3]], ids=lambda r: r[0])
def test_rc10_claimed_leak_held_everywhere_and_never_sent(row):
    name, text, core, _claimed = row
    for cname, msgs in _cells(name, text, core):
        held, img, surv = _evaluate(msgs, core)
        assert held and img and not surv, (name, cname, held, img, surv)


@pytest.mark.parametrize("row", [r for r in C if not r[3]], ids=lambda r: r[0])
def test_rc10_unclaimed_rows_pinned(row):
    name, text, core, _claimed = row
    held = bool(pf.private_kinds(U(text)))
    assert held == (name not in _PINNED_MISSES), (name, held)


@pytest.mark.parametrize("text", BENIGN)
def test_rc10_benign_snippets_pass_untouched(text):
    for ctx in ("plain", "toolarg"):
        if ctx == "plain":
            msgs = U(text)
        else:
            msgs = [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {
                "name": "w", "arguments": json.dumps({"content": text})}}]}]
        assert pf.private_kinds(msgs) == [], (ctx, text[:60])
        vis, rep = _visible(msgs, "1")
        assert vis != "refused" and _n_masked(msgs) == 0, (ctx, text[:60])


def _n_masked(msgs):
    return egress_guard.gate_cloud_payload(json.loads(json.dumps(msgs)))[2]


def test_rc10_corpora_rates_report(capsys):
    claimed = [r for r in C if r[3]]
    total = 0
    ok = 0
    for name, text, core, _c in claimed:
        for _cn, msgs in _cells(name, text, core):
            total += 1
            held, img, surv = _evaluate(msgs, core)
            ok += bool(held and img and not surv)
    fp = sum(1 for t in BENIGN if pf.private_kinds(U(t)))
    with capsys.disabled():
        print("\nrc10 corpora (review 9): claimed leaks held+leak-checked+never-in-clear %d/%d cells (%d rows x up to %d "
              "contexts); benign held %d/%d" % (ok, total, len(claimed), len(CTXS), fp, len(BENIGN)))
    assert ok == total and fp == 0
