# SPDX-License-Identifier: Apache-2.0
"""Run one frozen reviewer probe. Usage: _launcher.py <shim-tree|-> <probe.py> [probe args...]

Reviews 2 and 3 open their probes by printing an identity check on `privacy_filter._BASE_PATTERNS` and
`_BUILTIN_PATTERNS`, two names the module had in rc2-rc3 and lost in rc4 (one shape list since). Without them the
probe stops at its first line and nothing it was written to test runs. When <shim-tree> is given, the launcher imports
privacy_filter from that directory first and defines the two names, both bound to one sentinel, only if they are
missing. The probe's own lines are not changed.
"""
import os
import runpy
import sys

shim, probe = sys.argv[1], sys.argv[2]
if shim != "-":
    sys.path.insert(0, shim)
    import privacy_filter as _pf  # noqa: E402

    _sentinel = object()
    for _name in ("_BASE_PATTERNS", "_BUILTIN_PATTERNS"):
        if not hasattr(_pf, _name):
            setattr(_pf, _name, _sentinel)
    sys.path.remove(shim)
sys.argv = [probe] + sys.argv[3:]
sys.path.insert(0, os.path.dirname(os.path.abspath(probe)))
runpy.run_path(probe, run_name="__main__")
