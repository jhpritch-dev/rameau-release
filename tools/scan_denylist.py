#!/usr/bin/env python3
# Copyright 2026 The RAMEAU Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Deny-list gate: fail if any maintainer-listed private identifier appears in the tree,
in any blob reachable from the given revisions, or in any of their commit messages.

WHY THE LIST IS NOT IN THIS REPOSITORY. The identifiers this gate exists to keep out
(a maintainer's own addresses, hostnames, account names, paths) cannot be committed here
in order to check for them -- that would publish them. So the list lives OUTSIDE the
repository and this script only knows how to read one:

    --denylist PATH            explicit
    $RAMEAU_DENYLIST           environment
    git config rameau.denylist repository-local config (never committed)

If none of the three names a list, the gate prints SKIP and exits 0: a contributor without
the maintainer's list cannot run it, and that is expected. If one IS named and cannot be
read, or is empty, the gate FAILS -- a configured gate that silently disables itself is
worse than none.

WHY `rameau-scan: allow` IS NOT HONOURED HERE. tools/scan_private_literals.py lets a line
opt out with that marker so test fixtures can carry private-SHAPED values. That opt-out is
exactly how a maintainer's REAL addresses reached a pull request once (review finding B1,
v1.1): they were marked "test fixture" and the shape scanner waved them through. This gate
answers a different question -- not "does this look private" but "is this one of OUR
private values" -- and no marker can make that answer acceptable.

List format: one entry per line; '#' comment lines and blank lines ignored; a plain line is
a case-insensitive literal; a line starting 're:' is a Python regular expression, applied AS
WRITTEN -- case-SENSITIVE unless it carries its own (?i) flag (v1.1-rc3, review 2). A line
prefixed 'warn:' (before any 're:') is a WARN entry: counted over the working tree and
reported, never failing -- for names an earlier release already published, which history
can no longer be made clean of. WARN entries are not applied to --history.

Output never prints the matched VALUE, only where it was found and which list entry (by
number) matched, so the gate's own log does not republish what it caught.

Usage:
    scan_denylist.py [--denylist PATH] [--tree] [--history REV ...] [--root DIR]
      --tree            scan the working tree (tracked + untracked-not-ignored files)
      --history REV...  scan every blob and commit message reachable from REV...
                        (e.g. HEAD, or origin/main..HEAD); default if nothing given: --tree
      --exclude-remotes with --history: only objects no remote-tracking ref already has
Exit: 0 PASS or SKIP, 1 FAIL (hits), 2 CANNOT JUDGE (list unreadable, git failed).
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

CAP = 8 * 1024 * 1024


def git(root, *args, binary=False):
    p = subprocess.run(["git", "-C", root, *args], capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args[:2]), p.stderr.decode("utf-8", "replace").strip()))
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def find_list(root, explicit):
    if explicit:
        return explicit, "--denylist"
    env = os.environ.get("RAMEAU_DENYLIST", "").strip()
    if env:
        return env, "RAMEAU_DENYLIST"
    try:
        cfg = git(root, "config", "--get", "rameau.denylist").strip()
    except RuntimeError:
        cfg = ""
    if cfg:
        return cfg, "git config rameau.denylist"
    return None, None


def load(path):
    pats = []
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            warn = line.startswith("warn:")
            if warn:
                line = line[5:]
            if line.startswith("re:"):
                rx = re.compile(line[3:])
            else:
                rx = re.compile(re.escape(line.strip()), re.IGNORECASE)
            pats.append((n, rx, warn))
    return pats


def scan_text(text, pats):
    hits = []
    for ln, line in enumerate(text.splitlines(), 1):
        for n, rx in pats:
            if rx.search(line):
                hits.append((ln, n))
    return hits


def decode(data):
    if b"\0" in data[:8192] or len(data) > CAP:
        return None
    return data.decode("utf-8", "replace")


def scan_tree(root, pats):
    out = []
    files = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    for rel in files:
        if not rel:
            continue
        full = os.path.join(root, rel)
        if not os.path.isfile(full):
            continue
        with open(full, "rb") as fh:
            text = decode(fh.read(CAP + 1))
        if text is None:
            continue
        out += [("tree", rel, ln, n) for ln, n in scan_text(text, pats)]
    return out


def scan_history(root, revs, pats):
    out = []
    seen = set()
    objs = git(root, "rev-list", "--objects", *revs).splitlines()
    for row in objs:
        sha, _, path = row.partition(" ")
        if not path or sha in seen:
            continue
        seen.add(sha)
        if git(root, "cat-file", "-t", sha).strip() != "blob":
            continue
        text = decode(git(root, "cat-file", "blob", sha, binary=True))
        if text is None:
            continue
        out += [("blob " + sha[:10], path, ln, n) for ln, n in scan_text(text, pats)]
    for sha in git(root, "rev-list", *revs).split():
        msg = git(root, "log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", sha)
        # author/committer identity lines are reported separately: they are metadata the
        # maintainer chose, not content, but a hit there is still worth seeing.
        out += [("commit " + sha[:10], "(message/identity)", ln, n) for ln, n in scan_text(msg, pats)]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--denylist")
    ap.add_argument("--root", default=".")
    ap.add_argument("--tree", action="store_true")
    ap.add_argument("--history", nargs="+", metavar="REV")
    ap.add_argument("--exclude-remotes", action="store_true",
                    help="with --history: skip objects already reachable from any remote-tracking ref"
                         " (what a pre-push hook wants: only what this push would send)")
    ap.add_argument("--skip-identity", action="store_true",
                    help="ignore hits on commit author/committer name+email lines")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    path, src = find_list(root, a.denylist)
    if not path:
        print("DENYLIST: SKIP -- no deny-list configured (maintainer-only gate; see header)")
        return 0
    try:
        pats = load(path)
    except OSError as e:
        print("DENYLIST: CANNOT JUDGE -- list named by %s is unreadable (%s)" % (src, e.__class__.__name__))
        return 2
    if not pats:
        print("DENYLIST: CANNOT JUDGE -- list named by %s has no entries" % src)
        return 2
    block = [(n, rx) for n, rx, w in pats if not w]
    warn = [(n, rx) for n, rx, w in pats if w]
    try:
        hits = []
        warns = []
        if a.tree or not a.history:
            hits += scan_tree(root, block)
            warns += scan_tree(root, warn)
        if a.history:
            revs = list(a.history) + (["--not", "--remotes"] if a.exclude_remotes else [])
            h = scan_history(root, revs, block)
            if a.skip_identity:
                h = [x for x in h if not (x[1] == "(message/identity)" and x[2] <= 4)]
            hits += h
    except RuntimeError as e:
        print("DENYLIST: CANNOT JUDGE -- %s" % e)
        return 2
    for where, rel, ln, n in hits:
        print("HIT %s %s:%d  (deny-list entry on line %d)" % (where, rel, ln, n))
    if warns:
        per = {}
        for _, _, _, n in warns:
            per[n] = per.get(n, 0) + 1
        print("WARN (tree, not failing): " + ", ".join("entry L%d x%d" % kv for kv in sorted(per.items())))
    print("DENYLIST: %s -- %d blocking + %d warn entries, %d hit(s), %d warn(s)"
          % ("FAIL" if hits else "PASS", len(block), len(warn), len(hits), len(warns)))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
