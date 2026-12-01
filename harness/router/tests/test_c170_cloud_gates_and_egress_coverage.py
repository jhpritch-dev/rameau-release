# SPDX-License-Identifier: Apache-2.0
"""C170: every cloud tier counts as cloud (air-gap, breaker), and the C169 egress hold reaches /v1/messages and graph legs.

Pinned, each with a positive control so a gate that never engages cannot pass:
  _cloud_tier        a free OpenRouter tier with NO escalation_only flag is cloud; a local tier is not.
  air-gap (chat)     a COMPLEX cascade whose local tiers all fail never reaches 3-synthesis / 3-coder-super.
  breaker (chat)     same, with the cloud breaker OPEN instead of air-gap.
  direct address     under air-gap, X-Tier-Override: 3-synthesis is refused (503 air_gapped_block).
  graph legs         subtask_graph._call_tier refuses a free cloud leg carrying private material WITHOUT calling the
                     provider, and still calls it for a clean leg (control) -- the refusal is the free-budget shape.
No network: dispatch / provider calls are recorders.
"""
import asyncio
import json

import pytest

import main
from config import OperatingMode, Tier

OK_BODY = {"id": "t", "object": "chat.completion",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}
LOCAL = {Tier.T1A_HEARTH, Tier.T1A_OVERFLOW, Tier.T1A_CODER, Tier.T1B, Tier.T2, Tier.T2_5, Tier.T2_5_SOLO}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_EXEMPT_SOURCES", "BIFROST_PRIVACY_TERMS",
              "BIFROST_FRONTIER_CLOUD_TIER"):
        monkeypatch.delenv(k, raising=False)


def test_a_free_tier_without_the_flag_is_cloud():
    assert main._tier_escalation_only("3-synthesis") is False     # the gap: the flag alone said "not cloud"
    assert main._cloud_tier("3-synthesis") is True
    assert main._cloud_tier("3-claude") is True
    assert main._cloud_tier(Tier.T2_5.value) is False


@pytest.fixture
def rig(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    import classifier
    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.delenv("BIFROST_ROUTING_CACHE_SERVE", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    st = {"dispatched": [], "airgap": False, "cloud_ok": True}
    monkeypatch.setattr(main, "_air_gapped", lambda: st["airgap"])

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: st["cloud_ok"], raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _dispatch(tier, messages, stream, temperature, max_tokens,
                        caller_thinking=False, tools=None, tool_choice=None):
        st["dispatched"].append(tier.value)
        if tier in LOCAL:
            raise RuntimeError("local down (test double)")
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(headers=None, band="COMPLEX"):
        h = {"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27", "X-Complexity-Hint": band}
        h.update(headers or {})
        return client.post("/v1/chat/completions", headers=h, json={
            "model": "", "messages": [{"role": "user", "content": "plan a database migration"}], "stream": False})
    st["post"] = post
    return st


def _clouds(st):
    return [t for t in st["dispatched"] if t.startswith("3-")]


def test_control_with_no_gate_a_failing_local_cascade_reaches_free_cloud(rig):
    rig["post"]()
    assert "3-synthesis" in _clouds(rig) or "3-coder-super" in _clouds(rig) or "3-claude" in _clouds(rig)


def test_air_gap_keeps_every_cloud_tier_out(rig):
    rig["airgap"] = True
    rig["post"]()
    assert rig["dispatched"] and _clouds(rig) == []


def test_open_breaker_keeps_every_cloud_tier_out(rig):
    rig["cloud_ok"] = False
    rig["post"]()
    assert rig["dispatched"] and _clouds(rig) == []


def test_air_gap_refuses_a_direct_address_to_a_free_tier(rig):
    rig["airgap"] = True
    r = rig["post"](headers={"X-Tier-Override": "3-synthesis"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "air_gapped_block"
    assert rig["dispatched"] == []


def test_without_air_gap_a_direct_address_still_goes(rig):
    r = rig["post"](headers={"X-Tier-Override": "3-synthesis"})
    assert r.status_code == 200 and rig["dispatched"] == ["3-synthesis"]


# ---- subtask_graph free cloud legs -------------------------------------------------------------
class _Reached(Exception):
    pass


@pytest.fixture
def leg(monkeypatch):
    import subtask_graph as sg
    seen = []

    async def _provider(**kw):
        seen.append(kw.get("model"))
        raise _Reached()

    import backends.openai_compat as oc
    monkeypatch.setattr(oc, "openai_compat_chat_completion", _provider)
    monkeypatch.setattr(sg.airgap, "air_gapped", lambda: False)
    import free_tier_budget
    monkeypatch.setattr(free_tier_budget, "get_budget", lambda: (_ for _ in ()).throw(RuntimeError("no budget")))
    return sg, seen


def test_private_graph_leg_is_refused_before_the_provider(leg):
    sg, seen = leg
    out = asyncio.run(sg._call_tier("3-synthesis", [{"role": "user", "content": "read /home/alice/notes and plan"}]))  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
    assert out == ("", "", 0, 0.0, {}) and seen == []


def test_clean_graph_leg_still_reaches_the_provider(leg):
    sg, seen = leg
    with pytest.raises(_Reached):
        asyncio.run(sg._call_tier("3-synthesis", [{"role": "user", "content": "plan a database migration"}]))
    assert len(seen) == 1


def test_graph_leg_hold_obeys_the_kill_switch(leg, monkeypatch):
    sg, seen = leg
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    with pytest.raises(_Reached):
        asyncio.run(sg._call_tier("3-synthesis", [{"role": "user", "content": "read /home/alice/notes"}]))  # rameau-scan: allow user-home-path -- test fixture: the filter/redaction must detect this shape
