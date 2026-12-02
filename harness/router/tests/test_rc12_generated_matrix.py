# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc12): the credential tests are GENERATED from the README, not collected from the last reviewer.

Ten reviews kept finding claimed formats in contexts nobody had tested, because each release candidate ported the
previous reviewer's probes and nothing enumerated  claim x context x path  on its own. This module does:

  CLAIMS    every credential example the README's "catches" column names (rc12_claims.py) -- and a coverage test
            parses the README and fails when a backticked example has no claim, or a claim names an example the
            README no longer has;
  CONTEXTS  the contexts the design names (plain, fence, LF, CRLF, bare CR, escaped CRLF, JSON string, JSON object,
            tool arguments as a string and as an object, tool_result, role:tool, Anthropic tool_use, JSONL, a
            prefixed log line, single- and double-escaped, truncated mid-value, truncated with a marker line);
  PATHS     the default path (the hold, and the image's leak check, which is the same privacy_filter module) and
            each documented override (cloud directive on a direct address, exempt source, filter off), with the
            leak check on and off, in the published source's real outbound gate;
and a COVERAGE ASSERTION that fails when any defined claim, context or override is not exercised. A value fuzz over
the printable set runs the assignment shapes with generated passwords.

A cell that does not hold is either fixed or listed in KNOWN_CELL_MISSES with its reason, and pinned (strict xfail):
when a fix makes it pass, the list -- and the README's known misses -- must be updated.
"""
import json
import os
import random
import re
import string
import zlib

import pytest

import egress_guard
import privacy_filter as pf
from rc11_corpora import leaked
from rc12_claims import CLAIMS, NOT_AN_EXAMPLE
from test_rc3_egress_matrix import matrix_rig  # noqa: F401  (fixture used by depth_rig)
from test_rc6_review5_fixes import BASE_H, OVERRIDES, depth_rig  # noqa: F401  (fixture)

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(ROUTER))
CREDENTIAL_ROW_KINDS = ("SECRET", "KEYVALUE", "AUTHHEADER", "BEARER", "PEM", "DBURL", "JWT", "HEXSECRET")
WINDOW = 10


# ---------------------------------------------------------------------------------------------- contexts
def _cut(text, secret, mid):
    i = text.find(secret)
    if i < 0:
        return None, None
    keep = max(len(secret) // 2, min(len(secret), 6)) if mid else len(secret)
    return text[: i + keep], secret[:keep]


def _tool_args(text, as_obj):
    args = {"path": "cfg", "content": text}
    return [{"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
        "name": "write_file", "arguments": args if as_obj else json.dumps(args)}}]}]


CONTEXTS = {
    "plain": lambda t: [{"role": "user", "content": t}],
    "fence": lambda t: [{"role": "user", "content": "Why does this fail?\n```\n" + t + "\n```\n"}],
    "lf": lambda t: [{"role": "user", "content": "Here is the file:\n" + t + "\nthanks"}],
    "crlf": lambda t: [{"role": "user", "content": ("Here is the file:\n" + t + "\nthanks").replace("\n", "\r\n")}],
    "bare_cr": lambda t: [{"role": "user", "content": ("Here is the file:\n" + t + "\nthanks").replace("\n", "\r")}],
    "escaped_crlf": lambda t: [{"role": "user", "content": "file=" + t.replace("\n", "\\r\\n")}],
    "json_string": lambda t: [{"role": "user", "content": json.dumps(t)}],
    "json_object": lambda t: [{"role": "user", "content": json.dumps({"file": "cfg", "content": t})}],
    "tool_args_str": lambda t: _tool_args(t, False),
    "tool_args_obj": lambda t: _tool_args(t, True),
    "tool_result": lambda t: [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": t}]}],
    "role_tool": lambda t: [{"role": "tool", "tool_call_id": "c1", "content": t}],
    "anthropic_tool_use": lambda t: [{"role": "assistant", "content": [
        {"type": "tool_use", "id": "tu1", "name": "write_file", "input": {"path": "cfg", "content": t}}]}],
    "jsonl": lambda t: [{"role": "user", "content": "\n".join([json.dumps({"lvl": "info", "msg": "start"}),
                         json.dumps({"lvl": "debug", "msg": t}), json.dumps({"lvl": "info", "msg": "done"})])}],
    "prefixed_log": lambda t: [{"role": "user", "content": "2026-12-02 10:00:01 DEBUG payload=" +
                                json.dumps({"cfg": t}) + " len=42"}],
    "single_escaped": lambda t: [{"role": "user", "content": "body: " + json.dumps(t)[1:-1]}],
    "double_escaped": lambda t: [{"role": "user", "content": json.dumps(json.dumps(t))}],
    "truncated_mid": None,       # built from the claim (needs the secret's position)
    "truncated_marker": None,
}
# The design's list (DESIGN-rameau-rc-batch-from-ten-reviews-2026-12-02.md, 3.3), plus the Anthropic tool_use input.
REQUIRED_CONTEXTS = ["plain", "fence", "lf", "crlf", "bare_cr", "escaped_crlf", "json_string", "json_object",
                     "tool_args_str", "tool_args_obj", "tool_result", "role_tool", "anthropic_tool_use", "jsonl",
                     "prefixed_log", "single_escaped", "double_escaped", "truncated_mid", "truncated_marker"]


def build(claim, ctx):
    """(messages, the part of the secret present) for one cell."""
    text, secret = claim["text"], claim["secret"]
    if ctx == "truncated_mid":
        t, s = _cut(text, secret, True)
        return [{"role": "user", "content": t}], s
    if ctx == "truncated_marker":
        t, s = _cut(text, secret, False)
        return [{"role": "user", "content": t + "\n[... truncated ...]\n"}], s
    return CONTEXTS[ctx](text), secret


# Cells that do not hold today, each with its reason; pinned (strict xfail) so a fix forces the list to change.
KNOWN_CELL_MISSES = {
    ("jwt", "truncated_mid"): "a JWT cut inside its payload (two segments, no signature) is the documented JWT negative "
                              "and is not usable without its signature (README Known misses)",
}


def _leak_in(out, secret):
    if len(secret) < 6:
        return None                       # too short to tell from ordinary text; the hold is what is asserted
    return leaked(out, secret, w=min(WINDOW, len(secret)))


def _gate(messages, enforce):
    os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = enforce
    try:
        out, _t, _n, _rep = egress_guard.gate_cloud_payload(json.loads(json.dumps(messages)))
        return False, out
    except egress_guard.EgressLeakRefused:
        return True, None
    finally:
        os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)


CELLS = [(c["id"], ctx) for c in CLAIMS for ctx in REQUIRED_CONTEXTS]
_BY_ID = {c["id"]: c for c in CLAIMS}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_EGRESS_LEAK_ENFORCE"):
        monkeypatch.delenv(k, raising=False)


def _cell_params():
    out = []
    for cid, ctx in CELLS:
        marks = []
        if (cid, ctx) in KNOWN_CELL_MISSES:
            marks.append(pytest.mark.xfail(strict=True, reason=KNOWN_CELL_MISSES[(cid, ctx)]))
        out.append(pytest.param(cid, ctx, marks=marks, id="%s|%s" % (cid, ctx)))
    return out


@pytest.mark.parametrize("cid,ctx", _cell_params())
def test_generated_cell(cid, ctx, monkeypatch):
    """Default path: held, and the image's leak check refuses it. Each documented override, leak check on and off: the
    published source's outbound gate refuses it or sends no WINDOW-character run of the secret, at any escape depth."""
    claim = _BY_ID[cid]
    messages, secret = build(claim, ctx)
    assert pf.private_kinds(messages), "not held on the default path"
    assert pf.leak_refusal(messages), "the image's leak check passes it"
    for name, _headers, env in OVERRIDES:
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        for enforce in ("1", "0"):
            refused, out = _gate(messages, enforce)
            if not refused:
                assert _leak_in(out, secret) is None, (name, enforce, json.dumps(out)[:400])
        for k in env:
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------------------------------------- coverage assertions
def _readme_catches_spans():
    t = open(os.path.join(REPO, "README.md"), encoding="utf-8").read()
    a = t.index("#### What the filter catches")
    b = t.index("**JSON escapes**", a)
    rows, cur = [], None
    for line in t[a:b].splitlines():
        if line.startswith("| `"):
            cur = [line]
            rows.append(cur)
        elif line.startswith("|") or not line.strip():
            cur = None
        elif cur is not None:
            cur.append(line)
    spans = {}
    for row in rows:
        text = " ".join(row)
        ticks = re.findall(r"`[^`]*`", text)
        masked = text
        for i, tk in enumerate(ticks):
            masked = masked.replace(tk, "\x00%d\x00" % i, 1)
        cells = masked.split("|")
        kinds_cell, catches_cell = cells[1], cells[2]
        kinds = [ticks[int(m)][1:-1] for m in re.findall(r"\x00(\d+)\x00", kinds_cell)]
        if not any(k in CREDENTIAL_ROW_KINDS for k in kinds):
            continue
        for m in re.findall(r"\x00(\d+)\x00", catches_cell):
            spans.setdefault(ticks[int(m)][1:-1], set()).update(kinds)
    return spans


def test_coverage_every_readme_example_has_a_generated_claim():
    spans = _readme_catches_spans()
    assert len(spans) >= 100, len(spans)                 # the parser found the table (a positive control)
    covered = {s for c in CLAIMS for s in c["covers"]} | set(NOT_AN_EXAMPLE)
    missing = sorted(set(spans) - covered)
    assert not missing, "README examples with no generated claim: %r" % missing


def test_coverage_no_claim_names_an_example_the_readme_dropped():
    spans = _readme_catches_spans()
    stale = sorted({s for c in CLAIMS for s in c["covers"]} - set(spans))
    assert not stale, "claims cover README examples that no longer exist: %r" % stale
    stale_na = sorted(set(NOT_AN_EXAMPLE) - set(spans))
    assert not stale_na, "NOT_AN_EXAMPLE entries the README no longer has: %r" % stale_na


def test_coverage_every_context_claim_and_override_is_exercised():
    assert list(CONTEXTS) == REQUIRED_CONTEXTS, "a defined context is not in the generated list, or vice versa"
    assert {cid for cid, _ in CELLS} == set(_BY_ID), "a claim is not generated"
    for ctx in REQUIRED_CONTEXTS:
        assert sum(1 for _, c in CELLS if c == ctx) == len(CLAIMS), ctx
    assert {n for n, _, _ in OVERRIDES} == {"override+cloud", "exempt-source", "filter-off"}
    assert len(CELLS) == len(CLAIMS) * len(REQUIRED_CONTEXTS)
    assert len({c["id"] for c in CLAIMS}) == len(CLAIMS), "duplicate claim ids"
    for k in KNOWN_CELL_MISSES:
        assert k in set(CELLS), ("a known miss names a cell that is not generated", k)
    kinds = {c["kind"] for c in CLAIMS}
    assert kinds == set(CREDENTIAL_ROW_KINDS), sorted(set(CREDENTIAL_ROW_KINDS) - kinds)


def test_coverage_every_cell_contains_its_secret():
    for cid, ctx in CELLS:
        messages, secret = build(_BY_ID[cid], ctx)
        assert secret and (len(secret) < 6 or _leak_in(messages, secret) is not None), (cid, ctx)


# ---------------------------------------------------------------------------------------------- end to end
E2E_CONTEXTS = ("plain", "tool_args_obj", "crlf")


@pytest.mark.parametrize("name,headers,env", OVERRIDES)
def test_generated_real_dispatch_under_each_override(depth_rig, monkeypatch, name, headers, env):
    """Through the REAL dispatch_to_tier: every claim in three contexts, under each override. The request is refused
    (503) or sent with no WINDOW-character run of the secret; at least some are sent, so the test can fail."""
    c, sent = depth_rig
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    n_sent = 0
    for claim in CLAIMS:
        for ctx in E2E_CONTEXTS:
            messages, secret = build(claim, ctx)
            msgs = [{"role": "user", "content": "Design a distributed consensus protocol"}] + messages
            sent.clear()
            r = c.post("/v1/chat/completions", headers={**BASE_H, **headers},
                       json={"model": "", "stream": False, "messages": msgs})
            assert r.status_code in (200, 503), (claim["id"], ctx, r.status_code)
            if sent:
                n_sent += 1
                for s in sent:
                    if len(secret) >= 6:
                        win = secret[:min(WINDOW, len(secret))]
                        assert all(secret[i:i + WINDOW] not in s for i in range(max(1, len(secret) - WINDOW + 1))), \
                            (name, claim["id"], ctx, win)
    assert n_sent > 0, "nothing was dispatched -- the test could not fail"


# ---------------------------------------------------------------------------------------------- value fuzz
_FUZZ_TEMPLATES = {
    "dotenv": (lambda v: "APP=1\nDB_PASSWORD=%s\nPORT=5432\n" % v, False),
    "yaml": (lambda v: "db:\n  password: %s\n  port: 5432\n" % v, False),
    "py_double": (lambda v: 'password = "%s"\n' % v.replace("\\", "\\\\").replace('"', '\\"'), True),
    "json": (lambda v: json.dumps({"user": "app", "password": v}), True),
    "sql": (lambda v: "CREATE USER app WITH PASSWORD '%s';\n" % v.replace("'", "''"), True),
}
_PRINTABLE = "".join(ch for ch in string.printable if ch not in "\t\n\r\x0b\x0c")


def _fuzz_values(n, quoted, seed):
    """n generated passwords. Exclusions are COUNTED and returned: a value the README documents as not a credential
    (a template, a placeholder, `EXAMPLE`, an identifier-shaped literal, a comment start) is resampled, never silently
    dropped."""
    r = random.Random(seed)
    alphabet = _PRINTABLE if quoted else "".join(ch for ch in _PRINTABLE if not ch.isspace())
    vals, excluded = [], {}

    def why(v):
        if "EXAMPLE" in v:
            return "EXAMPLE"
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            return "no letter+digit"
        if re.match(r"[\s#;'\"`$({<\[!&|*%]", v) or re.search(r"\s$", v):
            return "starts like syntax / ends in space"
        if re.search(r"\$\{|\{\{|\$\(|`", v):
            return "template or substitution"
        if not quoted and v.startswith("="):
            return "unquoted, starts with = (README: `password == x` is a comparison)"
        if not quoted and re.fullmatch(r"[A-Za-z0-9_]+", v) and "_" in v:
            return "identifier-shaped (known miss)"
        if not quoted and re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", v):
            return "member-access-shaped (README: code)"
        if not quoted and re.search(r"\s#|//", v):
            return "comment marker"
        if re.search(r"(?i)x{4,}|\*{4,}|0{6,}", v):
            return "placeholder run"
        return None
    while len(vals) < n:
        v = "".join(r.choice(alphabet) for _ in range(r.randint(14, 24)))
        w = why(v)
        if w:
            excluded[w] = excluded.get(w, 0) + 1
            continue
        vals.append(v)
    return vals, excluded


FUZZ_N = 120


@pytest.mark.parametrize("tmpl", sorted(_FUZZ_TEMPLATES))
def test_value_fuzz_held_and_never_sent_in_clear(tmpl, capsys):
    make, quoted = _FUZZ_TEMPLATES[tmpl]
    vals, excluded = _fuzz_values(FUZZ_N, quoted, seed=zlib.crc32(tmpl.encode()))
    with capsys.disabled():
        print("\n[fuzz %s] %d values; resampled (README exclusions): %s" % (tmpl, len(vals), excluded))
    bad = []
    for v in vals:
        for ctx in ("plain", "tool_args_obj", "crlf", "json_string"):
            messages = CONTEXTS[ctx](make(v))
            if not pf.private_kinds(messages):
                bad.append((v, ctx, "not held"))
                continue
            for enforce in ("1", "0"):
                refused, out = _gate(messages, enforce)
                if not refused and _leak_in(out, v) is not None:
                    bad.append((v, ctx, "sent in clear", enforce))
    assert not bad, bad[:10]
