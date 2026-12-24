#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The doc-claim registry check (v1.1.0-rc12).

WHY. Reviews 7 to 10 each blocked on an absolute sentence ("no outbound request on any path", "never leaves part
of the value behind", "refused whatever the setting") that one counter-example falsified. Absolutes were written as
summaries, and nothing tied a sentence to the test that proves it.

THE RULE.
  * An absolute word -- never, every, always, whatever, any path, all paths -- may appear ONLY inside a guarantees
    section: README "#### What is guaranteed, and what is detection" and the release notes' "**What is guaranteed,
    and what is detection.**" paragraph. Anywhere else in scope it fails the check (say what was tested instead).
  * Inside a guarantees section, every sentence that carries an absolute word is a REGISTERED CLAIM: an entry of
    tools/claims_registry.json with an id (G-*), its text (verbatim up to whitespace), and at least one test id
    (`path::function`) that exists.
  * Every registered claim is found in its document, and every test it names exists. A claim reworded in the docs
    without its registry entry fails.
  * The claims of the README's "What the filter catches" table are registered separately, one per worked example,
    in harness/router/tests/rc12_claims.py and run by test_rc12_generated_matrix.py (whose coverage tests fail on an
    example without a claim); this check covers the prose.

  * rc13 (review A): an EGRESS CLAIM -- a sentence with a quantifier (no, all, any, nothing, guaranteed ...), an egress
    verb (leave, sent, reach, stay, upload ...) and an egress subject (request, prompt, credential, data, trace ...) --
    must be registered wherever it appears; inside a guarantees section so must any sentence with an egress verb and
    subject. An absolute word outside a guarantees section passes only inside a registered claim.

SCOPE: README.md, RELEASE-NOTES-v1.1.md, RELEASE-NOTES-v1.2.md and SECURITY.md, each WHOLE (rc12 read only the README's privacy section).
Fenced code blocks are skipped; a paragraph break and each table row end a sentence. Whitespace is normalised;
markdown emphasis is kept.

One verdict line: `CLAIMS: PASS -- ...` (exit 0), `CLAIMS: FAIL -- N problem(s)` (exit 1) or
`CLAIMS: CANNOT JUDGE -- ...` (exit 2: a document, a section anchor or the registry is missing).

`--self-test` proves the check can fail before its PASS is believed: on a copy of the three documents and the
registry it plants (1) an absolute word outside the guarantees section, (2) a registered claim reworded in its
document, (3) a claim naming a test that does not exist, (4) an unregistered absolute sentence inside a guarantees
section, and (rc13) the four plants review A made: an absolute at the top of the README, a plain guarantee sentence
with no absolute word, "All private requests stay local, guaranteed." outside the guarantees, and "No credential
leaves on any route." in SECURITY.md -- each must FAIL -- and the unmodified copy must PASS.
"""
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, "tools", "claims_registry.json")
ABS = re.compile(r"(?i)\b(?:never|every|always|whatever|any path|all paths|on any route|in all cases"
                 r"|under no circumstances|impossible)\b")
# rc13 (review A, docs 2): an EGRESS CLAIM -- a sentence that says what does or does not leave the machine -- is a claim
# whether or not it uses one of the words above ("All private requests stay local", "No credential leaves").
# A sentence is one when it has a quantifier, an egress verb and an egress subject. Inside a guarantees section any
# sentence with an egress verb and subject is one ("A held request does not leave the machine").
EGRESS_Q = re.compile(r"(?i)\b(?:never|every|always|whatever|all|any|no|nothing|none|guaranteed?|cannot|can't"
                      r"|impossible)\b")
EGRESS_V = re.compile(r"(?i)\b(?:leaves?|leaving|left the machine|sent|reach(?:es)?|stays?|uploaded|uploads?"
                      r"|egress(?:es)?)\b")
EGRESS_S = re.compile(r"(?i)\b(?:requests?|prompts?|credentials?|secrets?|passwords?|data|traffic|connections?"
                      r"|payloads?|traces?)\b")
DOCS = ("README.md", "RELEASE-NOTES-v1.1.md", "RELEASE-NOTES-v1.2.md", "SECURITY.md")
GUARANTEES = {
    "README.md": ("#### What is guaranteed, and what is detection", " #### "),
    "RELEASE-NOTES-v1.1.md": ("**What is guaranteed, and what is detection.**", "**The failure it addresses.**"),
}


class CannotJudge(Exception):
    pass


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


_FENCE = re.compile(r"(?ms)^```.*?^```[^\n]*$")
_TABLE_ROW = re.compile(r"(?m)^\|.*\|[ \t]*$")


def scoped(doc: str, text: str) -> str:
    """rc13 (review A, docs 2): the WHOLE document (rc12 read only the README's privacy section). Fenced code blocks
    are dropped (commands, not claims); each table row becomes its own sentence (it ends with a full stop)."""
    if doc == "README.md" and "### Keeping private requests local" not in text:
        raise CannotJudge("README.md: no '### Keeping private requests local'")
    text = _FENCE.sub("", text)
    text = _TABLE_ROW.sub(lambda m: "\n%s%s %s\n" % (CUT, m.group(0).rstrip(), CUT), text)
    return re.sub(r"\n[ \t]*\n", "\n%s\n" % CUT, text)       # a paragraph ends a sentence


CUT = "¶"     # a sentence boundary the markdown does not show: a paragraph break, either side of a table row


def egress_claim(sentence: str) -> bool:
    return bool(EGRESS_Q.search(sentence) and EGRESS_V.search(sentence) and EGRESS_S.search(sentence))


def guarantee_span(doc: str, n: str):
    if doc not in GUARANTEES:
        return None
    start, end = GUARANTEES[doc]
    a = n.find(start)
    b = n.find(end, a + len(start)) if a >= 0 else -1
    if a < 0 or b < 0:
        raise CannotJudge("%s: guarantees section anchors not found" % doc)
    return a, b


def sentences(n: str, a: int, b: int):
    """(start, end) of each sentence of n[a:b]: split after `.`, `:` or `;` followed by a space and a capital, a
    list marker or a bold opener, and before each `- ` / `1. ` list item."""
    cuts = [a]
    for m in re.finditer(r"(?<=[.;:])\s+(?=[A-Z*`(]|\d+\. |- )|\s(?=- \*\*|\d+\. \*\*)|\s*" + CUT + r"\s*", n[a:b]):
        cuts.append(a + m.end())
    cuts.append(b)
    return [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1) if cuts[i + 1] > cuts[i]]


def test_exists(ref: str) -> bool:
    path, _, func = ref.partition("::")
    p = os.path.join(ROOT, path)    # tests are always resolved in the real tree
    if not func or not os.path.isfile(p):
        return False
    with open(p, encoding="utf-8") as f:
        return re.search(r"(?m)^(?:async )?def %s\(" % re.escape(func), f.read()) is not None


def check(root=ROOT):
    registry = os.path.join(root, "tools", "claims_registry.json")
    if not os.path.isfile(registry):
        raise CannotJudge("no %s" % os.path.relpath(registry, root))
    with open(registry, encoding="utf-8") as f:
        reg = json.load(f)
    texts = {}
    for d in DOCS:
        p = os.path.join(root, d)
        if not os.path.isfile(p):
            raise CannotJudge("no %s" % d)
        with open(p, encoding="utf-8") as f:
            texts[d] = norm(scoped(d, f.read()))
    problems, n_tests, ids = [], 0, set()
    covered = {d: [] for d in DOCS}
    for c in reg.get("claims", []):
        cid, doc, txt = c.get("id"), c.get("doc"), norm(c.get("text", ""))
        if not cid or cid in ids:
            problems.append("missing or duplicate claim id %r" % cid)
        ids.add(cid)
        if doc not in texts:
            problems.append("%s: unknown document %r" % (cid, doc))
            continue
        pos = texts[doc].find(txt) if txt else -1
        if pos < 0:
            problems.append("%s: text not found in %s: %r" % (cid, doc, txt[:100]))
            continue
        covered[doc].append((pos, pos + len(txt)))
        tests = c.get("tests") or []
        if not tests:
            problems.append("%s: names no test" % cid)
        for t in tests:
            n_tests += 1
            if not test_exists(t):
                problems.append("%s: test does not exist: %s" % (cid, t))
    n_abs = 0
    for d in DOCS:
        n = texts[d]
        span = guarantee_span(d, n)

        def registered(a, b):
            return any(ca <= a + 2 and b - 2 <= cb for ca, cb in covered[d]) or any(
                ca < b and a < cb and (cb - ca) * 2 >= (b - a) for ca, cb in covered[d])

        for a, b in sentences(n, 0, len(n)):
            sent = n[a:b]
            inside = bool(span) and span[0] <= a < span[1]
            abs_hits = list(ABS.finditer(sent))
            n_abs += len(abs_hits)
            if abs_hits and not inside:
                # rc12 rule: an absolute word outside the guarantees section fails -- unless the sentence is itself a
                # registered claim (rc13: a registered claim may live anywhere, with its test)
                hits = [a + m.start() for m in abs_hits]
                if not all(any(ca <= h < cb for ca, cb in covered[d]) for h in hits):
                    problems.append("%s: absolute word %r outside the guarantees section: ...%s..."
                                    % (d, abs_hits[0].group(0), sent[:160]))
                continue
            if abs_hits and inside:
                hits = [a + m.start() for m in abs_hits]
                if not all(any(ca <= h < cb for ca, cb in covered[d]) for h in hits):
                    problems.append("%s: guarantees sentence with an absolute word is not registered: %r"
                                    % (d, sent[:160]))
                continue
            # rc13: an egress claim anywhere, and inside the guarantees ANY sentence with an egress verb and subject
            claim = egress_claim(sent) or (inside and EGRESS_V.search(sent) and EGRESS_S.search(sent))
            if claim and not registered(a, b):
                problems.append("%s: %s is not registered: %r"
                                % (d, "guarantees sentence" if inside else "egress claim", sent[:160]))
    return problems, len(ids), n_tests, n_abs


def self_test() -> int:
    def run(mutate):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "tools"))
            for rel in DOCS + (os.path.join("tools", "claims_registry.json"),):
                shutil.copyfile(os.path.join(ROOT, rel), os.path.join(tmp, rel))
            mutate(tmp)
            return check(tmp)[0]

    def edit(rel, fn):
        def m(tmp):
            p = os.path.join(tmp, rel)
            with open(p, encoding="utf-8") as f:
                s = f.read()
            s2 = fn(s)
            assert s2 != s, "planted mutation did not apply: " + rel
            with open(p, "w", encoding="utf-8") as f:
                f.write(s2)
        return m

    with open(REGISTRY, encoding="utf-8") as f:
        first = json.load(f)["claims"][0]

    def reword(s):
        # the claim's opening words (one source line), with a word inserted -- the claim text no longer matches
        words = first["text"].split()[:4]
        head = " ".join(words)
        assert head in s, "claim head not on one line: %r" % head
        return s.replace(head, " ".join(words[:2] + ["(reworded)"] + words[2:]), 1)

    def bad_test(s):
        reg = json.loads(s)
        reg["claims"][0]["tests"] = ["harness/router/tests/no_such_file.py::test_nothing"]
        return json.dumps(reg)

    cases = [
        ("absolute outside", edit("SECURITY.md", lambda s: s + "\nThe router always does the right thing.\n"), True),
        ("reworded claim", edit(first["doc"], reword), True),
        ("missing test", edit(os.path.join("tools", "claims_registry.json"), bad_test), True),
        ("unregistered guarantee", edit("RELEASE-NOTES-v1.1.md", lambda s: s.replace(
            "**The failure it addresses.**", "Nothing is always kept. **The failure it addresses.**", 1)), True),
        # rc13 (review A, docs 2): the four plants the rc12 check let through
        ("absolute at README top", edit("README.md", lambda s: s.replace(
            "\n", "\n\nNothing you send ever leaves, and every request is safe.\n", 1)), True),
        ("plain guarantee sentence", edit("RELEASE-NOTES-v1.1.md", lambda s: s.replace(
            "**The failure it addresses.**", "A held request does not leave the machine. **The failure it addresses.**",
            1)), True),
        ("claim with no absolute word", edit("README.md", lambda s: s.replace(
            "## Why this exists", "All private requests stay local, guaranteed.\n\n## Why this exists", 1)), True),
        ("egress claim in SECURITY", edit("SECURITY.md", lambda s: s + "\nNo credential leaves on any route.\n"), True),
        ("unmodified copy", lambda tmp: None, False),
    ]
    ok = True
    for name, mutate, must_fail in cases:
        try:
            problems = run(mutate)
        except (CannotJudge, AssertionError) as e:
            print("  self-test %s: could not run (%s)" % (name, e))
            ok = False
            continue
        fired = bool(problems)
        good = fired == must_fail
        ok &= good
        print("  self-test %-22s %s (%d problem(s))" % (name, "ok" if good else "WRONG", len(problems)))
    print("CLAIMS SELF-TEST: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        return self_test()
    try:
        problems, n_claims, n_tests, n_abs = check()
    except (CannotJudge, OSError, ValueError) as e:
        print("CLAIMS: CANNOT JUDGE -- %s" % e)
        return 2
    if problems:
        for p in problems:
            print("  " + p)
        print("CLAIMS: FAIL -- %d problem(s)" % len(problems))
        return 1
    print("CLAIMS: PASS -- %d registered claims, %d tests, %d absolute words, all inside registered guarantees"
          % (n_claims, n_tests, n_abs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
