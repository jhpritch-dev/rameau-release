# SPDX-License-Identifier: Apache-2.0
"""C179 (R83): stream-collapse for large tool payloads, env-gated like SERVE_BANDS.

Legs (no network: dispatch is a recorder that answers like the 10-22 failure when streamed --
SSE with content and NO tool call -- and with a tool call when asked non-streaming):
  SUBJECT  threshold set, tools above it, stream=true  -> dispatched NON-streaming, the reply is
           SSE and carries the tool call.                        (FAILS on the pre-C179 main.py)
  CONTROL  env unset, same request                      -> dispatched streaming, passthrough
           unchanged: the default is today's behavior.          (passes pre and post)
  CONTROL  threshold set, tools BELOW it                -> dispatched streaming.  (pre and post)
  CONTROL  threshold set, stream=false                  -> JSON, not SSE.         (pre and post)
Unit legs on stream_collapse.py: parsing fails OFF, the byte measure equals the 11-24 census
measure, and the SSE re-emission round-trips content, tool calls, finish_reason and usage.
"""
import importlib
import json

import pytest

import main
from config import OperatingMode, Tier

ENV = "BIFROST_STREAM_COLLAPSE_TOOLS_BYTES"  # literal on purpose: the pre tree has no module

TOOL = {"type": "function", "function": {
    "name": "bash", "description": "Run a shell command. " * 8,
    "parameters": {"type": "object", "properties": {"command": {"type": "string"}},
                   "required": ["command"]}}}
TOOLS = [TOOL, json.loads(json.dumps(TOOL).replace('"bash"', '"bash2"'))]
TOOLS_BYTES = len(json.dumps(TOOLS, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

TOOLCALL_BODY = {
    "id": "chatcmpl-t", "object": "chat.completion", "created": 1, "model": "m",
    "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "call_1", "type": "function",
                        "function": {"name": "bash", "arguments": "{\"command\": \"ls\"}"}}]}}],
    "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}}


def _sse_no_toolcall():
    async def gen():
        yield 'data: {"id":"s","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"I will"},"finish_reason":null}]}\n\n'
        yield 'data: {"id":"s","object":"chat.completion.chunk","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        yield "data: [DONE]\n\n"
    return gen()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in (ENV, "BIFROST_PRIVACY_FILTER", "BIFROST_FRONTIER_CLOUD_TIER"):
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
    st = {"calls": []}

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", lambda *a, **k: None)
    monkeypatch.setattr(main, "_write_event", lambda ev: _noop())

    async def _dispatch(tier, messages, stream, temperature, max_tokens,
                        caller_thinking=False, tools=None, tool_choice=None):
        st["calls"].append({"tier": tier.value, "stream": stream, "tools": len(tools or [])})
        if stream:
            return _sse_no_toolcall()
        return json.loads(json.dumps(TOOLCALL_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(stream=True, tools=TOOLS):
        st["calls"].clear()
        r = client.post("/v1/chat/completions",
                        headers={"X-Bifrost-Enrichment": "off", "User-Agent": "opencode/1.18.34",
                                 "X-Tier-Override": Tier.T2_5.value},
                        json={"model": "", "stream": stream, "tools": tools, "tool_choice": "auto",
                              "messages": [{"role": "user", "content": "list the files"}]})
        return r, list(st["calls"])
    return post


def _frames(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data: ") and line[6:] != "[DONE]":
            out.append(json.loads(line[6:]))
    return out


def test_subject_large_tools_stream_is_collapsed(rig, monkeypatch):
    monkeypatch.setenv(ENV, str(TOOLS_BYTES - 1))
    r, calls = rig()
    assert r.status_code == 200
    assert calls and all(c["stream"] is False for c in calls), calls
    assert r.headers.get("content-type", "").startswith("text/event-stream")
    assert r.headers.get("X-Bifrost-Stream-Collapsed") == str(TOOLS_BYTES)
    assert r.text.rstrip().endswith("data: [DONE]")
    tcs = [tc for f in _frames(r.text) for tc in (f["choices"][0]["delta"].get("tool_calls") or [])]
    assert [(t["index"], t["function"]["name"]) for t in tcs] == [(0, "bash")], tcs
    fins = [f["choices"][0]["finish_reason"] for f in _frames(r.text) if f["choices"][0]["finish_reason"]]
    assert fins == ["tool_calls"], fins


def test_control_env_unset_is_todays_passthrough(rig):
    r, calls = rig()
    assert r.status_code == 200 and calls and calls[0]["stream"] is True, calls
    assert "X-Bifrost-Stream-Collapsed" not in r.headers
    assert "tool_calls" not in r.text and "I will" in r.text


def test_control_tools_at_or_below_threshold_stream_through(rig, monkeypatch):
    monkeypatch.setenv(ENV, str(TOOLS_BYTES))  # strictly-greater rule: equal does not collapse
    r, calls = rig()
    assert r.status_code == 200 and calls and calls[0]["stream"] is True, calls
    assert "X-Bifrost-Stream-Collapsed" not in r.headers


def test_control_non_streaming_request_stays_json(rig, monkeypatch):
    monkeypatch.setenv(ENV, "1")
    r, calls = rig(stream=False)
    assert r.status_code == 200 and calls and calls[0]["stream"] is False, calls
    assert r.headers.get("content-type", "").startswith("application/json")
    assert r.json()["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "bash"


# ---- unit legs on the module -------------------------------------------------------------

def _sc():
    return importlib.import_module("stream_collapse")


@pytest.mark.parametrize("raw,want", [
    (None, None), ("", None), ("0", None), ("off", None), ("OFF", None), ("-5", None),
    ("20k", None), ("abc", None), ("20000", 20000), (" 16384 ", 16384)])
def test_threshold_parsing_fails_off(raw, want):
    env = {} if raw is None else {ENV: raw}
    assert _sc().threshold(env) == want


def test_measure_equals_the_census_measure():
    # census_ref.py (11-24): len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode())
    t = [{"type": "function", "function": {"name": "été", "description": "x"}}]
    assert _sc().tools_bytes(t) == len(json.dumps(t, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    assert _sc().tools_bytes(None) == 0 and _sc().tools_bytes([]) == 0


def test_decide_only_streams_with_a_tools_list():
    sc = _sc()
    env = {ENV: "10"}
    assert sc.decide(True, TOOLS, env)[0] is True
    assert sc.decide(False, TOOLS, env)[0] is False
    assert sc.decide(True, None, env)[0] is False
    assert sc.decide(True, {"not": "a list"}, env)[0] is False
    assert sc.decide(True, TOOLS, {})[0] is False


def test_sse_round_trip_content_and_tool_calls():
    body = json.loads(json.dumps(TOOLCALL_BODY))
    body["choices"][0]["message"]["content"] = "ok"
    frames = _sc().completion_to_sse(body)
    assert frames[-1] == "data: [DONE]\n\n"
    objs = [json.loads(f[6:]) for f in frames[:-1]]
    assert objs[0]["choices"][0]["delta"] == {"role": "assistant"}
    text = "".join(o["choices"][0]["delta"].get("content") or "" for o in objs)
    assert text == "ok"
    tc = [t for o in objs for t in (o["choices"][0]["delta"].get("tool_calls") or [])]
    assert tc == [{"index": 0, "id": "call_1", "type": "function",
                   "function": {"name": "bash", "arguments": "{\"command\": \"ls\"}"}}]
    assert objs[-1]["choices"][0]["finish_reason"] == "tool_calls"
    assert objs[-1]["usage"] == TOOLCALL_BODY["usage"]
    assert all(o["object"] == "chat.completion.chunk" for o in objs)
