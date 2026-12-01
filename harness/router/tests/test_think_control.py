# SPDX-License-Identifier: Apache-2.0
"""Per-tier thinking control on the ollama branch of dispatch_to_tier (C165/C205, genericized).

Pinned here:
  dispatch_to_tier  the real function with the backend call replaced by a recorder:
                    model listed in BIFROST_THINK_OMIT_MODELS + no flag -> think omitted (None)
                    listed model + caller_think_off -> think=False
                    listed model + caller_thinking=True -> think=True
                    NOT listed (the default: the variable unset) -> think=False, flag or not
                    gpt-oss non-thinking tier -> omitted
  chat_completions  END TO END with dispatch replaced by a recorder: JSON false passes caller_think_off=True;
                    absent / true / a non-bool falsy value leave the call shape EXACTLY as before.
No network.
"""
import json

import pytest

import main
from config import OperatingMode, Tier

OK_BODY = {"id": "x", "object": "chat.completion", "model": "m",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


@pytest.fixture
def branch(monkeypatch):
    st = {"calls": []}

    async def _rec(**kw):
        st["calls"].append(kw)
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "ollama_chat_completion", _rec)

    monkeypatch.setenv("BIFROST_THINK_OMIT_MODELS", "mellum")

    def run(model, thinking_cap, **kw):
        tier = Tier("1a-coder")
        backends = {tier: {"type": "ollama", "model": model, "base_url": "http://x:1"}}
        monkeypatch.setattr(main, "get_tier_backends", lambda: backends)
        import config
        monkeypatch.setattr(config, "get_tier_capabilities", lambda t: {"thinking": thinking_cap})
        main.asyncio.run(main.dispatch_to_tier(tier=tier, messages=[{"role": "user", "content": "q"}],
                                               stream=False, temperature=0, max_tokens=256, **kw))
        return st["calls"][-1]["think"]
    st["run"] = run
    return st


def test_listed_model_default_omits_think(branch):
    assert branch["run"]("example-mellum-model", True) is None


def test_listed_model_explicit_off_sends_think_false(branch):
    assert branch["run"]("example-mellum-model", True, caller_think_off=True) is False


def test_listed_model_explicit_off_on_a_non_thinking_cap_tier_sends_false(branch):
    assert branch["run"]("example-mellum-model", False, caller_think_off=True) is False


def test_listed_model_caller_thinking_true_is_true(branch):
    assert branch["run"]("example-mellum-model", True, caller_thinking=True) is True


@pytest.mark.parametrize("flag", [False, True])
def test_unlisted_thinking_tier_sends_false(branch, flag):
    assert branch["run"]("example-thinking-model", True, caller_think_off=flag) is False


def test_gpt_oss_non_thinking_tier_still_omits(branch):
    assert branch["run"]("gpt-oss:20b", False, caller_think_off=True) is None


def test_default_unset_list_sends_false_for_every_model(branch, monkeypatch):
    # The CONTROL for the listed-model legs: the same model, the variable unset, gets think=False.
    monkeypatch.delenv("BIFROST_THINK_OMIT_MODELS", raising=False)
    assert branch["run"]("example-mellum-model", True) is False


def test_list_is_case_insensitive_and_comma_separated(branch, monkeypatch):
    monkeypatch.setenv("BIFROST_THINK_OMIT_MODELS", " other , MELLUM ")
    assert branch["run"]("Example-Mellum-Model", True) is None


# ---- chat_completions edge, end to end (same rig shape as test_c187_reasoning_passthrough.py) --------------
@pytest.fixture
def rig(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    import classifier
    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main, "_air_gapped", lambda: False)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", lambda *a, **k: _noop())
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())
    calls = []

    async def _dispatch(**kw):
        calls.append(kw)
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(extra):
        body = {"messages": [{"role": "user", "content": "say ok"}], "stream": False, "max_tokens": 64}
        body.update(extra)
        r = client.post("/v1/chat/completions", json=body, headers={"X-Tier-Override": "1a-coder"})
        assert r.status_code == 200, r.text[:300]
        return calls[-1]
    return post


def test_edge_json_false_passes_the_flag(rig):
    kw = rig({"thinking": False})
    assert kw.get("caller_think_off") is True and kw["caller_thinking"] is False


@pytest.mark.parametrize("extra", [{}, {"thinking": True}, {"thinking": 0}, {"thinking": None}, {"thinking": ""}])
def test_edge_other_values_keep_the_pre_c205_call_shape(rig, extra):
    assert "caller_think_off" not in rig(extra)
