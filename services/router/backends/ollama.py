"""
BIFROST Router — Ollama Backend
================================
Proxies OpenAI-compatible requests to local Ollama.
Ollama natively serves /v1/chat/completions, so this is
mostly a pass-through with model override and streaming relay.
"""

import json
import logging
import time
import uuid
from typing import AsyncIterator

import httpx

from config import Tier, TIER_BACKENDS, settings

log = logging.getLogger("bifrost.ollama")


async def ollama_chat_completion(
    messages: list[dict],
    tier: Tier,
    stream: bool = True,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    think: bool | None = None,
    **kwargs,
) -> dict | AsyncIterator[str]:
    """
    Send a chat completion request to Ollama's OpenAI-compatible API.

    think: None (the default) leaves the request exactly as before -- the OpenAI-compatible
    /v1/chat/completions passthrough, no think field. True or False is sent as ollama's
    top-level `think` field, and because the /v1 shim IGNORES that field the request then
    goes to the native /api/chat endpoint and is translated back to OpenAI format.

    Returns:
        If stream=False: Complete response dict (OpenAI format).
        If stream=True: AsyncIterator yielding SSE data lines.
    """
    backend = TIER_BACKENDS[tier]
    base_url = backend.get("base_url", settings.ollama_base_url)
    model = backend["model"]
    url = f"{base_url}/v1/chat/completions"

    payload = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "temperature": temperature,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    if think is not None:
        payload["think"] = bool(think)
        if stream:
            return _stream_ollama_native_chat(url, payload)
        return await _request_ollama_native_chat(url, payload)

    if stream:
        return _stream_ollama(url, payload)
    else:
        return await _request_ollama(url, payload)


async def ollama_completion(
    prompt: str,
    tier: Tier,
    stream: bool = True,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    **kwargs,
) -> dict | AsyncIterator[str]:
    """
    Send a raw completion request (for autocomplete / FIM).
    Uses Ollama's /api/generate endpoint since /v1/completions
    support varies. Translates response to OpenAI format.
    """
    backend = TIER_BACKENDS[tier]
    base_url = backend.get("base_url", settings.ollama_base_url)
    model = backend["model"]
    url = f"{base_url}/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": stream,
        "options": {
            "temperature": temperature,
        },
    }
    if max_tokens is not None:
        payload["options"]["num_predict"] = max_tokens

    if stream:
        return _stream_ollama_generate(url, payload, model)
    else:
        return await _request_ollama_generate(url, payload, model)


# ---------------------------------------------------------------------------
# Internal: streaming
# ---------------------------------------------------------------------------

