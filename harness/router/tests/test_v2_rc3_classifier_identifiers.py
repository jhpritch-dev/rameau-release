# SPDX-License-Identifier: Apache-2.0
"""v1.2 rc3: the multi-step patterns do not fire inside identifiers or before a word that only starts with a digit,
in BOTH trees. "step 2fa", "part 3d", "file_1.txt" and "test_2.py" scored as multi-step in rc2, contradicting the
release notes' "whole words and list items". Controls: real step language and list items still fire.
"""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
TREES = {"harness": ROOT / "harness" / "router", "image": ROOT / "services" / "router"}

SNIPPET = r'''
import sys, json
if sys.argv[3]:
    sys.path.insert(0, sys.argv[3])
sys.path.insert(0, sys.argv[1])
import classifier
out = {}
for p in json.loads(sys.argv[2]):
    r = classifier.classify(p)
    out[p] = "multi-step language detected" in (r.reasoning or "")
print(json.dumps(out))
'''


def _fires(tree, prompts):
    r = subprocess.run([sys.executable, "-I", "-c", SNIPPET, str(TREES[tree]), json.dumps(prompts),
                        str(ROOT) if tree == "harness" else ""],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])



NO_FIRE = [
    "What is in file_1.txt?",
    "Why did test_2.py fail?",
    "How do I export a part 3d mesh?",
    "Fix step 2fa login",
]
STILL_FIRE = [
    "step 2 is to write the file",
    "this is part 3 of the plan",
    "_1. parse the file",
    "1. parse the file\n2. write it",
]


@pytest.mark.parametrize("tree", sorted(TREES))
def test_identifiers_and_digit_prefixed_words_are_not_steps(tree):
    got = _fires(tree, NO_FIRE)
    assert not any(got.values()), got


@pytest.mark.parametrize("tree", sorted(TREES))
def test_control_whole_numbers_and_list_items_still_fire(tree):
    got = _fires(tree, STILL_FIRE)
    assert all(got.values()), got
