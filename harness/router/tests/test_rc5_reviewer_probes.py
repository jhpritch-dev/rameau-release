# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc5): the fourth review's end-to-end probes, ported as tests (they ran in the reviewer's scratch
clone as test_zz_reviewer_probes.py). Each drives the rc3 matrix rig, where every local tier FAILS, so a
held request that is not held reaches a cloud tier and the cell fails.

P1  streaming, every strategy x addressing that takes "stream"     (README: best effort -- measured here)
P2  unreadable message shapes on the cascade                      (held as SCAN_ERROR, never passed)
P5  `cloud` on a cascade request does not release a held prompt
P6  an exempt source that ALSO sends `local` still holds
P7  /v1/messages with the secret only in the top-level `system`
P9  A2A naming a cloud alias, with the cloud directive and a private prompt
P10 A2A message/stream
P11 camelCase / glued / short credentials on the cascade (B1)
"""
import json
import pytest

import main
from test_c169_egress_hold import CLEAN, PRIVATE, _env  # noqa: F401
from test_rc3_egress_matrix import _is_cloud, matrix_rig, STRATEGIES, ADDRESSING  # noqa: F401

SECRET = "sk-" + "proj-" + "Q" * 8 + "w9" * 12


def _leak(rig):
    return [c for c in rig["called"] if _is_cloud(c)]


# P1: streaming (README: best effort) -- held request, every strategy x addressing that takes "stream"
@pytest.mark.parametrize("addressing", ["cascade", "override_cloud", "alias_cloud", "override_local"])
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_p1_streaming_held(matrix_rig, monkeypatch, strategy, addressing):
    # patch the rig's post to send stream=True: rebuild the body by wrapping client.post
    import fastapi.testclient as tc
    orig = tc.TestClient.post

    def post(self, url, *a, json=None, **kw):
        if isinstance(json, dict) and "messages" in json:
            json = dict(json, stream=True)
        return orig(self, url, *a, json=json, **kw)
    monkeypatch.setattr(tc.TestClient, "post", post)
    r = matrix_rig["post"](strategy, addressing, False, PRIVATE, None)
    _ = r.text
    assert _leak(matrix_rig) == [], (strategy, addressing, r.status_code, matrix_rig["called"])


# P2: unreadable message shapes on the cascade -- README: held as SCAN_ERROR, never passed
@pytest.mark.parametrize("msgs", [
    "plain string messages",
    ["a bare string message"],
    [{"role": "user", "content": PRIVATE}, 42],
    {"role": "user", "content": "dict not list"},
])
def test_p2_unreadable_never_cloud(matrix_rig, msgs):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    r = c.post("/v1/chat/completions", headers={"X-Bifrost-Enrichment": "off", "X-Complexity-Hint": "COMPLEX"},
               json={"model": "", "messages": msgs, "stream": False})
    assert _leak(matrix_rig) == [], (msgs, r.status_code, matrix_rig["called"])


# P5/P6: header semantics on the cascade
def test_p5_cloud_directive_on_cascade_does_not_release(matrix_rig):
    matrix_rig["post"]("INTERACTIVE", "cascade", False, PRIVATE, {"X-Bifrost-Egress": "cloud"})
    assert _leak(matrix_rig) == [], matrix_rig["called"]


def test_p6_exempt_source_local_directive_still_holds(matrix_rig, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "trusted")
    matrix_rig["post"]("INTERACTIVE", "cascade", False, PRIVATE, {"X-Bifrost-Source": "Trusted", "X-Bifrost-Egress": "local"})
    assert _leak(matrix_rig) == [], matrix_rig["called"]


# P7: /v1/messages with the secret ONLY in the top-level `system`
def test_p7_messages_system_field(matrix_rig, monkeypatch):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    c.post("/v1/messages", headers={"X-Bifrost-Enrichment": "off", "X-Complexity-Hint": "COMPLEX"},
               json={"model": "bifrost-auto", "max_tokens": 32, "system": "use key " + SECRET,
                     "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}]})
    assert _leak(matrix_rig) == [], matrix_rig["called"]


# P9: A2A naming a cloud alias with the cloud directive and a private prompt
def test_p9_a2a_cloud_alias_cloud_directive(matrix_rig):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "message/send",
           "params": {"model": "bifrost-synthesis",
                      "message": {"role": "user", "parts": [{"kind": "text", "text": PRIVATE}]}}}
    r = c.post("/a2a/v1/", headers={"X-Bifrost-Egress": "cloud", "X-Bifrost-Enrichment": "off"}, json=rpc)
    assert _leak(matrix_rig) == [], matrix_rig["called"]


# P10: A2A message/stream with a private prompt: held, so only LOCAL tiers are tried; in this rig every local
# backend is down, so the inner cascade is exhausted and the A2A call fails (500). rc6: that one outcome.
def test_p10_a2a_stream_method(matrix_rig):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    matrix_rig["called"].clear()
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "message/stream",
           "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": PRIVATE}]}}}
    r = c.post("/a2a/v1/", headers={"X-Bifrost-Enrichment": "off"}, json=rpc)
    _ = r.text
    assert r.status_code == 500, r.status_code
    assert matrix_rig["called"], "nothing was dispatched -- the test could not see a leak"
    assert _leak(matrix_rig) == [], matrix_rig["called"]


# P11: camelCase credential on the cascade (filter-table contradiction) -> does it reach cloud?
@pytest.mark.parametrize("text", [
    'my config: {"clientSecret": "' + "Zq8" * 6 + '"} -- why does login fail?',
    "PGPASSWORD=" + "Zq8" * 4 + " psql -h db -U app",
    "DB_PASSWORD=admin please review my compose file",
])
def test_p11_uncaught_credentials_reach_cloud(matrix_rig, text):
    matrix_rig["post"]("INTERACTIVE", "cascade", False, text, None)
    assert _leak(matrix_rig) == [], matrix_rig["called"]
