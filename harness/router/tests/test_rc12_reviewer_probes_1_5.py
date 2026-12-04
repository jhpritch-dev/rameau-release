# SPDX-License-Identifier: Apache-2.0
"""v1.1.0-rc12: reviewers 1-5's own probes, frozen as fixtures (design 3.3, "regression set").

Reviews 6-10 were already frozen into tests as their corpora (test_rc7_review6_fixes.py ... test_rc11_review10_fixes.py).
Reviews 1-5 were fixed finding by finding (test_privacy_filter_rc2.py, test_rc3_review2_fixes.py,
test_rc4_review3_fixes.py, test_rc5_review4_fixes.py, test_rc5_reviewer_probes.py, test_rc6_review5_fixes.py), but the
reviewers' own scripts were not kept. rc12 recovered them from the review transcripts and keeps them VERBATIM in
reviewer_probes/ -- two kinds of edit only, both visible in the diff: a `# rameau-scan: allow ...` comment on the lines
that carry a synthetic private address or home path (the probes test that the filter holds those), and, in
r4_mask_probe.py, four endpoint-environment lines removed (they hit the maintainer deny-list; the suite's .env.example
supplies the endpoints). Probes run through reviewer_probes/_launcher.py, which for review 2's and review 3's filter
probes defines two module names that rc4 removed (see its docstring). See reviewer_probes/README.md.

Each probe runs in a subprocess against this tree. Its output, normalised (the tree's path, object addresses and
timings removed), must equal reviewer_probes/expected/<probe>__<variant>.txt, recorded on rc12. A change in what any
probe prints -- a case that starts or stops holding, a mask that changes -- fails here until the expected file is
re-recorded in the same commit, where the diff shows exactly what moved. The pytest-shaped probes (`*_zz_*.py`) are run
with pytest and compared as a sorted list of `outcome nodeid`.

Not frozen (they test the repository's mechanics, not the filter): r1's diff-line extractor, r2's socket guard, r4's
suite runner, added-lines secret scan and vacuous-assert scan, r5's repository leak scan.

Re-record:  python harness/router/tests/test_rc12_reviewer_probes_1_5.py --write
Run on another tree (the probes from this one):  ... --root <tree> --out <dir>
"""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PROBES = os.path.join(HERE, "reviewer_probes")
EXPECTED = os.path.join(PROBES, "expected")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# (probe, variant, argv -- {root} {harness} {services} -- , cwd: "harness" or None[, shim tree for _launcher.py])
STANDALONE = [
    ("r2_pf_probe.py", "harness", [], "harness", "{harness}"),
    ("r3_filter_probe.py", "harness", ["{root}", "harness"], None, "{harness}"),
    ("r3_filter_probe.py", "image", ["{root}", "image"], None, "{services}"),
    ("r3_filter_probe2.py", "harness", ["{root}", "harness/router"], None),
    ("r3_filter_probe2.py", "image", ["{root}", "services/router"], None),
    ("r4_pf_probe.py", "harness", ["{harness}"], None),
    ("r4_pf_probe.py", "image", ["{services}"], None),
    ("r4_mask_probe.py", "harness", ["{root}"], None),
    ("r4_dup_header.py", "harness", ["{harness}"], None),
    ("r4_pf_probe2.py", "harness", ["{harness}"], None),
    ("r5_probe_filter.py", "harness", ["{harness}"], None),
    ("r5_probe_filter.py", "image", ["{services}"], None),
    ("r5_probe_leak.py", "harness", ["{harness}"], None),
    ("r5_probe_fp.py", "harness", ["{harness}"], None),
    ("r5_probe_fp.py", "image", ["{services}"], None),
]
PYTEST_PROBES = ["r1_zz_review_probe.py", "r1_zz_review_probe2.py", "r2_zz_review_probes.py",
                 "r3_zz_review_probes.py", "r4_zz_reviewer_probes.py", "r5_zz_review5_probe.py"]


def _env(root):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("BIFROST_PRIVACY_TERMS", None)
    tests = os.path.join(root, "harness", "router", "tests")
    env["PYTHONPATH"] = os.pathsep.join([root, os.path.join(root, "harness", "router"), tests])
    return env


def normalise(text, root):
    for r in {root, root.replace("\\", "/"), root.replace("/", "\\"), PROBES, PROBES.replace("\\", "/")}:
        text = text.replace(r, "<ROOT>")
    text = re.sub(r"0x[0-9a-fA-F]{6,}", "0x?", text)
    text = re.sub(r"\b\d+\.\d+s\b", "?s", text)
    text = re.sub(r"\b\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:[,.]\d+)?", "<time>", text)
    text = re.sub(r"rameau-test-telemetry-\w+", "rameau-test-telemetry-?", text)
    text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip() + "\n"
    # the secret scan reads `curl -u user:pass` in the echoed input as a credential; the verdict beside it is kept
    text = re.sub(r"(\bcurl\s+-u\s+)\S+:\S+", r"\1<user:pass>", text)
    return _redact_private_literals(text)


