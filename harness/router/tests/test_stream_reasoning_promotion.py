# SPDX-License-Identifier: Apache-2.0
"""STREAM/NON-STREAM PARITY: an all-reasoning reply must not depend on the stream flag.

MEASURED 2026-10-31, through the Router's own modules on Bifrost against one live
response from qwen3.5-4b-32k on Hearth :11434 -- content 0 B, `message.thinking`
800 B, done_reason "stop", 218 tokens billed:

    shaped as the NON-STREAM builder shapes it  -> promoted=True field=thinking
                                                -> PASSES the wedge check
    with the side channel DROPPED (stream shape) -> promoted=None
                                                -> WEDGED: "backend returned NO
                                                   content at all (0 chars)"

Nothing but `stream` separated those two outcomes. The non-streaming builder
preserves `message.thinking` and `coalesce_reasoning_into_content` promotes it;
`_stream_ollama_native_chat` read only `message.content`, so the same reply
arrived as zero content deltas and `guard_stream` refused it. That is #98's
asymmetry pointing the other way, and it is how a healthy tier surfaced to a
caller as a 502 CASCADE_EXHAUSTED.

WHAT IS ASSERTED, AND WHY IN PAIRS. The protective claim -- the side channel is
promoted -- is paired with three cases that must come out the OTHER way:

  * done_reason "length" must STILL deliver empty content. A stream truncated
    mid-thinking must not have its chain-of-thought dressed up as an answer;
    tests/test_stream_cot_truncation.py owns that decision one layer up and
    degenerate.py's non-stream arm carries the same exemption. An
    implementation that promotes unconditionally fails test 2.
  * a reply that DID emit content must not have the thinking appended to it,
    or every thinking model's answer gains its own CoT. An implementation that
    always appends fails test 3.
  * a reply with NO side channel and no content is a GENUINE wedge and must
    still be refused. An implementation that merely stops refusing fails
    test 6b -- which is the cheapest way to "fix" this bug and the one that
    would have destroyed the #87/#98 guard.

Tests 6a and 6b drive the REAL entry point, `ollama_chat_completion(stream=True)`,
because the defect was never in a predicate -- it was a translator that dropped a
field, and a unit test of the promotion alone would have passed on the day the
lane died.
"""
import asyncio
import json

import pytest

from degenerate import WedgedBackendError


# ---------------------------------------------------------------------------
# the fake transport -- ollama's NDJSON, the shape /api/chat actually emits
# ---------------------------------------------------------------------------

def _line(content=None, thinking=None, done=False, done_reason="stop",
          eval_count=218):
    msg = {"role": "assistant"}
    if content is not None:
        msg["content"] = content
    if thinking is not None:
        msg["thinking"] = thinking
    obj = {"model": "m", "message": msg, "done": done}
    if done:
        obj["done_reason"] = done_reason
        obj["prompt_eval_count"] = 764
        obj["eval_count"] = eval_count
    return json.dumps(obj)


class _FakeResponse:
    def __init__(self, lines):
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _FakeClient:
    def __init__(self, lines):
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, method, url, **kw):
        return _FakeResponse(self._lines)


class _FakeHttpx:
    """Stands in for the module's `httpx`, and ONLY for AsyncClient."""

    def __init__(self, lines):
        self._lines = lines

    def AsyncClient(self, *a, **kw):                  # noqa: N802
        return _FakeClient(self._lines)


def _install(monkeypatch, lines):
    from backends import ollama as ob
    monkeypatch.setattr(ob, "httpx", _FakeHttpx(lines))
    return ob


# ---------------------------------------------------------------------------
# readers -- what the CONSUMER receives, not what the translator believes
# ---------------------------------------------------------------------------

async def _drain(agen):
    return [c async for c in agen]


def _objs(out):
    vals = []
    for c in out:
        body = c[5:].strip()
        if not body or body == "[DONE]":
            continue
        vals.append(json.loads(body))
    return vals


def _contents(out):
    vals = []
    for o in _objs(out):
        d = (o.get("choices") or [{}])[0].get("delta") or {}
        if d.get("content"):
            vals.append(d["content"])
    return vals


def _finishes(out):
    return [fr for o in _objs(out)
            for fr in [(o.get("choices") or [{}])[0].get("finish_reason")] if fr]


def _usage(out):
    for o in _objs(out):
        if o.get("usage"):
            return o["usage"]
    return None


def _run_native(monkeypatch, lines):
    ob = _install(monkeypatch, lines)
    return asyncio.run(_drain(ob._stream_ollama_native_chat(
        "http://test/v1/chat/completions",
        {"model": "m", "messages": [{"role": "user", "content": "hi"}]})))


# The measured shape: every token spent in the side channel, streamed in fragments.
COT = ("Thinking Process:\n\n1. The user wants a numbered plan. 2. I should "
       "enumerate the steps before answering.")
COT_FRAGMENTS = [COT[i:i + 9] for i in range(0, len(COT), 9)]


def _all_thinking(done_reason="stop"):
    return ([_line(content="", thinking=f) for f in COT_FRAGMENTS]
            + [_line(content="", done=True, done_reason=done_reason)])


