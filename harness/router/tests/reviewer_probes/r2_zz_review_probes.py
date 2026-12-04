"""Reviewer probes (scratch only, not part of the PR)."""
import json
import pytest

import main
import strategies
from config import ComplexityBand, Tier, RoutingStrategy
from test_c169_egress_hold import CLEAN, PRIVATE, rig, _env  # noqa: F401

TOOLS = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}}}]


def _cloud(d):
    return [t for t in d if t.startswith("3-")]


@pytest.mark.parametrize("hdrs", [{}, {"X-Bifrost-Egress": "local"}])
def test_P1_direct_local_override_tools_private(rig, monkeypatch, hdrs):
    """Direct address to a LOCAL tier that is tool-incapable, with tools and private material."""
    monkeypatch.setattr(main, "_tier_tool_capability", lambda t: t.value.startswith("3-"))
    h = {"X-Tier-Override": "2"}
    h.update(hdrs)
    r = rig["post"](PRIVATE, band="COMPLEX", tools=TOOLS, headers=h)
    print("P1", hdrs, r.status_code, rig["dispatched"], r.text[:200])
    assert _cloud(rig["dispatched"]) == [], rig["dispatched"]


def test_P1b_model_alias_local_tools_private(rig, monkeypatch):
    monkeypatch.setattr(main, "_tier_tool_capability", lambda t: t.value.startswith("3-"))
    body_model = "bifrost-coder"
    client_post = rig["post"]
    # reuse rig but with a model alias
    from fastapi.testclient import TestClient
    c = TestClient(main.app)
    r = c.post("/v1/chat/completions", headers={"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27"},
               json={"model": body_model, "messages": [{"role": "user", "content": PRIVATE}], "tools": TOOLS})
    print("P1b", r.status_code, rig["dispatched"], r.text[:200])
    assert _cloud(rig["dispatched"]) == [], rig["dispatched"]


def test_P3_two_pass_private_reviewed_in_cloud(rig, monkeypatch):
    monkeypatch.setattr(main.settings, "default_strategy", RoutingStrategy.TWO_PASS, raising=False)
    sent = {"review": []}

    async def _draft(*a, **k):
        async def g():
            yield 'data: {"choices":[{"delta":{"content":"draft"},"finish_reason":null}]}\n\n'
            yield 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        return g()

    async def _review(*a, **k):
        sent["review"].append(json.dumps(k.get("messages")))
        async def g():
            yield 'data: {"choices":[{"delta":{"content":"rev"},"finish_reason":"stop"}]}\n\n'
        return g()

    monkeypatch.setattr(strategies, "ollama_chat_completion", _draft)
    monkeypatch.setattr(strategies, "openai_compat_chat_completion", _review)
    monkeypatch.setattr(strategies, "anthropic_chat_completion", _review)
    monkeypatch.setattr(strategies, "get_review_target", lambda band: ("cloud", "openrouter", "x/y:free"))
    # force the gate to FAIL so the review runs
    for name in dir(strategies):
        if name.startswith("_gate") or name in ("draft_gate", "evaluate_draft", "quality_gate"):
            pass
    r = rig["post"](PRIVATE, band="COMPLEX")
    print("P3", r.status_code, rig["dispatched"], sent["review"][:1], r.text[:300])
    assert not sent["review"], "held private prompt was sent to the cloud reviewer"
