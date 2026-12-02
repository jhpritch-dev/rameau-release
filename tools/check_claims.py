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

SCOPE: README.md from "### Keeping private requests local" to the next `### ` heading; RELEASE-NOTES-v1.1.md and
SECURITY.md whole. Whitespace is normalised; markdown emphasis is kept.

One verdict line: `CLAIMS: PASS -- ...` (exit 0), `CLAIMS: FAIL -- N problem(s)` (exit 1) or
`CLAIMS: CANNOT JUDGE -- ...` (exit 2: a document, a section anchor or the registry is missing).

`--self-test` proves the check can fail before its PASS is believed: on a copy of the three documents and the
registry it plants (1) an absolute word outside the guarantees section, (2) a registered claim reworded in its
document, (3) a claim naming a test that does not exist, (4) an unregistered absolute sentence inside a guarantees
section -- each must FAIL -- and (5) the unmodified copy must PASS.
"""
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, "tools", "claims_registry.json")
ABS = re.compile(r"(?i)\b(?:never|every|always|whatever|any path|all paths)\b")
DOCS = ("README.md", "RELEASE-NOTES-v1.1.md", "SECURITY.md")
GUARANTEES = {
    "README.md": ("#### What is guaranteed, and what is detection", " #### "),
    "RELEASE-NOTES-v1.1.md": ("**What is guaranteed, and what is detection.**", "**The failure it addresses.**"),
}


class CannotJudge(Exception):
    pass


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def scoped(doc: str, text: str) -> str:
    if doc == "README.md":
        a = text.find("### Keeping private requests local")
        if a < 0:
            raise CannotJudge("README.md: no '### Keeping private requests local'")
        b = text.find("\n### ", a + 10)
        return text[a:b if b > 0 else len(text)]
    return text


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
    for m in re.finditer(r"(?<=[.;:])\s+(?=[A-Z*`(]|\d+\. |- )|\s(?=- \*\*|\d+\. \*\*)", n[a:b]):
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
        for m in ABS.finditer(n):
            n_abs += 1
            ctx = n[max(0, m.start() - 70): m.end() + 50]
            if not span or not (span[0] <= m.start() < span[1]):
                problems.append("%s: absolute word %r outside the guarantees section: ...%s..." % (d, m.group(0), ctx))
        if span:
            for a, b in sentences(n, *span):
                if not ABS.search(n[a:b]):
                    continue
                hits = [m.start() for m in ABS.finditer(n, a, b)]
                if not all(any(ca <= h < cb for ca, cb in covered[d]) for h in hits):
                    problems.append("%s: guarantees sentence with an absolute word is not registered: %r"
                                    % (d, n[a:b][:160]))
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
