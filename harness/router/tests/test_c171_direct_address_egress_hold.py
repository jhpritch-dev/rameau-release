# SPDX-License-Identifier: Apache-2.0
"""C171: the C169 egress hold reaches DIRECT addresses to a cloud tier (John 2026-11-23: "extend the filter").

Pinned, each leg with its control:
  private + direct cloud      -> rerouted to a LOCAL tier (never dispatched to the named cloud tier)
  clean   + direct cloud      -> goes to the named cloud tier (control: the hold is not a blanket block)
  private + Egress: cloud     -> goes to the named cloud tier (the explicit override)
  private + exempt source     -> goes to the named cloud tier (Converse / ua:mozilla stay unfiltered)
  private + direct LOCAL tier -> untouched (the hold only concerns cloud egress)
  Egress: local + direct cloud (clean) -> rerouted local (the directive applies to direct addresses too)
  filter off                  -> goes to the named cloud tier
No network: dispatch is a recorder.
"""
import json

import pytest

import main
from config import OperatingMode, Tier

OK_BODY = {"id": "t", "object": "chat.completion",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}
PRIVATE = "Summarize the notes in C:/Users/example/plan.txt for the team."  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
CLEAN = "Summarize the trade-offs of optimistic locking for the team."


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_FRONTIER_CLOUD_TIER"):
        monkeypatch.delenv(k, raising=False)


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
    st = {"dispatched": []}

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _dispatch(tier, messages, stream, temperature, max_tokens,
                        caller_thinking=False, tools=None, tool_choice=None):
        st["dispatched"].append(tier.value)
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(text, tier="3-synthesis", headers=None, ua="python-httpx/0.27"):
        h = {"X-Bifrost-Enrichment": "off", "User-Agent": ua, "X-Tier-Override": tier}
        h.update(headers or {})
        st["dispatched"].clear()
        r = client.post("/v1/chat/completions", headers=h, json={
            "model": "", "messages": [{"role": "user", "content": text}], "stream": False})
        return r, list(st["dispatched"])
    return post


def _all_local(seq):
    return bool(seq) and not any(main.egress_guard.is_cloud_tier_value(t) for t in seq)


def test_private_direct_cloud_is_rerouted_local(rig):
    r, seq = rig(PRIVATE)
    assert r.status_code == 200
    assert "3-synthesis" not in seq and _all_local(seq), seq


def test_control_clean_direct_cloud_still_goes(rig):
    r, seq = rig(CLEAN)
    assert r.status_code == 200 and seq == ["3-synthesis"], seq


def test_egress_cloud_header_is_the_override(rig):
    r, seq = rig(PRIVATE, headers={"X-Bifrost-Egress": "cloud"})
    assert r.status_code == 200 and seq == ["3-synthesis"], seq


def test_exempt_source_is_not_filtered(rig, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_EXEMPT_SOURCES", "ua:mozilla")
    r, seq = rig(PRIVATE, ua="Mozilla/5.0 (Windows NT 10.0)")
    assert r.status_code == 200 and seq == ["3-synthesis"], seq


def test_private_direct_local_is_untouched(rig):
    r, seq = rig(PRIVATE, tier=Tier.T2_5.value)
    assert r.status_code == 200 and seq == [Tier.T2_5.value], seq


def test_egress_local_directive_reroutes_a_direct_cloud_address(rig):
    r, seq = rig(CLEAN, headers={"X-Bifrost-Egress": "local"})
    assert r.status_code == 200 and "3-synthesis" not in seq and _all_local(seq), seq


def test_filter_off_lets_it_go(rig, monkeypatch):
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    r, seq = rig(PRIVATE)
    assert r.status_code == 200 and seq == ["3-synthesis"], seq
