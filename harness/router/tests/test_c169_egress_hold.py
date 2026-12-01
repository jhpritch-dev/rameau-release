# SPDX-License-Identifier: Apache-2.0
"""Egress hold: a privacy filter keeps cascade-routed sends carrying private material local.

Pinned here:
  privacy_filter     every kind it claims to detect, a FALSE-POSITIVE control (ordinary questions, a 40-hex git
                     sha, `max_tokens: 2048`), operator terms from env, and fail-SAFE on a scanner fault.
  egress_decision    directive beats exemption; exemption beats the filter; the kill switch; NO source is
                     exempt by default.
  chat_completions   END TO END through the real cascade build (dispatch replaced by a recorder): the tiers
                     actually tried, the telemetry row's egress_hold, the 503 when nothing local is left.
No network: dispatch, telemetry writers and shadow tasks are recorders.
"""
import json

import pytest

import main
import privacy_filter as pf
from config import ComplexityBand, OperatingMode, Tier

CLEAN = "Design a distributed consensus protocol for a fault-tolerant database"
# Secret-shaped fixtures are ASSEMBLED at runtime so no key-shaped literal sits in the source: the repo's pre-push
# secret gate (correctly) refuses one, and a fake key in history reads the same as a real one to every scanner.
_PEM_FIXTURE = "-----BEGIN " + "OPENSSH " + "PRIVATE KEY-----"
_SK_FIXTURE = "sk" + "-" + "abcdefghijklmnopqrstuvwx"
PRIVATE = "Read C:\\Users\\someone\\notes.txt and summarize the design"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS"):
        monkeypatch.delenv(k, raising=False)


# ---- privacy_filter.private_kinds --------------------------------------------------------------
@pytest.mark.parametrize("text,kind", [
    ("open C:\\Users\\alice\\x.py", "WINPATH"),
    ("open C:/Users/alice/x.py", "WINPATH"),  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
    ("ssh to /home/alice/repo", "NIXPATH"),  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
    ("the box at 192.168.7.20 is down", "PRIVIP"),  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
    ("tailscale peer 100.101.2.3", "CGNAT"),  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
    ("mail me at someone@zq7-fixture-mail.net", "EMAIL"),   # rc3: reserved example domains no longer hold
    (_PEM_FIXTURE, "PEM"),
    ("password = hunter2hunter2", "KEYVALUE"),
    ("api_key: " + "abcdef" + "123456", "KEYVALUE"),  # assembled at runtime: no key-shaped literal in the source
    ("use " + _SK_FIXTURE, "SECRET"),
])
def test_each_kind_is_detected(text, kind):
    assert kind in pf.private_kinds([{"role": "user", "content": text}])


@pytest.mark.parametrize("text", [
    CLEAN,
    "What is 17 times 23?",
    "set max_tokens: 2048 and temperature 0.2",
    "commit 9c84299a1b2c3d4e5f60718293a4b5c6d7e8f901 fixed it",   # a 40-hex git sha is not a secret
    "explain tokens = words / 0.75 as a rule of thumb",
    "version 100.2.3 of the library",                              # not in the CGNAT block
])
def test_false_positive_control(text):
    assert pf.private_kinds([{"role": "user", "content": text}]) == []


def test_every_message_and_content_part_is_scanned():
    msgs = [{"role": "system", "content": "you are helpful"},
            {"role": "user", "content": [{"type": "text", "text": "hi"}, {"type": "text", "text": "at 10.0.0.5"}]},  # rameau-scan: allow -- test fixture: the filter must scan every content part
            {"role": "assistant", "tool_calls": [{"function": {"arguments": "{\"p\": \"/home/bob/x\"}"}}]}]  # rameau-scan: allow user-home-path -- test fixture: tool-call arguments are scanned too
    assert pf.private_kinds(msgs) == ["NIXPATH", "PRIVIP"]


