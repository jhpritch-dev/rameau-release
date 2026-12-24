# SPDX-License-Identifier: Apache-2.0
"""v1.2: the release notes do not claim more than the repository does.

The CI review script writes a failure marker when the model gives no usable answer. The notes
may say the check goes red only if a workflow in this repository actually consumes that marker.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
MARKER = "ai_review_failed"


def _workflows():
    d = ROOT / ".github" / "workflows"
    return [p for p in sorted(d.glob("*.y*ml"))] if d.is_dir() else []


def test_notes_do_not_say_the_check_turns_red_unless_a_workflow_reads_the_marker():
    consumed = any(MARKER in p.read_text(encoding="utf-8", errors="replace") for p in _workflows())
    notes = " ".join((ROOT / "RELEASE-NOTES-v1.2.md").read_text(encoding="utf-8").split())
    if not consumed:
        assert "turns the check red" not in notes
        assert "failure marker" in notes, "the notes should still describe the marker"
