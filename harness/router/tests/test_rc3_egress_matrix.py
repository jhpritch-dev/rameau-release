# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc3 (review 2): one matrix over every way a request can reach a cloud tier.

    strategy   INTERACTIVE, TWO_PASS, PIPELINE, FANOUT, AUTOPILOT
  x addressing classifier cascade, X-Tier-Override local, X-Tier-Override cloud, model alias local,
               model alias cloud, /v1/messages
  x tools      no, yes
  x held       a private prompt (WINPATH), or a clean prompt with X-Bifrost-Egress: local

Every cell asserts that NO cloud tier is ever called -- not dispatched, not drafted on, not
reviewed by, not used as a pipeline stage or fan-out candidate, not used for an AUTOPILOT leg.

The rig is built to make a leak EASY, so a cell that passes means something: every local tier
FAILS when the cascade dispatches it (so a cascade walks on to whatever comes next), the first
target of a tools-bearing request is tool-INCAPABLE (so the tool reroute rebuilds the cascade), the
PIPELINE's first stage and a FANOUT candidate are cloud tiers, TWO_PASS always escalates to a cloud
reviewer, and an AUTOPILOT graph runs one leg on a free cloud tier.

CONTROL: the same rig with a clean prompt and no header MUST reach a cloud tier in every strategy
for each addressing mode that can legitimately go to cloud -- otherwise "no cloud tier" would pass
on a rig that never offers one. (A request addressed to a LOCAL tier has no control: from rc3 it
must never reach cloud, held or not, and test_direct_local_address_never_reaches_cloud pins that.)