def test_operator_terms_come_from_env_on_word_boundaries(monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_TERMS", "Zebra-Host, myuser")
    assert pf.private_kinds([{"content": "deploy to zebra-host now"}]) == ["TERM"]
    assert pf.private_kinds([{"content": "logged in as MYUSER"}]) == ["TERM"]
    assert pf.private_kinds([{"content": "myusers and zebra-hosts"}]) == []


def test_a_scanner_fault_holds_rather_than_passes(monkeypatch):
    def boom(_):
        raise RuntimeError("x")
    monkeypatch.setattr(pf, "_texts", boom)
    assert pf.private_kinds([{"content": "anything"}]) == ["SCAN_ERROR"]


# ---- privacy_filter.egress_decision ------------------------------------------------------------
def test_directive_holds_every_source_including_converse():
    assert pf.egress_decision([{"content": CLEAN}], "converse", "local") == "directed:local"
    assert pf.egress_decision([{"content": CLEAN}], "ua:python-httpx", " LOCAL ") == "directed:local"


def test_private_auto_send_is_held_and_names_the_kinds():
    assert pf.egress_decision([{"content": PRIVATE}], "ua:python-httpx", None) == "privacy:WINPATH"


@pytest.mark.parametrize("src", ["converse", "ua:mozilla", "Converse"])
def test_no_source_is_exempt_by_default(src):
    assert pf.egress_decision([{"content": PRIVATE}], src, None) == "privacy:WINPATH"


@pytest.mark.parametrize("src", ["converse", "ua:mozilla", "Converse"])
def test_a_configured_source_is_exempt(src, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "converse, ua:mozilla")
    assert pf.egress_decision([{"content": PRIVATE}], src, None) is None


def test_exempt_list_and_kill_switch_are_env(monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "n8n")
    assert pf.egress_decision([{"content": PRIVATE}], "ua:mozilla", None) == "privacy:WINPATH"
    assert pf.egress_decision([{"content": PRIVATE}], "n8n", None) is None
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    assert pf.egress_decision([{"content": PRIVATE}], "ua:python-httpx", None) is None
    assert pf.egress_decision([{"content": PRIVATE}], "ua:python-httpx", "local") == "directed:local"


def test_clean_auto_send_is_not_held():
    assert pf.egress_decision([{"content": CLEAN}], "ua:python-httpx", None) is None


# ---- end to end through chat_completions -------------------------------------------------------
OK_BODY = {"id": "t", "object": "chat.completion",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}


@pytest.fixture
def rig(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    import classifier
    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.delenv("BIFROST_ROUTING_CACHE_SERVE", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_air_gapped", lambda: False)
    monkeypatch.setattr(main, "_active_t3_tiers", lambda: ["3-synthesis"])
    st = {"dispatched": [], "fail_tiers": set(), "rd": []}

    async def _noop(*a, **k):
        return None

    async def _rd(rd):
        st["rd"].append(rd)

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _rd)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _dispatch(tier, messages, stream, temperature, max_tokens,
                        caller_thinking=False, tools=None, tool_choice=None):
        st["dispatched"].append(tier.value)
        if tier.value in st["fail_tiers"]:
            raise RuntimeError("backend down (test double)")
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(content, band="FRONTIER", headers=None, tools=None):
        h = {"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27", "X-Complexity-Hint": band}
        h.update(headers or {})
        body = {"model": "", "messages": [{"role": "user", "content": content}], "stream": False}
        if tools is not None:
            body["tools"] = tools
        return client.post("/v1/chat/completions", headers=h, json=body)
    st["post"] = post
    return st


def _hold(st):
    return st["rd"][-1].egress_hold if st["rd"] else "NO-ROW"


def test_e2e_clean_send_is_not_held(rig):
    r = rig["post"](CLEAN)
    assert r.status_code == 200 and rig["dispatched"] and _hold(rig) is None


def test_e2e_private_auto_send_never_touches_cloud(rig):
    r = rig["post"](PRIVATE)
    assert r.status_code == 200
    assert rig["dispatched"] and not any(t.startswith("3-") for t in rig["dispatched"])
    assert _hold(rig) == "privacy:WINPATH"


def test_e2e_private_send_does_not_reach_cloud_even_when_local_fails(rig):
    """The leak case: without the hold, a failing local tier hands the private prompt to the next (cloud) tier."""
    rig["fail_tiers"].update({Tier.T2_5.value, Tier.T2_5_SOLO.value, Tier.T2.value})
    r = rig["post"](PRIVATE)
    assert r.status_code >= 500
    assert rig["dispatched"] and not any(t.startswith("3-") for t in rig["dispatched"])


def test_e2e_private_send_from_an_exempt_source_is_not_filtered(rig, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "ua:mozilla")
    r = rig["post"](PRIVATE, headers={"User-Agent": "Mozilla/5.0"})
    assert r.status_code == 200 and rig["dispatched"] and _hold(rig) is None


def test_e2e_directive_keeps_even_an_exempt_source_local(rig, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "ua:mozilla")
    r = rig["post"](CLEAN, headers={"User-Agent": "Mozilla/5.0", "X-Bifrost-Egress": "local"})
    assert r.status_code == 200 and not any(t.startswith("3-") for t in rig["dispatched"])
    assert _hold(rig) == "directed:local"


def test_e2e_complex_is_not_sent_to_cloud_first(rig):
    r = rig["post"](CLEAN, band="COMPLEX")
    assert r.status_code == 200 and not rig["dispatched"][0].startswith("3-")


def test_e2e_direct_address_with_the_cloud_override_is_not_filtered(rig):
    # C171: a direct address IS filtered now; X-Bifrost-Egress: cloud is the explicit override.
    r = rig["post"](PRIVATE, headers={"X-Tier-Override": "3-synthesis", "X-Bifrost-Egress": "cloud"})
    assert r.status_code == 200 and rig["dispatched"] == ["3-synthesis"]


def test_e2e_nothing_local_left_is_a_503_not_a_cloud_send(rig, monkeypatch):
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.CLOUD_ONLY, raising=False)
    r = rig["post"](PRIVATE)
    # v1.1-rc4 (review 3, S4): one refusal shape on every path -- the image's error object with its code.
    assert r.status_code == 503 and r.json()["error"]["code"] == "EGRESS_HOLD_NO_LOCAL_TIER", r.text
    assert rig["dispatched"] == []