def _redact_private_literals(text):
    """The probes echo their inputs, and those include synthetic private addresses and home paths. The expected files
    are tracked, so each span the repository's own private-literal scanner flags is replaced by its rule name -- in
    the recorded file and in every new run alike, so the comparison still sees every verdict."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_rameau_scan", os.path.join(REPO, "tools", "scan_private_literals.py"))
    scan = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scan)
    lines = text.split("\n")
    findings, _ = scan.scan_text("probe-output", text, None)
    for f in sorted(findings, key=lambda f: (f["line"], -f["col"])):
        i, c = f["line"] - 1, f["col"] - 1
        lines[i] = lines[i][:c] + "<%s>" % f["rule"] + lines[i][c + f["length"]:]
    out = "\n".join(lines)
    left, _ = scan.scan_text("probe-output", out, None)
    assert not left, "private literal left after redaction: %r" % [(f["rule"], f["line"]) for f in left]
    return out


def run_standalone(probe, argv, cwd, root, shim="-"):
    fill = {"root": root, "harness": os.path.join(root, "harness", "router"),
            "services": os.path.join(root, "services", "router")}
    args = [a.format(**fill) for a in argv]
    r = subprocess.run([sys.executable, "-B", os.path.join(PROBES, "_launcher.py"), shim.format(**fill),
                        os.path.join(PROBES, probe)] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600, env=_env(root),
                       cwd=fill["harness"] if cwd == "harness" else root)
    return normalise("exit=%d\n%s\n--- stderr (last line) ---\n%s" % (
        r.returncode, r.stdout, (r.stderr.strip().splitlines() or [""])[-1]), root)


def run_pytest_probe(probe, root):
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-rA", "--tb=no", "-p", "no:cacheprovider",
                        "--rootdir", root, os.path.join(PROBES, probe)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=900, env=_env(root), cwd=root)
    rows = sorted(line.strip() for line in r.stdout.splitlines()
                  if re.match(r"(PASSED|FAILED|ERROR|XFAIL|XPASS|SKIPPED) ", line.strip()))
    rows = [re.sub(r" - .*$", "", x) for x in rows]          # drop the failure message (it carries values)
    rows = sorted(re.sub(r"^(\w+) \S*?([^/\\:]*\.py)?::", lambda m: "%s %s::" % (m.group(1), probe), x)
                  for x in rows)                              # the node id's path depends on the rootdir
    return normalise("\n".join(rows) or ("NO RESULTS; exit=%d\n%s" % (r.returncode, r.stdout[-2000:])), root)


def _cases():
    for probe, variant, argv, cwd, *shim in STANDALONE:
        yield "%s__%s" % (probe[:-3], variant), (
            lambda root, p=probe, a=argv, c=cwd, s=(shim or ["-"])[0]: run_standalone(p, a, c, root, s))
    for probe in PYTEST_PROBES:
        yield "%s__pytest" % probe[:-3], (lambda root, p=probe: run_pytest_probe(p, root))


CASES = dict(_cases())


def test_endpoints_come_from_the_env_file():
    # r4_mask_probe.py lost its own endpoint lines in the freeze; the suite's .env.example must supply them.
    assert any(k.startswith("RAMEAU_") and k.endswith("_URL") for k in os.environ), "source .env.example first"


def test_every_probe_file_is_run_and_has_an_expected_output():
    on_disk = {f for f in os.listdir(PROBES) if f.endswith(".py") and not f.startswith("_")}
    used = {p for p, *_ in STANDALONE} | set(PYTEST_PROBES)
    assert on_disk == used, (on_disk - used, used - on_disk)
    have = {f[:-4] for f in os.listdir(EXPECTED) if f.endswith(".txt")}
    assert have == set(CASES), (have - set(CASES), set(CASES) - have)


@pytest.mark.parametrize("case", sorted(CASES))
def test_reviewer_probe_output_is_unchanged(case):
    got = CASES[case](REPO)
    with open(os.path.join(EXPECTED, case + ".txt"), encoding="utf-8") as f:
        want = f.read()
    assert got == want, "%s: the probe's output changed -- re-record with --write and review the diff" % case


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="re-record expected/ from this tree")
    ap.add_argument("--root", default=REPO, help="the tree to run the probes against")
    ap.add_argument("--out", help="write outputs here instead of expected/")
    a = ap.parse_args()
    out = a.out or (EXPECTED if a.write else None)
    if not out:
        ap.error("--write or --out")
    os.makedirs(out, exist_ok=True)
    for case in sorted(CASES):
        text = CASES[case](os.path.abspath(a.root))
        with open(os.path.join(out, case + ".txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(case, text.splitlines()[0][:80] if text.strip() else "(empty)")