# ---------------------------------------------------------------------------
# 1. THE PROTECTIVE CLAIM
# ---------------------------------------------------------------------------

def test_all_reasoning_reply_that_stopped_is_promoted_to_content(monkeypatch):
    out = _run_native(monkeypatch, _all_thinking())

    assert "".join(_contents(out)) == COT, _contents(out)
    assert _finishes(out) == ["stop"], _finishes(out)
    assert _usage(out) == {"prompt_tokens": 764, "completion_tokens": 218,
                           "total_tokens": 982}, _usage(out)
    assert any(o.get("_bifrost_reasoning_promoted") for o in _objs(out)), (
        "the promotion must be FLAGGED, exactly as the non-streaming path flags "
        "it -- an unmarked promotion is indistinguishable from real content "
        "downstream")
    assert [o.get("_bifrost_reasoning_field") for o in _objs(out)
            if o.get("_bifrost_reasoning_promoted")] == ["thinking"]


def test_the_promotion_concatenates_every_fragment(monkeypatch):
    """The side channel arrives in fragments like content does. Promoting only the
    LAST chunk's thinking would still turn the 502 green while delivering a
    truncated answer, which is why this asserts equality and not non-emptiness."""
    out = _run_native(monkeypatch, _all_thinking())
    assert len(COT_FRAGMENTS) > 5
    assert "".join(_contents(out)) == COT


# ---------------------------------------------------------------------------
# 2-4. THE PAIRS -- each must come out the OTHER way
# ---------------------------------------------------------------------------

def test_truncated_mid_thinking_still_delivers_empty_content(monkeypatch):
    """done_reason "length" means the model never finished thinking. Promoting
    there would deliver the chain-of-thought AS the answer -- the thing
    tests/test_stream_cot_truncation.py exists to forbid."""
    out = _run_native(monkeypatch, _all_thinking(done_reason="length"))

    assert _contents(out) == [], _contents(out)
    assert COT not in "".join(c for c in out), "the CoT reached the caller"
    assert _finishes(out) == ["length"], _finishes(out)
    assert _usage(out) is not None, "usage was lost"


def test_a_reply_with_real_content_does_not_gain_its_own_thinking(monkeypatch):
    """The normal thinking-model shape: CoT in the side channel, then a real
    answer. The answer must pass through ONCE and the CoT must not be appended."""
    answer = "Red, blue and yellow."
    lines = ([_line(content="", thinking=f) for f in COT_FRAGMENTS]
             + [_line(content=answer)]
             + [_line(content="", done=True)])
    out = _run_native(monkeypatch, lines)

    assert _contents(out) == [answer], _contents(out)
    assert COT not in "".join(_contents(out))
    assert not any(o.get("_bifrost_reasoning_promoted") for o in _objs(out))


def test_no_side_channel_and_no_content_promotes_nothing(monkeypatch):
    """The GENUINE wedge shape. There is nothing to promote, so the translator
    must leave the stream empty and let the guard do its job (see 6b)."""
    out = _run_native(monkeypatch, [_line(content=""),
                                    _line(content="", done=True)])

    assert _contents(out) == [], _contents(out)
    assert not any(o.get("_bifrost_reasoning_promoted") for o in _objs(out))


def test_streamed_content_is_untouched_when_there_is_no_thinking(monkeypatch):
    """CONTROL. If an ordinary non-thinking stream came out altered, every green
    result above would be measuring a different function."""
    parts = ["Red", ", blue", " and yellow."]
    out = _run_native(monkeypatch, [_line(content=p) for p in parts]
                      + [_line(content="", done=True)])
    assert _contents(out) == parts, _contents(out)


# ---------------------------------------------------------------------------
# 6. THE REAL ENTRY POINT. The defect was a dropped field, not a bad predicate.
# ---------------------------------------------------------------------------

def _a_tier():
    from config import TIER_BACKENDS
    return next(iter(TIER_BACKENDS))


async def _drain_entry(coro):
    return [c async for c in await coro]


def test_entry_point_no_longer_refuses_an_all_reasoning_reply(monkeypatch):
    """THE MEASURED FAULT. Before this repair the same reply raised
    WedgedBackendError here and the Router answered 502 CASCADE_EXHAUSTED with
    "nothing was generated" while 218 tokens had been generated."""
    ob = _install(monkeypatch, _all_thinking())
    out = asyncio.run(_drain_entry(ob.ollama_chat_completion(
        [{"role": "user", "content": "hi"}], _a_tier(), stream=True)))
    assert COT in "".join(_contents(out)), _contents(out)


def test_entry_point_still_refuses_a_reply_with_nothing_in_either_channel(
        monkeypatch):
    """THE PAIR FOR IT, and the one that matters most. The cheapest way to stop
    the 502s is to weaken the guard; that would re-open #87 and #98 for every
    tier. A reply with no content AND no side channel, tokens billed, is still
    a wedge."""
    ob = _install(monkeypatch, [_line(content=""),
                               _line(content="", done=True)])
    with pytest.raises(WedgedBackendError):
        asyncio.run(_drain_entry(ob.ollama_chat_completion(
            [{"role": "user", "content": "hi"}], _a_tier(), stream=True)))