async def _stream_ollama(url: str, payload: dict) -> AsyncIterator[str]:
    """Stream SSE from Ollama's /v1/chat/completions (already OpenAI format)."""
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        async with client.stream("POST", url, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    yield line + "\n\n"
                elif line.strip() == "":
                    continue


async def _stream_ollama_generate(
    url: str, payload: dict, model: str
) -> AsyncIterator[str]:
    """
    Stream from Ollama's /api/generate and translate to OpenAI completion SSE format.
    Ollama /api/generate returns JSON lines: {"response": "token", "done": false}
    We translate to: data: {"choices": [{"text": "token", ...}]}
    """
    completion_id = f"cmpl-{uuid.uuid4().hex[:12]}"
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        async with client.stream("POST", url, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if chunk.get("done"):
                    # Final chunk
                    sse_data = json.dumps({
                        "id": completion_id,
                        "object": "text_completion",
                        "created": int(time.time()),
                        "model": model,
                        "choices": [{
                            "index": 0,
                            "text": "",
                            "finish_reason": "stop",
                        }],
                    })
                    yield f"data: {sse_data}\n\n"
                    yield "data: [DONE]\n\n"
                else:
                    token = chunk.get("response", "")
                    if token:
                        sse_data = json.dumps({
                            "id": completion_id,
                            "object": "text_completion",
                            "created": int(time.time()),
                            "model": model,
                            "choices": [{
                                "index": 0,
                                "text": token,
                                "finish_reason": None,
                            }],
                        })
                        yield f"data: {sse_data}\n\n"


# ---------------------------------------------------------------------------
# Internal: native /api/chat (used only when a think value is sent)
# ---------------------------------------------------------------------------

def _native_messages(messages: list) -> list:
    """OpenAI messages -> ollama /api/chat messages (v1.1-rc3, review 2 SF5).

    /api/chat takes `content` as a STRING plus an optional `images` list of base64 strings. An
    OpenAI client may send content as a list of parts ({"type": "text"} / {"type": "image_url"}),
    which /api/chat rejects -- so a caller that set `thinking` and sent parts failed locally and was
    escalated. Text parts are joined; a data: URL image becomes an `images` entry; an image given
    by remote URL cannot be fetched by ollama and is dropped with a warning."""
    out = []
    for m in messages or []:
        if not isinstance(m, dict) or not isinstance(m.get("content"), list):
            out.append(m)
            continue
        texts, images = [], []
        for part in m["content"]:
            if not isinstance(part, dict):
                continue
            ptype = part.get("type")
            if ptype in ("text", "input_text") and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif ptype == "image_url":
                url = part.get("image_url")
                url = url.get("url") if isinstance(url, dict) else url
                if isinstance(url, str) and url.startswith("data:") and "," in url:
                    images.append(url.split(",", 1)[1])
                else:
                    log.warning("native /api/chat: an image given by remote URL was dropped "
                                "(ollama takes base64 images only)")
        nm = {k: v for k, v in m.items() if k != "content"}
        nm["content"] = "\n".join(texts)
        if images:
            nm["images"] = list(m.get("images") or []) + images
        out.append(nm)
    return out


def _finish_reason(done_reason) -> str:
    """ollama's done_reason -> an OpenAI finish_reason. Only "length" means anything to a client;
    every other value ("stop", "load", "unload", ...) is a normal stop (v1.1-rc3, review 2 SF5)."""
    return "length" if done_reason == "length" else "stop"


def _native_payload(payload: dict, stream: bool) -> dict:
    """The /api/chat body for an OpenAI-shaped payload. Options are nested there."""
    native = {"model": payload["model"], "messages": _native_messages(payload["messages"]),
              "stream": stream, "think": payload["think"]}
    opts = {}
    if "temperature" in payload:
        opts["temperature"] = payload["temperature"]
    if payload.get("max_tokens"):
        opts["num_predict"] = payload["max_tokens"]
    if opts:
        native["options"] = opts
    return native


def _promotable(content: str, thinking: str, done_reason: str) -> bool:
    """An all-reasoning reply: nothing visible, something in the thinking channel, and the
    model STOPPED of its own accord. A reply cut off mid-thinking (done_reason "length")
    keeps its empty content so a truncated chain of thought is never dressed up as an
    answer."""
    return (not content) and bool(thinking) and done_reason != "length"


async def _stream_ollama_native_chat(url: str, payload: dict) -> AsyncIterator[str]:
    """Stream from /api/chat and translate its NDJSON lines to OpenAI chat-completion SSE.

    STREAM/NON-STREAM PARITY: the native stream carries reasoning in message.thinking. A
    reply that spends every token there would otherwise arrive as zero content deltas at
    stream=True while the non-streaming path below promotes it -- which outcome a caller got
    would depend on nothing but the stream flag. So the thinking text is accumulated and,
    when the stream ends having emitted no content, sent as one content chunk marked
    `_bifrost_reasoning_promoted`.
    """
    native_url = url.replace("/v1/chat/completions", "/api/chat")
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model = payload["model"]

    def _chunk(delta: dict, finish_reason=None, **extra) -> str:
        body = {"id": chunk_id, "object": "chat.completion.chunk", "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}
        body.update(extra)
        return f"data: {json.dumps(body)}\n\n"

    role_sent = False
    content_sent = False
    thinking_parts: list[str] = []
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        async with client.stream("POST", native_url, json=_native_payload(payload, True)) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg = obj.get("message") or {}
                token = msg.get("content") or ""
                thought = msg.get("thinking")
                if isinstance(thought, str) and thought:
                    thinking_parts.append(thought)
                if not role_sent:
                    yield _chunk({"role": "assistant"})
                    role_sent = True
                if token:
                    content_sent = True
                    yield _chunk({"content": token})
                if obj.get("done"):
                    done_reason = obj.get("done_reason") or "stop"
                    thinking = "".join(thinking_parts)
                    if _promotable("x" if content_sent else "", thinking, done_reason):
                        yield _chunk({"content": thinking}, _bifrost_reasoning_promoted=True,
                                     _bifrost_reasoning_field="thinking")
                    pt, ct = obj.get("prompt_eval_count", 0), obj.get("eval_count", 0)
                    yield _chunk({}, _finish_reason(done_reason),
                                 usage={"prompt_tokens": pt, "completion_tokens": ct,
                                        "total_tokens": pt + ct})
                    yield "data: [DONE]\n\n"
                    return
    # v1.1-rc4 (review 3, NIT): the upstream stream ended without a `done` line (a dropped connection
    # that closed cleanly, an older server). Close the SSE stream properly anyway -- a client waiting
    # for a finish chunk and [DONE] would otherwise hang or treat the reply as unfinished. "length" is
    # NOT claimed: the server never said why it stopped, so the finish is "stop".
    if not role_sent:
        yield _chunk({"role": "assistant"})
    thinking = "".join(thinking_parts)
    if _promotable("x" if content_sent else "", thinking, "stop"):
        yield _chunk({"content": thinking}, _bifrost_reasoning_promoted=True,
                     _bifrost_reasoning_field="thinking")
    yield _chunk({}, "stop")
    yield "data: [DONE]\n\n"


async def _request_ollama_native_chat(url: str, payload: dict) -> dict:
    """Non-streaming /api/chat, translated to an OpenAI chat.completion. Same promotion rule
    as the streaming translator, so both paths answer the same reply the same way."""
    native_url = url.replace("/v1/chat/completions", "/api/chat")
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        response = await client.post(native_url, json=_native_payload(payload, False))
        response.raise_for_status()
        data = response.json()
    msg = data.get("message") or {}
    content = msg.get("content") or ""
    thinking = msg.get("thinking") or ""
    done_reason = data.get("done_reason") or "stop"
    out_msg = {"role": "assistant", "content": content}
    if thinking:
        out_msg["reasoning_content"] = thinking
    result = {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": payload["model"],
        "choices": [{"index": 0, "message": out_msg, "finish_reason": _finish_reason(done_reason)}],
        "usage": {
            "prompt_tokens": data.get("prompt_eval_count", 0),
            "completion_tokens": data.get("eval_count", 0),
            "total_tokens": data.get("prompt_eval_count", 0) + data.get("eval_count", 0),
        },
    }
    if _promotable(content, thinking, done_reason):
        out_msg["content"] = thinking
        result["_bifrost_reasoning_promoted"] = True
    return result


# ---------------------------------------------------------------------------
# Internal: non-streaming
# ---------------------------------------------------------------------------

async def _request_ollama(url: str, payload: dict) -> dict:
    """Non-streaming request to Ollama /v1/chat/completions."""
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        return response.json()


async def _request_ollama_generate(
    url: str, payload: dict, model: str
) -> dict:
    """Non-streaming request to Ollama /api/generate, translated to OpenAI format."""
    async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        data = response.json()

    return {
        "id": f"cmpl-{uuid.uuid4().hex[:12]}",
        "object": "text_completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "text": data.get("response", ""),
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": data.get("prompt_eval_count", 0),
            "completion_tokens": data.get("eval_count", 0),
            "total_tokens": data.get("prompt_eval_count", 0) + data.get("eval_count", 0),
        },
    }