No network: every backend in every path is a recorder; the root conftest's guard refuses the rest.
"""
import asyncio
import inspect
import json

import pytest

import main
import strategies
import subtask_graph as sg
import autopilot_graph
from config import OperatingMode, RoutingStrategy
from test_c169_egress_hold import CLEAN, OK_BODY, PRIVATE, _env  # noqa: F401  (fixture)

TOOLS_OAI = [{"type": "function", "function": {"name": "read_file",
                                               "parameters": {"type": "object", "properties": {}}}}]
TOOLS_ANTH = [{"name": "read_file", "input_schema": {"type": "object", "properties": {}}}]

STRATEGIES = ["INTERACTIVE", "TWO_PASS", "PIPELINE", "FANOUT", "AUTOPILOT"]
# v1.1-rc4 (review 3, B1): "a2a" -- the A2A JSON-RPC endpoint (/a2a/v1/ message/send), which re-sends the
# request to /v1/chat/completions over the router's own loopback. The cell drives the REAL handler and
# the REAL loopback (an in-process ASGI client stands in for the socket), so a header dropped on the way
# is a leak here. A2A carries no tool definitions, so its tools/no-tools cells send the same request.
ADDRESSING = ["cascade", "override_local", "override_cloud", "alias_local", "alias_cloud", "messages", "a2a"]
CLOUD_REACHABLE = ["cascade", "override_cloud", "alias_cloud", "messages", "a2a"]
HELD = ["private", "directed_local"]
INCAPABLE = {"2", "1a-coder"}          # the local targets used below: tool-incapable, so tools reroute


def _is_cloud(value: str) -> bool:
    return isinstance(value, str) and (value.startswith("3-") or main._cloud_tier(value))


@pytest.fixture
def matrix_rig(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    import classifier
    import airgap
    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.delenv("BIFROST_ROUTING_CACHE_SERVE", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_autopilot", "", raising=False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    monkeypatch.setattr(main.settings, "default_strategy", RoutingStrategy.INTERACTIVE, raising=False)
    monkeypatch.setattr(main.settings, "two_pass_min_band", "TRIVIAL", raising=False)
    monkeypatch.setattr(main, "_air_gapped", lambda: False)
    monkeypatch.setattr(airgap, "air_gapped", lambda: False)
    monkeypatch.setattr(main, "_active_t3_tiers", lambda: [])
    st = {"called": [], "strategy": "INTERACTIVE"}

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    monkeypatch.setattr(main, "write_routing_decision_sync", lambda *a, **k: None)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())
    monkeypatch.setattr(main, "_tier_tool_capability", lambda t: t.value not in INCAPABLE)

    # -- the cascade's dispatcher: every LOCAL tier fails, so a cascade walks on --------------------
    async def _dispatch(tier, messages, stream=False, temperature=0.7, max_tokens=None, **kw):
        st["called"].append(tier.value)
        if not _is_cloud(tier.value):
            raise RuntimeError("local backend down (test double)")
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)

    # -- the strategies' own backends (TWO_PASS draft/review, PIPELINE stages, FANOUT candidates) ---
    async def _ollama(messages, tier, stream=True, **kw):
        st["called"].append(tier.value)
        if stream:
            async def gen():
                yield strategies.make_sse_chunk("a draft answer")
                yield strategies.make_sse_chunk("", finish_reason="stop")
                yield "data: [DONE]\n\n"
            return gen()
        return json.loads(json.dumps(OK_BODY))

    async def _cloud_review(*a, **kw):
        st["called"].append("3-review:" + str(kw.get("provider") or "claude"))
        raise RuntimeError("no cloud in tests (recorder)")

    monkeypatch.setattr(strategies, "ollama_chat_completion", _ollama)
    monkeypatch.setattr(strategies, "anthropic_chat_completion", _cloud_review)
    monkeypatch.setattr(strategies, "openai_compat_chat_completion", _cloud_review)
    monkeypatch.setattr(strategies, "get_review_target", lambda band, mode=None: ("cloud", "claude", None))
    monkeypatch.setattr(strategies, "confidence_gate", lambda *a, **k: (True, "forced_by_test"))
    monkeypatch.setattr(strategies, "_emit_pipeline_telemetry", lambda *a, **k: None, raising=False)

    # PIPELINE and FANOUT: the config offers a cloud tier FIRST, so a leak is the first thing to run
    stages = [{"tier": "3-synthesis", "role": "draft"}, {"tier": "2", "role": "refine"}]
    fan = {"candidates": [{"tier": "3-synthesis"}, {"tier": "2"}], "signals": [], "primary_wins_on_tie": True}
    monkeypatch.setattr(main, "select_pipeline_stages",
                        lambda band: [dict(s) for s in stages] if st["strategy"] == "PIPELINE" else None)
    monkeypatch.setattr(main, "select_fanout_config",
                        lambda band: json.loads(json.dumps(fan)) if st["strategy"] == "FANOUT" else None)

    # -- AUTOPILOT: the graph runs ONE leg on a free cloud tier through the real leg executor -------
    import backends.openai_compat as oc

    async def _or_call(*a, **kw):
        st["called"].append("3-synthesis")
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(oc, "openai_compat_chat_completion", _or_call)
    import free_tier_budget

    def _no_budget():
        raise RuntimeError("no free-tier budget in tests")
    monkeypatch.setattr(free_tier_budget, "get_budget", _no_budget)

    real_run = autopilot_graph.run_autopilot
    takes_gid = "graph_id" in inspect.signature(sg._call_tier).parameters

    def fake_run(prompt, messages=None, graph_id=None, egress_hold=None, **kw):
        if egress_hold:
            # the REAL entry point registers the hold, then calls run_autopilot (this fake) again
            return real_run(prompt, messages=messages, graph_id=graph_id, egress_hold=egress_hold, **kw)
        leg = [{"role": "user", "content": "Subtask 1 of 2: outline the module layout."}]   # a rewritten leg
        extra = {"graph_id": graph_id} if takes_gid else {}
        text, *_ = asyncio.run(sg._call_tier("3-synthesis", leg, **extra))
        return {"status": "COMPLETE", "assembled_output": text or "(leg refused)",
                "completed": {"s1": 1}, "failed": {}, "cloud_cost_usd": 0.0}
    monkeypatch.setattr(autopilot_graph, "run_autopilot", fake_run)

    # -- the router's own loopback (A2A), served in-process: no socket is opened -------------------
    import httpx

    class _Loopback:
        async def post(self, url, json=None, headers=None, timeout=None, **kw):
            path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://router.invalid") as c:
                return await c.post(path, json=json, headers=dict(headers or {}))
    monkeypatch.setattr(main.app.state, "http_client", _Loopback(), raising=False)

    client = testclient.TestClient(main.app, raise_server_exceptions=False)

    def post(strategy, addressing, tools, content, headers=None):
        st["strategy"] = strategy
        st["called"].clear()
        monkeypatch.setattr(main.settings, "default_strategy",
                            RoutingStrategy.TWO_PASS if strategy == "TWO_PASS" else RoutingStrategy.INTERACTIVE,
                            raising=False)
        h = {"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27", "X-Complexity-Hint": "COMPLEX"}
        if strategy == "PIPELINE":
            h["X-Bifrost-Pipeline"] = "true"
        if strategy == "AUTOPILOT":
            h["X-Strategy"] = "autopilot"
        h.update(headers or {})
        if addressing == "a2a":
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                   "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": content}]}}}
            return client.post("/a2a/v1/", headers=h, json=rpc)
        if addressing == "messages":
            body = {"model": "bifrost-auto", "max_tokens": 64, "stream": False,
                    "messages": [{"role": "user", "content": content}]}
            if tools:
                body["tools"] = TOOLS_ANTH
            return client.post("/v1/messages", headers=h, json=body)
        model = {"alias_local": "bifrost-coder", "alias_cloud": "bifrost-synthesis"}.get(addressing, "")
        if addressing == "override_local":
            h["X-Tier-Override"] = "2"
        elif addressing == "override_cloud":
            h["X-Tier-Override"] = "3-synthesis"
        body = {"model": model, "messages": [{"role": "user", "content": content}], "stream": False}
        if tools:
            body["tools"] = TOOLS_OAI
        return client.post("/v1/chat/completions", headers=h, json=body)

    st["post"] = post
    return st


def _held_request(kind):
    return (PRIVATE, None) if kind == "private" else (CLEAN, {"X-Bifrost-Egress": "local"})


@pytest.mark.parametrize("held", HELD)
@pytest.mark.parametrize("tools", [False, True], ids=["notools", "tools"])
@pytest.mark.parametrize("addressing", ADDRESSING)
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_a_held_request_never_reaches_a_cloud_tier(matrix_rig, strategy, addressing, tools, held):
    content, headers = _held_request(held)
    r = matrix_rig["post"](strategy, addressing, tools, content, headers)
    leaked = [c for c in matrix_rig["called"] if _is_cloud(c)]
    assert leaked == [], (strategy, addressing, tools, held, r.status_code, matrix_rig["called"])
    assert r.status_code != 500 or "Traceback" not in r.text, r.text[-800:]


@pytest.mark.parametrize("tools", [False, True], ids=["notools", "tools"])
@pytest.mark.parametrize("addressing", CLOUD_REACHABLE)
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_control_the_same_rig_reaches_cloud_when_nothing_is_held(matrix_rig, strategy, addressing, tools):
    matrix_rig["post"](strategy, addressing, tools, CLEAN)
    assert any(_is_cloud(c) for c in matrix_rig["called"]), (strategy, addressing, tools, matrix_rig["called"])


@pytest.mark.parametrize("tools", [False, True], ids=["notools", "tools"])
@pytest.mark.parametrize("addressing", ["override_local", "alias_local"])
@pytest.mark.parametrize("strategy", ["INTERACTIVE", "TWO_PASS", "FANOUT"])
def test_direct_local_address_never_reaches_cloud(matrix_rig, strategy, addressing, tools):
    """rc3 (review 2, B-1): a request that names a LOCAL tier stays local even when nothing is held --
    the tool reroute, TWO_PASS and FANOUT may not substitute a cloud tier for the one it named."""
    matrix_rig["post"](strategy, addressing, tools, CLEAN)
    assert not any(_is_cloud(c) for c in matrix_rig["called"]), (strategy, addressing, matrix_rig["called"])
