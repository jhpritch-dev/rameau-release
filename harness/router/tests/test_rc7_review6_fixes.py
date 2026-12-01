# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc7): the sixth review's findings, each with a test that can fail.

B1  a credential in a NESTED YAML map (docker-compose `environment:`, a Kubernetes Secret's `stringData:`, the
    first child of a map) was neither held nor masked: the separator's whitespace crossed the line break, so
    the parent key swallowed the real pair                               -> test_yaml_*
B2  a credential in an OBJECT (tool-call arguments as an object, an Anthropic tool_use input, a tool schema's
    default/example) was read as two strings, never as a pair           -> test_pair_*
B3  the mask decided each kind against text an earlier kind had already rewritten, so a hex key could be held
    and still sent unmasked                                              -> test_mask_reads_the_original_*
B4  the docs promised "a credential is never sent"; the promise is now what is guaranteed (the `local`
    directive and the offline modes) and what is detection             -> test_offline_modes_have_no_cloud_tier
S   the cheap misses (Go :=, prefixed literals, .encode() on a literal, URL query keys, _authToken, curl -H /
    -u, Dockerfile ENV, .netrc, Docker config.json auth, XML, PHP define, SQL IDENTIFIED BY) and the placeholder
    false positives (sk-xxx..., ghp_XXX..., AWS's EXAMPLE keys, REPLACE_ME, YOUR_..._HERE)
                                                                         -> RC7_HOLDS, RC7_PASSES
    the image's leak check read no `role`                                -> test_role_is_read
CORPORA the reviewer's own 85 ordinary snippets and 26 credential leaks   -> rc7_corpora.py

Every secret-shaped value is ASSEMBLED at runtime: no key-shaped literal sits in this file.
"""
import json
import pathlib
import random

import pytest

import egress_guard
import egress_shapes
import main
import privacy_filter as pf
from rc7_corpora import REVIEWER_FALSE_POSITIVES, REVIEWER_TRUE_POSITIVES, S, tool_messages
from test_rc3_egress_matrix import _is_cloud, matrix_rig  # noqa: F401  (fixture)
from test_rc4_review3_fixes import _fake
from test_rc6_review5_fixes import BASE_H, OVERRIDES, depth_rig  # noqa: F401  (fixture)

ROOT = pathlib.Path(__file__).resolve().parents[3]
PW = "Kx9" + _fake(9, "rc7pw")
PW2 = "Vb4" + _fake(9, "rc7pw2")
B64 = "S3g5" + "bVEydkxwNw=="


def _kinds(text):
    return pf.private_kinds([{"role": "user", "content": text}])


def _gate(messages, tools=None):
    """('refused', kinds) or ('sent', payload_json) -- the real dispatch-point gate."""
    try:
        m2, t2, _n, _rep = egress_guard.gate_cloud_payload(messages, tools)
    except egress_guard.EgressLeakRefused as e:
        return "refused", e.kinds
    return "sent", json.dumps([m2, t2])


def _never_sent_in_clear(messages, tools, secret):
    verdict, detail = _gate(messages, tools)
    return verdict == "refused" or secret not in detail


def test_shared_modules_are_byte_identical_in_both_trees():
    for name in ("privacy_filter.py", "egress_shapes.py"):
        assert (ROOT / "harness" / "router" / name).read_bytes() == \
               (ROOT / "services" / "router" / name).read_bytes(), name


# ---------------------------------------------------------------------------------------------------
# B1 -- multi-line YAML
# ---------------------------------------------------------------------------------------------------
YAML = {
    "compose-environment-map": "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_PASSWORD: {pw}\n",
    "k8s-stringData": "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  password: {pw}\n",
    "k8s-data-base64": "apiVersion: v1\nkind: Secret\ndata:\n  password: " + B64 + "\n",
    "first-child-of-a-map": "db:\n  password: {pw}\n  host: db\n",
    "nested-3-levels": "app:\n  db:\n    creds:\n      api_key: {pw}\n",
    "list-form-env": "services:\n  db:\n    environment:\n      - POSTGRES_PASSWORD={pw}\n",
    "second-child": "db:\n  host: db\n  password: {pw}\n",
}


def _yaml(name):
    return YAML[name].replace("{pw}", PW)


@pytest.mark.parametrize("name", sorted(YAML))
def test_yaml_holds(name):
    assert "KEYVALUE" in _kinds(_yaml(name)), name


@pytest.mark.parametrize("name", sorted(YAML))
def test_yaml_is_masked_at_the_dispatch_gate(name):
    secret = B64 if "base64" in name else PW
    verdict, payload = _gate([{"role": "user", "content": _yaml(name)}])
    assert verdict == "sent" and secret not in payload, (name, verdict)


@pytest.mark.parametrize("name", sorted(YAML))
def test_yaml_image_leak_check_sees_it(name):
    assert "KEYVALUE" in pf.credential_kinds([{"role": "user", "content": _yaml(name)}])


COMPOSE_PASTE = "Why does my stack fail to start?\n" + YAML["compose-environment-map"].replace("{pw}", PW)


@pytest.mark.parametrize("strategy", ["INTERACTIVE", "TWO_PASS", "PIPELINE", "FANOUT", "AUTOPILOT"])
def test_yaml_compose_paste_end_to_end_never_reaches_cloud(matrix_rig, strategy):
    """The reviewer's end-to-end probe: before rc7 the compose prompt reached 3-synthesis (INTERACTIVE,
    PIPELINE, FANOUT) and the TWO_PASS cloud reviewer."""
    matrix_rig["post"](strategy, "cascade", False, COMPOSE_PASTE)
    assert not any(_is_cloud(c) for c in matrix_rig["called"]), (strategy, matrix_rig["called"])


def test_yaml_compose_paste_messages_endpoint(matrix_rig):
    matrix_rig["post"]("INTERACTIVE", "messages", False, COMPOSE_PASTE)
    assert not any(_is_cloud(c) for c in matrix_rig["called"]), matrix_rig["called"]


def test_yaml_control_clean_compose_reaches_cloud(matrix_rig):
    """CONTROL: the same rig and prompt without the password does reach cloud -- so the test can fail."""
    clean = COMPOSE_PASTE.replace("POSTGRES_PASSWORD: " + PW, "POSTGRES_DB: app")
    matrix_rig["post"]("INTERACTIVE", "cascade", False, clean)
    assert any(_is_cloud(c) for c in matrix_rig["called"]), matrix_rig["called"]


def test_yaml_does_not_join_lines_in_prose():
    """The fix keeps the value on its own line: a heading followed by prose is not an assignment."""
    assert _kinds("Password:\nUse a passphrase of four random words.") == []


# ---------------------------------------------------------------------------------------------------
# B2 -- object-form pairs
# ---------------------------------------------------------------------------------------------------
def _openai_object_args(secret, key="password"):
    return [{"role": "user", "content": "connect to the db"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
             "function": {"name": "db_connect", "arguments": {"host": "db", key: secret}}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "auth failed"}]


def _anthropic_tool_use(secret):
    return [{"role": "user", "content": "connect"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "db_connect",
                                               "input": {"user": "app", "db_password": secret}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                          "content": [{"type": "text", "text": "auth failed"}]}]}]


def _tool_result_object(secret):
    return [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                          "content": {"config": {"api_key": secret}}}]}]


def _nested_pair(secret):
    return [{"role": "user", "content": [{"type": "text", "text": "hi", "meta": {"a": {"b": {"clientSecret": secret}}}}]}]


PAIR_MESSAGES = {
    "openai-object-args": _openai_object_args,
    "openai-object-args-camel": lambda s: _openai_object_args(s, "accessToken"),
    "anthropic-tool_use-input": _anthropic_tool_use,
    "tool_result-object": _tool_result_object,
    "nested-object": _nested_pair,
}


def _schema_tools(secret, field):
    prop = {"type": "string", "description": "the key"}
    prop[field] = [secret] if field == "examples" else secret
    return [{"type": "function", "function": {"name": "f", "parameters": {
        "type": "object", "properties": {"api_key": prop}}}}]


@pytest.mark.parametrize("name", sorted(PAIR_MESSAGES))
def test_pair_holds(name):
    assert "KEYVALUE" in pf.private_kinds(PAIR_MESSAGES[name](PW)), name


@pytest.mark.parametrize("name", sorted(PAIR_MESSAGES))
def test_pair_image_leak_check_sees_it(name):
    assert "KEYVALUE" in pf.credential_kinds(PAIR_MESSAGES[name](PW)), name


@pytest.mark.parametrize("name", sorted(PAIR_MESSAGES))
def test_pair_is_masked_in_place_key_kept(name):
    msgs = PAIR_MESSAGES[name](PW)
    verdict, payload = _gate(msgs)
    assert verdict == "sent" and PW not in payload and "__BIFROST_KEYVALUE_" in payload, (name, verdict)


@pytest.mark.parametrize("field", ["default", "example", "examples", "const"])
def test_pair_tool_schema_literals(field):
    tools = _schema_tools(PW, field)
    msgs = [{"role": "user", "content": "hi"}]
    assert "KEYVALUE" in pf.private_kinds(msgs, tools)
    assert "KEYVALUE" in pf.credential_kinds(msgs, tools)
    verdict, payload = _gate(msgs, tools)
    assert verdict == "sent" and PW not in payload, (field, verdict)


@pytest.mark.parametrize("value", ["string", "${API_KEY}", "<your-api-key>", "********", "changeme", ""])
def test_pair_placeholders_and_schema_words_pass(value):
    msgs = [{"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function",
             "function": {"name": "f", "arguments": {"api_key": value, "token": value}}}]}]
    assert pf.private_kinds(msgs) == []
    _m, _map, n = egress_guard.sanitize_messages_secrets(msgs)
    assert n == 0


def test_pair_non_credential_keys_pass():
    msgs = [{"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function",
             "function": {"name": "f", "arguments": {"max_tokens": "4096", "token_type": "bearer",
                                                      "password_policy": "strict", "user": "app"}}}]}]
    assert pf.private_kinds(msgs) == []


def test_pair_real_dispatch_under_each_override(depth_rig, monkeypatch):
    """Through the REAL dispatch_to_tier (cloud backends record what they would send): an Anthropic tool_use
    input carrying a password, under each documented override, is never sent in the clear."""
    c, sent = depth_rig
    for name, headers, env in OVERRIDES:
        sent.clear()
        with monkeypatch.context() as mp:
            for k, v in env.items():
                mp.setenv(k, v)
            body = {"model": "", "stream": False, "messages": _openai_object_args(PW)}
            r = c.post("/v1/chat/completions", headers={**BASE_H, **headers}, json=body)
        assert not [s for s in sent if PW in s], (name, r.status_code)
        assert sent and r.status_code == 200, (name, r.status_code)    # it IS sent -- masked


def test_pair_real_dispatch_messages_endpoint_filter_off(depth_rig, monkeypatch):
    c, sent = depth_rig
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    msgs = _anthropic_tool_use(PW)
    msgs[-1]["content"].append({"type": "text", "text": "Design a distributed consensus protocol"})  # COMPLEX
    body = {"model": "bifrost-auto", "max_tokens": 32, "stream": False, "messages": msgs}
    r = c.post("/v1/messages", headers=BASE_H, json=body)
    assert not [s for s in sent if PW in s], r.status_code
    assert sent, ("nothing reached the cloud recorder, so this proves nothing", r.status_code)


def test_pair_control_without_a_secret_is_sent_unchanged(depth_rig):
    c, sent = depth_rig
    msgs = _openai_object_args("string")
    r = c.post("/v1/chat/completions", headers={**BASE_H, "X-Bifrost-Egress": "cloud",
                                                "X-Tier-Override": "3-synthesis"},
               json={"model": "", "stream": False, "messages": msgs})
    assert sent and r.status_code == 200 and "__BIFROST_" not in sent[-1]


# ---------------------------------------------------------------------------------------------------
# B3 -- every kind decided against the ORIGINAL text
# ---------------------------------------------------------------------------------------------------
def _hex(n, seed):
    return _fake(n, seed, "0123456789abcdef")


def test_mask_reads_the_original_reviewers_case():
    """`auth <padding> pass=zq <hex>`: the hold saw HEXSECRET (auth within 64 chars), the mask -- after
    `pass=zq` grew into a 22-character placeholder -- did not, and the hex key went out."""
    key = _hex(40, "rc7b3")
    for pad in range(34, 51, 4):
        text = "auth " + ("x" * pad) + " pass=zq " + key
        assert "HEXSECRET" in _kinds(text), pad
        verdict, payload = _gate([{"role": "user", "content": text}])
        assert verdict == "sent" and key not in payload, pad


def test_hex_context_window_is_64_characters_known_miss():
    """README: HEXSECRET needs a credential word in the 64 characters before the hex run. Further back on the
    same line it is a documented known miss -- and the hold and the mask agree about it (the reviewer's probe
    at gaps 54..66)."""
    key = _hex(40, "rc7win")
    near = "auth " + "x" * 50 + " " + key
    far = "auth " + "x" * 70 + " " + key
    assert "HEXSECRET" in _kinds(near) and _gate([{"role": "user", "content": near}])[1].count(key) == 0
    assert _kinds(far) == []


def test_mask_fuzz_interleaved_secrets():
    """Random interleavings of several credentials and filler: every value the hold's predicates find in the
    ORIGINAL text is absent from what the gate sends."""
    rng = random.Random(1207)
    for i in range(200):
        vals = {"hex": _hex(rng.choice([32, 40, 48, 64]), "fz%d" % i), "pw": _fake(rng.randint(2, 9), "fp%d" % i),
                "sk": "sk-" + "proj-" + _fake(24, "fs%d" % i)}
        parts = ["token " + vals["hex"], "pass=" + vals["pw"], "key: " + vals["sk"],
                 "filler " * rng.randint(0, 6), "secret " + "y" * rng.randint(0, 30)]
        rng.shuffle(parts)
        text = " ".join(parts)
        orig = egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)[1].values()
        verdict, payload = _gate([{"role": "user", "content": text}])
        if verdict == "sent":
            assert not [v for v in orig if v in payload and len(v) >= 6], (i, text)


def test_mask_spans_do_not_overlap_and_earlier_shapes_win():
    sk = "sk-" + "ant-" + "api03-" + _fake(30, "rc7ov")
    out, mapping = egress_guard.sanitize_outbound("ANTHROPIC_API_KEY=" + sk, kinds=egress_guard._SECRET_KINDS)
    assert sk in mapping.values() and out.count("__BIFROST_") == 1 and "SECRET" in out


# ---------------------------------------------------------------------------------------------------
# role, read by both trees
# ---------------------------------------------------------------------------------------------------
def test_role_is_read():
    sk = "sk-" + "proj-" + _fake(30, "rc7role")
    msgs = [{"role": "user token=" + sk, "content": "hi"}]
    assert "SECRET" in pf.private_kinds(msgs)
    assert "SECRET" in pf.credential_kinds(msgs)
    assert pf.private_kinds([{"role": "user", "content": "hi"}]) == []


# ---------------------------------------------------------------------------------------------------
# S -- the cheap misses now hold, the placeholders now pass
# ---------------------------------------------------------------------------------------------------
RC7_HOLDS = [
    ("go-:=", 'apiKey := "{pw}"'),
    ("go-:=-password", 'password := "{pw}"'),
    ("python-bytes", "PASSWORD = b'{pw}'"),
    ("python-raw", 'secret = r"{pw}"'),
    ("csharp-verbatim", 'var password = @"{pw}";'),
    ("fstring-without-substitution", 'token = f"{pw}"'),
    ("literal-.encode()", 'PASSWORD = "{pw}".encode()'),
    ("literal-.strip()", "secret = '{pw}'.strip()"),
    ("url-query-with-scheme", "GET https://maps.example.com/api?address=x&api_key={pw}"),
    ("url-query-no-scheme", "api?token={pw}&page=1"),
    ("npmrc-_authToken", "//registry.npmjs.org/:_authToken={pw}"),
    ("curl-H-x-api-key", "curl -H 'X-API-Key: {pw}' https://api.example.com/v1"),
    ("dockerfile-ENV-space", "ENV DB_PASSWORD {pw}"),
    ("curl-u", "curl -" + "u admin:{pw} https://api.example.com"),
    ("netrc", "machine api.example.com\n  login bob\n  password {pw}\n"),
    ("docker-config-auth", '{"auths": {"ghcr.io": {"auth": "' + B64 + '"}}}'),
    ("maven-xml", "<server>\n  <id>nexus</id>\n  <password>{pw}</password>\n</server>"),
    ("php-define", "define('DB_PASSWORD', '{pw}');"),
    ("sql-identified-by", "CREATE USER app IDENTIFIED BY '{pw}';"),
    ("sql-with-password", "CREATE ROLE app WITH PASSWORD '{pw}';"),
    ("pair-inside-a-rejected-pair", "http: password={pw}"),
    ("pair-inside-a-rejected-pair-2", "note: api_key={pw}"),
]
RC7_PASSES = [
    ("sk-placeholder", "sk-" + "x" * 24),
    ("ghp-placeholder", "ghp_" + "X" * 36),
    ("aws-doc-key-id", "AKIAIOSFODNN7" + "EXAMPLE"),
    ("aws-doc-secret", "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"),
    ("replace-me", 'token: "REPLACE_ME"'),
    ("changeme-upper", "password=CHANGEME"),
    ("your-key-here", "API_KEY=YOUR_API_KEY_HERE"),
    ("insert-here", "api_key = 'insert-your-key-here'"),
    ("maven-template", "<password>${env.NEXUS_PW}</password>"),
    ("fstring-substitution", 'token = f"Bearer {t}"'),
    ("auth-setting-true", "auth: true"),
    ("auth-setting-word", "auth: basic"),
    ("plain-query-string", "see https://example.com/docs?page=2&sort=asc"),
    ("password-prose-no-machine", "password reset links expire in 15 minutes"),
    ("curl-u-variables", "curl -u $USER:$PASS https://api.example.com"),
    ("go-call", "token := getToken()"),
    ("dockerfile-env-path", "ENV PATH /usr/local/bin:$PATH"),
    ("xml-non-credential", "<username>deploy</username>"),
    ("sql-placeholder", "ALTER USER app IDENTIFIED BY $1;"),
]


@pytest.mark.parametrize("label,text", RC7_HOLDS, ids=[r[0] for r in RC7_HOLDS])
def test_rc7_holds_and_is_masked(label, text):
    t = text.replace("{pw}", PW)
    secret = B64 if "auth" in label and "docker" in label else PW
    assert "KEYVALUE" in _kinds(t), label
    verdict, payload = _gate([{"role": "user", "content": t}])
    assert verdict == "sent" and secret not in payload, (label, verdict)


@pytest.mark.parametrize("label,text", RC7_PASSES, ids=[r[0] for r in RC7_PASSES])
def test_rc7_placeholders_and_code_pass(label, text):
    assert _kinds(text) == [], label
    _m, _map, n = egress_guard.sanitize_messages_secrets([{"role": "user", "content": text}])
    assert n == 0, label


# ---------------------------------------------------------------------------------------------------
# Known misses (README) -- pinned, so a change in either direction is a deliberate docs change
# ---------------------------------------------------------------------------------------------------
RC7_KNOWN_MISSES = [
    ("yaml-block-scalar", "password: |\n  {pw}\n"),
    ("powershell-securestring", 'ConvertTo-SecureString "{pw}" -AsPlainText -Force'),
    ("split-across-parts", None),
    ("netrc-without-machine", "login bob\npassword {pw}\n"),
    ("java-setter", 'ds.setPassword("{pw}");'),
    ("python-tuple", "('password', '{pw}')"),
    ("cookie-header", "Cookie: session={pw}"),
    ("docker-auth-not-base64", '{"auths": {"r.io": {"auth": "{pw}&3"}}}'),
    ("provider-key-with-zero-width", "key sk-" + "proj-Zq9Kx4Lm2Vb\u200b7Wd3Ty8Pn5Rs1Qa"),
    ("provider-key-with-full-width", "key sk-" + "proj-Zq9Kx4Lm2Vb\uff417Wd3Ty8Pn5Rs1Qa"),
]


@pytest.mark.parametrize("label,text", RC7_KNOWN_MISSES, ids=[r[0] for r in RC7_KNOWN_MISSES])
def test_rc7_known_misses(label, text):
    if text is None:
        msgs = [{"role": "user", "content": [{"type": "text", "text": "password="},
                                             {"type": "text", "text": PW}]}]
    else:
        msgs = [{"role": "user", "content": text.replace("{pw}", PW)}]
    assert pf.private_kinds(msgs) == [], label


# ---------------------------------------------------------------------------------------------------
# CORPORA -- the reviewer's own (rc7) beside rc6's fixture
# ---------------------------------------------------------------------------------------------------
def test_reviewer_corpora_sizes():
    assert len(REVIEWER_FALSE_POSITIVES) == 85 and len(REVIEWER_TRUE_POSITIVES) == 26


@pytest.mark.parametrize("text", REVIEWER_FALSE_POSITIVES)
def test_reviewer_false_positives_pass_untouched(text):
    msgs = [{"role": "user", "content": text}]
    assert pf.private_kinds(msgs) == []
    _m, _map, n = egress_guard.sanitize_messages_secrets(msgs)
    assert n == 0
    assert _gate(msgs)[0] == "sent"


@pytest.mark.parametrize("label,text,key,claimed", REVIEWER_TRUE_POSITIVES,
                         ids=[r[0] for r in REVIEWER_TRUE_POSITIVES])
def test_reviewer_true_positives_held_and_fully_masked(label, text, key, claimed):
    msgs = tool_messages(label) if text is None else [{"role": "user", "content": text}]
    secret = S[key]
    assert pf.private_kinds(msgs), label
    assert pf.credential_kinds(msgs), label
    verdict, payload = _gate(msgs)
    assert verdict == "refused" or secret not in payload, (label, verdict)


def test_corpora_rates_report(capsys):
    fp = sum(1 for t in REVIEWER_FALSE_POSITIVES if pf.private_kinds([{"role": "user", "content": t}]))
    tp = 0
    for label, text, key, _c in REVIEWER_TRUE_POSITIVES:
        msgs = tool_messages(label) if text is None else [{"role": "user", "content": text}]
        tp += bool(pf.private_kinds(msgs)) and _never_sent_in_clear(msgs, None, S[key])
    print("RC7 reviewer corpora: false positives %d/%d, true positives held+masked %d/%d"
          % (fp, len(REVIEWER_FALSE_POSITIVES), tp, len(REVIEWER_TRUE_POSITIVES)))
    assert fp == 0 and tp == len(REVIEWER_TRUE_POSITIVES)


# ---------------------------------------------------------------------------------------------------
# B4 -- the GUARANTEE: the offline modes carry no cloud tier, in either tree
# ---------------------------------------------------------------------------------------------------
def test_offline_modes_have_no_cloud_tier():
    import config
    offline = [m for m in config.OperatingMode if m.value.endswith("_OFFLINE")]
    assert {m.value for m in offline} >= {"WORKSHOP_OFFLINE", "JARVIS_OFFLINE"}
    for mode in offline:
        for band, tiers in config.CASCADE_TABLES[mode].items():
            for t in tiers:
                assert not main._cloud_tier(t.value), (mode.value, band, t.value)


def test_offline_mode_air_gaps_the_router(monkeypatch):
    import config
    monkeypatch.setattr(main.settings, "current_mode", config.OperatingMode.WORKSHOP_OFFLINE, raising=False)
    assert main._air_gapped()


def test_offline_modes_control_workshop_has_a_cloud_tier():
    """CONTROL: the online default does list a cloud tier, so the check above can fail."""
    import config
    tiers = [t for ts in config.CASCADE_TABLES[config.OperatingMode.WORKSHOP].values() for t in ts]
    assert any(main._cloud_tier(t.value) for t in tiers)
