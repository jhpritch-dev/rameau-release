# SPDX-License-Identifier: Apache-2.0
"""v1.2: the multi-step indicators match whole words and list items only, in BOTH trees.

Before v1.2 "then" fired inside "authentication", "stage" inside "backstage", and "1."/"3."
inside "HTTP/1.1" or "3.12", so a one-line question could score as COMPLEX. Each tree's
classifier is imported in a subprocess whose sys.path is that tree alone, so the module under
test is the one that tree ships. Each defect case has a CONTROL that must still fire.
"""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
TREES = {"harness": ROOT / "harness" / "router", "image": ROOT / "services" / "router"}

NO_FIRE = [
    "fix the authentication header",
    "the backstage pass is staged",
    "upgrade from python 3.12 to 3.13",
    "speak HTTP/1.1 to the proxy",
    "scale it by 1.5",
]
FIRES = [
    "first parse the file, then write the summary",
    "1. parse the file 2. write the summary",
    "do it in two phases",
    "step 2 is the hard part",
]

SNIPPET = r'''
import sys, json
if sys.argv[3]:
    sys.path.insert(0, sys.argv[3])  # the repo root, for harness's shared.resolver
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
def test_substrings_and_version_numbers_are_not_steps(tree):
    got = _fires(tree, NO_FIRE)
    assert not any(got.values()), got


@pytest.mark.parametrize("tree", sorted(TREES))
def test_control_real_steps_still_fire(tree):
    got = _fires(tree, FIRES)
    assert all(got.values()), got
