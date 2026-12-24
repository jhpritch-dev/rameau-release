# SPDX-License-Identifier: Apache-2.0
"""v1.2: the home-path rule redacts a real home directory, not a repository directory that happens
to be called users/ or home/. A real root is /home/<name>, /Users/<name> or C:\\Users\\<name>, at
the start of the text or after whitespace, a quote or '='.
"""
import pathlib
import re

import pytest

SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[1] / ".github" / "scripts" / "ai_review.py"
_SRC = SCRIPT_PATH.read_text(encoding="utf-8")
_ns = {"re": re}
exec(compile(_SRC[_SRC.index("_ASSIGNED = ") if "_ASSIGNED = " in _SRC else _SRC.index("_SCRUB = ["):
                  _SRC.index("_SCRUB_ON =")], "ai_review_scrub", "exec"), _ns)
scrub = _ns["_scrub"]

NAME = "real" + "person"


def _clean(line):
    return scrub(line)[0]


REPO_DIRS = [
    "from app/users/serializers import X",
    "path = 'src/home/views.py'",
    "see api/v1/users/list for the route",
    "include(\"accounts/users/urls\")",
    "open('./" + "ho" + "me/page.html')",
    "web/Users/profile.py",
]


@pytest.mark.parametrize("line", REPO_DIRS)
def test_repo_directory_named_users_or_home_survives(line):
    assert "<REDACTED" not in _clean(line)
    assert _clean(line) == line


REAL = [
    "/home/%s/work" % NAME,
    "cwd=/home/%s/work" % NAME,
    "p = '/Users/%s/proj'" % NAME,
    'p = "C:\\Users\\%s\\proj"' % NAME,
    "see C:/Users/%s/proj" % NAME,
]


@pytest.mark.parametrize("line", REAL)
def test_control_real_home_path_is_still_redacted(line):
    out = _clean(line)
    assert NAME not in out
    assert "<REDACTED:home-path>" in out
