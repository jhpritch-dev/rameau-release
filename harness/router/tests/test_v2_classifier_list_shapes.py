# SPDX-License-Identifier: Apache-2.0
"""v1.2: numbered lists written without a space after the dot, in bold, or in parentheses still
score as multi-step, in BOTH trees, while version numbers still do not.

v1.1 matched "1.", "2.", "3." anywhere; the first v1.2 pattern required whitespace after the dot
and so stopped matching "**1.** parse", "(1.) parse" and "1.parse". Each tree's classifier is
imported in a subprocess whose sys.path is that tree alone. Each defect case has a CONTROL
that must stay silent.
"""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
TREES = {"harness": ROOT / "harness" / "router", "image": ROOT / "services" / "router"}

LISTS = [
    "Plan:\n**1.** parse the file\n**2.** write it",
    "Steps:\n(1.) parse (2.) write",
    "Please do this:\n1.parse\n2.write",
    "1.parse the file 2.write 3.test",
    "[1.] parse the file",
]
NO_FIRE = [
    "upgrade from python 3.12 to 3.13",
    "speak HTTP/1.1 to the proxy",
    "scale it by 1.5",
    "pin version 2.10 of the library",
    "set the price to $1.99",
]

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


@pytest.mark.parametrize("tree", sorted(TREES))
def test_bold_parenthesised_and_unspaced_lists_score_as_steps(tree):
    got = _fires(tree, LISTS)
    assert all(got.values()), got


@pytest.mark.parametrize("tree", sorted(TREES))
def test_control_version_numbers_and_decimals_still_do_not(tree):
    got = _fires(tree, NO_FIRE)
    assert not any(got.values()), got
