# SPDX-License-Identifier: Apache-2.0
"""C187: a caller's `reasoning` object is validated at the /v1/chat/completions edge and forwarded to OpenRouter tiers.

Pinned here:
  _clean_reasoning   every accepted shape is returned REBUILT (never the caller's object); every other shape -> None.
  dispatch_to_tier   openai_compat branch, the real function with the backend call replaced by a recorder:
                     caller value forwarded on an OpenRouter tier (in or out of _FREE_BUDGET_TIERS); the caller beats
                     BIFROST_OR_REASONING; no caller -> exactly the pre-C187 payload (knob unset -> None; knob set ->
                     the knob); a non-OpenRouter provider never receives it.
  chat_completions   END TO END with dispatch replaced by a recorder: a valid field reaches dispatch, an absent or
                     invalid one leaves the call shape EXACTLY as before C187 (the keyword is not passed at all).
No network.
"""
import json

import pytest

import main
from config import OperatingMode, Tier

OK_BODY = {"id": "x", "object": "chat.completion", "model": "m",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


# ---- _clean_reasoning ---------------------------------------------------------------------------
@pytest.mark.parametrize("value,max_tokens", [
    ({"effort": "none"}, None),
    ({"effort": "high"}, 4096),
    ({"max_tokens": 4096}, 16000),
    ({"max_tokens": 4096}, None),
    ({"enabled": False}, None),
    ({"exclude": True, "effort": "low"}, None),
    ({"max_tokens": 2048, "exclude": False}, 8000),
])
def test_accepted_shapes_are_rebuilt(value, max_tokens):
    out = main._clean_reasoning(value, max_tokens)
    assert out == value and out is not value


@pytest.mark.parametrize("value,max_tokens", [
    ({"foo": 1}, None),                          # unknown key
    ({"effort": "none", "foo": 1}, None),        # a known key does not carry an unknown one through
    ("none", None),                              # not an object
    ([{"effort": "none"}], None),
    ({}, None),                                  # empty
    ({"effort": "turbo"}, None),                 # not an effort level
    ({"effort": "low", "max_tokens": 10}, None), # both: OpenRouter says one or the other
    ({"max_tokens": True}, None),                # bool is not an int here
    ({"max_tokens": "4096"}, None),
    ({"max_tokens": 0}, None),
    ({"max_tokens": 16000}, 16000),              # the budget must leave room for the answer
    ({"max_tokens": 20000}, 16000),
    ({"enabled": "no"}, None),
    ({"exclude": 1}, None),
])
def test_refused_shapes_are_none(value, max_tokens):
    assert main._clean_reasoning(value, max_tokens) is None


def test_absent_is_none():
    assert main._clean_reasoning(None, 4096) is None


# ---- dispatch_to_tier, openai_compat branch -----------------------------------------------------
@pytest.fixture
def branch(monkeypatch):
    st = {"calls": []}

    async def _rec(**kw):
        st["calls"].append(kw)
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "openai_compat_chat_completion", _rec)
    monkeypatch.setattr(main, "_get_free_budget", None, raising=False)
    monkeypatch.delenv("BIFROST_OR_REASONING", raising=False)

    def run(tier_value, provider="openrouter", **kw):
        backends = {Tier(tier_value): {"type": "openai_compat", "provider": provider, "model": "m"}}
        monkeypatch.setattr(main, "get_tier_backends", lambda: backends)
        main.asyncio.run(main.dispatch_to_tier(tier=Tier(tier_value), messages=[{"role": "user", "content": "q"}],
                                               stream=False, temperature=0, max_tokens=16000, **kw))
        return st["calls"][-1]["extra_body"]
    st["run"] = run
    return st


def test_caller_value_reaches_a_free_budget_openrouter_tier(branch):
    assert branch["run"]("3-lite-free", caller_reasoning={"effort": "none"}) == {"reasoning": {"effort": "none"}}


def test_caller_value_reaches_an_openrouter_tier_outside_the_knob_set(branch):
    assert branch["run"]("3-openrouter", caller_reasoning={"max_tokens": 4096}) == {"reasoning": {"max_tokens": 4096}}


def test_caller_beats_the_operator_knob(branch, monkeypatch):
    monkeypatch.setenv("BIFROST_OR_REASONING", "4096")
    assert branch["run"]("3-lite-free", caller_reasoning={"effort": "none"}) == {"reasoning": {"effort": "none"}}


def test_no_caller_and_no_knob_is_the_pre_c187_payload(branch):
    assert branch["run"]("3-lite-free") is None


def test_no_caller_keeps_the_knob_path(branch, monkeypatch):
    monkeypatch.setenv("BIFROST_OR_REASONING", "4096")
    assert branch["run"]("3-lite-free") == {"reasoning": {"max_tokens": 4096}}
    monkeypatch.setenv("BIFROST_OR_REASONING", "none")
    assert branch["run"]("3-lite-free") == {"reasoning": {"effort": "none"}}


def test_a_non_openrouter_provider_never_receives_it(branch):
    assert branch["run"]("3-lite-free", provider="groq", caller_reasoning={"effort": "none"}) is None


def test_the_forwarded_dict_is_a_copy(branch):
    mine = {"effort": "none"}
    out = branch["run"]("3-lite-free", caller_reasoning=mine)
    assert out["reasoning"] == mine and out["reasoning"] is not mine


# ---- chat_completions edge, end to end ----------------------------------------------------------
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
    st = {"kw": []}

    async def _noop(*a, **k):
        return None

    async def _rd(rd):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _rd)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _dispatch(tier, messages, stream, temperature, max_tokens, **kw):
        st["kw"].append(kw)
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(extra):
        body = {"model": "", "messages": [{"role": "user", "content": "Design a fault-tolerant consensus protocol"}],
                "stream": False, "max_tokens": 16000}
        body.update(extra)
        r = client.post("/v1/chat/completions", json=body,
                        headers={"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27",
                                 "X-Complexity-Hint": "FRONTIER"})
        assert r.status_code == 200, r.text[:300]
        return st["kw"][-1]
    st["post"] = post
    return st


def test_edge_forwards_a_valid_field(rig):
    assert rig["post"]({"reasoning": {"effort": "none"}})["caller_reasoning"] == {"effort": "none"}


def test_edge_absent_field_keeps_the_pre_c187_call_shape(rig):
    assert "caller_reasoning" not in rig["post"]({})


def test_edge_invalid_field_is_dropped_and_keeps_the_call_shape(rig):
    assert "caller_reasoning" not in rig["post"]({"reasoning": {"effort": "none", "model": "openai/gpt-x"}})
