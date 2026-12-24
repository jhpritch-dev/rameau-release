# SPDX-License-Identifier: Apache-2.0
"""v1.2 rc3: three scrubber shapes from the final review. A password-only URL (no user part), a secret that merely
starts with my_/your_, and a home path at the start of an added or removed diff line passed through in rc2.
Controls: a real placeholder and a repo directory named home/ are left alone.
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


def _clean(line):
    return scrub("+" + line + "\n")[0]


PW = "s3cr" + "3tP4" + "ss9"
NAME = "ali" + "ce"


def _clean(line):
    return scrub(line + "\n")[0]


def test_password_only_url_is_redacted():
    out = _clean("+REDIS_URL = \"redis://:" + PW + "@cache:6379/0\"")
    assert PW not in out, out


def test_secret_that_starts_with_my_is_redacted():
    out = _clean("+DB_PASSWORD = \"my_prod_db_pw_" + "98472" + "\"")
    assert "98472" not in out, out


def test_home_path_at_diff_line_start_is_redacted():
    for prefix in ("+", "-"):
        out = _clean(prefix + "/home/" + NAME + "/.ssh/config")
        assert NAME not in out, out


def test_control_real_placeholder_is_kept():
    out = _clean("+API_KEY = \"your_api_key_here\"")
    assert "your_api_key_here" in out, out


def test_control_repo_dir_named_home_is_kept():
    out = _clean("+from app.home import views  # src/home/" + NAME + ".py")
    assert "src/home/" + NAME in out, out
