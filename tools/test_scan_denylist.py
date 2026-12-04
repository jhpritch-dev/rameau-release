# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/scan_denylist.py, the maintainer-only deny-list gate.

Every value here is invented (TEST-NET-3 addresses, made-up host and user names). The point of
the gate is that the REAL list never enters this repository, and that includes its tests.

Each verdict has a control that must come out the other way: a clean repo PASSes, a planted
value FAILs, from the tree, from history only, and from a commit message; a `rameau-scan: allow`
marker does NOT exempt a line; no list configured SKIPs; a configured-but-unreadable or empty
list CANNOT JUDGE; a warn entry reports without failing; and the matched value is never printed.
"""
import os
import pathlib
import subprocess
import sys

import pytest

TOOL = pathlib.Path(__file__).resolve().parent / "scan_denylist.py"
HOST = "zebra-host-7"
ADDR = "203.0.113.77"
USER = "qqfixtureuser"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


def run(repo, *args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != "RAMEAU_DENYLIST"}
    env.update(env_extra or {})
    p = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--root", str(repo), *args],
                       capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout + p.stderr


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    (r / "a.txt").write_text("nothing private here\n")
    git(r, "add", "a.txt")
    git(r, "commit", "-q", "-m", "first")
    return r


@pytest.fixture
def dl(tmp_path):
    p = tmp_path / "denylist.txt"
    p.write_text("# comment\n\n%s\nre:(?<![\\d.])203\\.0\\.113\\.77(?!\\d)\nwarn:%s\n" % (HOST, USER))
    return p


def test_clean_repo_passes(repo, dl):
    rc, out = run(repo, "--denylist", str(dl), "--tree", "--history", "HEAD")
    assert rc == 0 and "DENYLIST: PASS" in out, out


def test_tree_hit_fails_even_with_an_allow_marker(repo, dl):
    (repo / "b.py").write_text("x = '%s'  # rameau-scan: allow -- test fixture\n" % ADDR)
    rc, out = run(repo, "--denylist", str(dl), "--tree")
    assert rc == 1 and "HIT tree b.py:1" in out and "DENYLIST: FAIL" in out, out


def test_history_only_hit_fails(repo, dl):
    (repo / "c.txt").write_text("ssh %s\n" % HOST)
    git(repo, "add", "c.txt")
    git(repo, "commit", "-q", "-m", "add")
    (repo / "c.txt").write_text("removed\n")
    git(repo, "commit", "-q", "-am", "remove")
    rc, out = run(repo, "--denylist", str(dl), "--tree")
    assert rc == 0, out                                     # the tree alone is clean...
    rc, out = run(repo, "--denylist", str(dl), "--history", "HEAD")
    assert rc == 1 and "c.txt:1" in out, out               # ...history is not


def test_commit_message_hit_fails(repo, dl):
    git(repo, "commit", "-q", "--allow-empty", "-m", "deployed to " + HOST)
    rc, out = run(repo, "--denylist", str(dl), "--history", "HEAD")
    assert rc == 1 and "(message/identity)" in out, out


def test_range_limits_history(repo, dl):
    git(repo, "commit", "-q", "--allow-empty", "-m", "deployed to " + HOST)
    git(repo, "tag", "base")
    git(repo, "commit", "-q", "--allow-empty", "-m", "clean")
    rc, out = run(repo, "--denylist", str(dl), "--history", "base..HEAD")
    assert rc == 0, out


def test_value_is_never_printed(repo, dl):
    (repo / "b.txt").write_text("%s %s\n" % (HOST, ADDR))
    rc, out = run(repo, "--denylist", str(dl), "--tree")
    assert rc == 1 and HOST not in out and ADDR not in out, out


def test_warn_entry_reports_but_does_not_fail(repo, dl):
    (repo / "w.txt").write_text("owner %s\n" % USER)
    rc, out = run(repo, "--denylist", str(dl), "--tree")
    assert rc == 0 and "WARN" in out and "1 warn(s)" in out, out


def test_literals_are_case_insensitive(repo, dl):
    (repo / "u.txt").write_text(HOST.upper() + "\n")
    rc, out = run(repo, "--denylist", str(dl), "--tree")
    assert rc == 1, out


def test_no_list_configured_skips(repo):
    rc, out = run(repo, "--tree")
    assert rc == 0 and "DENYLIST: SKIP" in out, out


def test_env_and_git_config_are_honoured(repo, dl):
    (repo / "b.txt").write_text(HOST + "\n")
    rc, out = run(repo, "--tree", env_extra={"RAMEAU_DENYLIST": str(dl)})
    assert rc == 1, out
    git(repo, "config", "rameau.denylist", str(dl))
    rc, out = run(repo, "--tree")
    assert rc == 1, out


def test_configured_but_unreadable_cannot_judge(repo, tmp_path):
    rc, out = run(repo, "--denylist", str(tmp_path / "missing.txt"), "--tree")
    assert rc == 2 and "CANNOT JUDGE" in out, out


def test_configured_but_empty_cannot_judge(repo, tmp_path):
    p = tmp_path / "empty.txt"
    p.write_text("# only comments\n\n")
    rc, out = run(repo, "--denylist", str(p), "--tree")
    assert rc == 2 and "CANNOT JUDGE" in out, out


def test_this_file_and_the_tool_carry_no_real_list():
    # the tool must never embed the values it defends; this file uses invented ones only
    src = TOOL.read_text(encoding="utf-8")
    assert "release-denylist" not in src.split('"""')[0]
