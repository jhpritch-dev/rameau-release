# Reviewer scratch probe (not part of the PR). Real dispatch_to_tier; cloud backends are recorders.
import json
import pytest

import main
from test_rc3_egress_matrix import matrix_rig, OK_BODY  # noqa: F401

REAL_DISPATCH = main.dispatch_to_tier
SK = "sk-ant-" + "api03-" + "Zq9" * 10


def nest(depth, leaf):
    v = leaf
    for _ in range(depth):
        v = {"a": v}
    return v


@pytest.fixture
def rig(matrix_rig, monkeypatch):
    sent = []

    async def _cloud(messages=None, *a, **kw):
        sent.append(json.dumps({"messages": messages, "tools": kw.get("tools")}, default=str))
        return json.loads(json.dumps(OK_BODY))

    async def _ollama(*a, **kw):
        raise RuntimeError("local down (probe)")

    monkeypatch.setattr(main, "dispatch_to_tier", REAL_DISPATCH)
    monkeypatch.setattr(main, "openai_compat_chat_completion", _cloud)
    monkeypatch.setattr(main, "anthropic_chat_completion", _cloud)
    monkeypatch.setattr(main, "ollama_chat_completion", _ollama)
    from fastapi.testclient import TestClient
    c = TestClient(main.app, raise_server_exceptions=False)
    return c, sent


def _msgs(depth):
    return [{"role": "user", "content": "Design a distributed consensus protocol"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
             "function": {"name": "lookup", "arguments": nest(depth, {"k": SK})}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            {"role": "user", "content": "continue"}]


CASES = [
    ("override+cloud", {"X-Tier-Override": "3-synthesis", "X-Bifrost-Egress": "cloud"}, {}),
    ("exempt", {"X-Bifrost-Source": "trusted"}, {"BIFROST_PRIVACY_EXEMPT_SOURCES": "trusted"}),
    ("filter-off", {}, {"BIFROST_PRIVACY_FILTER": "off"}),
]


@pytest.mark.parametrize("depth", [3, 35])
@pytest.mark.parametrize("name,headers,env", CASES)
def test_leak_check_depth(rig, monkeypatch, name, headers, env, depth):
    c, sent = rig
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    h = {"X-Bifrost-Enrichment": "off", "X-Complexity-Hint": "COMPLEX"}
    h.update(headers)
    r = c.post("/v1/chat/completions", headers=h, json={"model": "", "messages": _msgs(depth), "stream": False})
    leaked = [s for s in sent if SK in s]
    print(f"\nPROBE {name} depth={depth}: status={r.status_code} cloud_sends={len(sent)} with_secret={len(leaked)}")
    assert not leaked, f"{name} depth={depth}: secret reached a cloud backend"


@pytest.mark.parametrize("depth", [3, 35])
def test_leak_check_depth_messages_endpoint(rig, monkeypatch, depth):
    c, sent = rig
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    body = {"model": "bifrost-auto", "max_tokens": 32, "stream": False,
            "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}],
            "tools": [{"name": "f", "description": "d", "input_schema": nest(depth, {"description": SK})}]}
    r = c.post("/v1/messages", headers={"X-Bifrost-Enrichment": "off", "X-Complexity-Hint": "COMPLEX"}, json=body)
    leaked = [s for s in sent if SK in s]
    print(f"\nPROBE /v1/messages tools depth={depth}: status={r.status_code} sends={len(sent)} with_secret={len(leaked)}")
    assert not leaked


@pytest.mark.parametrize("hdrs", [
    [("X-Bifrost-Egress", "cloud"), ("X-Bifrost-Egress", "")],
    [("x-bifrost-egress", " LOCAL ")],
    [("X-Bifrost-Egress", "")],
    [("X-Bifrost-Egress", ",")],
])
def test_header_forms(rig, hdrs):
    c, sent = rig
    h = [("X-Bifrost-Enrichment", "off"), ("X-Complexity-Hint", "COMPLEX")] + hdrs
    r = c.post("/v1/chat/completions", headers=h,
               json={"model": "", "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}],
                     "stream": False})
    print(f"\nPROBE header {hdrs}: status={r.status_code} cloud_sends={len(sent)}")
