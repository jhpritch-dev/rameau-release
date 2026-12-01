# SPDX-License-Identifier: Apache-2.0
"""Stream-collapse for large tool payloads (C179, R83).

WHAT IT DOES. When a /v1/chat/completions caller sends `stream: true` together with a
`tools` array whose serialized size exceeds an operator threshold, the INTERACTIVE path
dispatches the request upstream NON-streaming and re-emits the single completion as an
OpenAI SSE sequence. The caller still receives text/event-stream; it loses only the
incremental token delivery for that request.

WHY (measured, two points -- read the ceremony draft before changing the default):
  2026-10-22, opencode -> bifrost-t2-gemma4, captured wire bodies (reference/OUTCOME-the-opencode-
  lane-executes-now-...-2026-10-22.md s.1, s.3):
    26 tools / 28,818 B tools JSON, stream=true   -> no tool call, 0 of 5 dispatches
    the SAME 26-tool body with stream=false      -> tool call 4 of 4
    5 tools / 11,490 B tools JSON, stream=true    -> completes 6 of 7
    opencode's 22,305 B system prompt dropped, 26 tools kept, stream=true -> still no tool call
  2026-11-24 re-capture (opencode 1.18.34, capture only, NO model call):
    global config 26 tools / 28,133 B; lane config 5 tools / 11,334 B.

WHY THE TOOLS ARRAY AND NOT THE WHOLE BODY. The 10-22 arm that dropped the system prompt
left a whole body of roughly 29 KB (ESTIMATED as 51,162 - 22,305 B; that arm's size was not
recorded) that still FAILED, while the 5-tool lane body (33,873 B whole, 11-24 capture)
WORKED. No whole-body threshold separates those two; a tools-array threshold does.

THE MEASURE is byte-identical to the census that produced the figures above
(reference/EVIDENCE-completion-opencode-xy-2026-11-24/y2/capture-2026-11-24/census_ref.py):
    len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

DEFAULT: OFF. Unset, empty, "0" or "off" -> no request is ever collapsed, which is the
router's behavior before C179. A malformed value also means OFF (logged): a typo must not
start rewriting the transport of every tools-bearing stream. The knob is read on every call,
in the manner of routing_cache.serve_bands(), so a change needs an env patch and pod restart,
not an image rebuild.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

log = logging.getLogger("bifrost.stream_collapse")

ENV_VAR = "BIFROST_STREAM_COLLAPSE_TOOLS_BYTES"
DEFAULT_THRESHOLD: Optional[int] = None  # OFF: today's behavior

_OFF_WORDS = frozenset({"", "0", "off", "false", "no", "none"})


def threshold(env: Optional[Any] = None) -> Optional[int]:
    """The collapse threshold in bytes, or None when the feature is off."""
    src = os.environ if env is None else env
    raw = src.get(ENV_VAR)
    if raw is None:
        return DEFAULT_THRESHOLD
    s = str(raw).strip().lower()
    if s in _OFF_WORDS:
        return None
    try:
        n = int(s)
    except ValueError:
        log.warning("stream_collapse: %s=%r is not an integer byte count; collapse stays OFF",
                    ENV_VAR, raw)
        return None
    if n <= 0:
        log.warning("stream_collapse: %s=%r is not positive; collapse stays OFF", ENV_VAR, raw)
        return None
    return n


def tools_bytes(tools: Any) -> int:
    """Serialized size of the tools array, exactly as the 2026-11-24 census measured it."""
    if not tools:
        return 0
    try:
        return len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return 0


def decide(stream: Any, tools: Any, env: Optional[Any] = None) -> tuple[bool, int, Optional[int]]:
    """(collapse?, tools_bytes, threshold). Collapses only a streaming, tools-bearing request
    whose tools array is STRICTLY larger than the threshold."""
    limit = threshold(env)
    if not stream or not isinstance(tools, list) or not tools:
        return False, 0, limit
    n = tools_bytes(tools)
    return (limit is not None and n > limit), n, limit


def completion_to_sse(result: dict) -> list[str]:
    """Re-emit one non-streaming chat.completion dict as OpenAI chat.completion.chunk SSE frames:
    a role frame, a content frame (if any), one frame per tool call (each carrying its `index`, as
    the streaming spec requires), a final frame with finish_reason and usage, then [DONE]."""
    cid = str(result.get("id") or "chatcmpl-collapsed")
    created = result.get("created") or 0
    model = result.get("model") or ""
    try:
        choice = (result.get("choices") or [{}])[0] or {}
    except (TypeError, IndexError):
        choice = {}
    msg = choice.get("message") or {}
    finish = choice.get("finish_reason") or "stop"

    def frame(delta: dict, finish_reason=None, **extra) -> str:
        obj = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
               "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}
        obj.update(extra)
        return "data: " + json.dumps(obj) + "\n\n"

    frames = [frame({"role": "assistant"})]
    content = msg.get("content")
    if isinstance(content, str) and content:
        frames.append(frame({"content": content}))
    for i, tc in enumerate(msg.get("tool_calls") or []):
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") or {}
        args = fn.get("arguments", "")
        if not isinstance(args, str):
            args = json.dumps(args)
        frames.append(frame({"tool_calls": [{
            "index": tc.get("index", i),
            "id": tc.get("id") or ("call_%d" % i),
            "type": tc.get("type") or "function",
            "function": {"name": fn.get("name", ""), "arguments": args},
        }]}))
    extra = {}
    if isinstance(result.get("usage"), dict):
        extra["usage"] = result["usage"]
    frames.append(frame({}, finish, **extra))
    frames.append("data: [DONE]\n\n")
    return frames


async def sse_iter(result: dict):
    for f in completion_to_sse(result):
        yield f
