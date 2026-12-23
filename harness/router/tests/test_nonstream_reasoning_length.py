# SPDX-License-Identifier: Apache-2.0
"""The NON-STREAM twins of the stream length cases.

tests/test_stream_reasoning_promotion.py::test_truncated_mid_thinking_still_delivers_empty_content
holds on the STREAM path: a reply cut at finish_reason "length"
while still thinking delivers EMPTY content and "length", never its chain-of-thought dressed
up as an answer. Before v1.2 the non-stream path did the opposite:
reasoning_coalesce.coalesce_reasoning_into_content promoted the side channel into empty
content whatever the finish_reason, so the same reply was CoT-as-answer at stream=False.
OpenRouter documents that shape (finish_reason "length", empty content, text in
message.reasoning); ollama's non-stream builder carries it in message.thinking.

WHY IN PAIRS. Each length case is paired with a control that must come out the other way:
a reply that STOPPED with an all-reasoning body is still promoted (the #98 parity fix), a
real (cut) answer at "length" passes through untouched, and a short content equal to a
short side channel is below the CoT floor and passes through.
"""
import copy

import pytest

from degenerate import check_openai_response
from reasoning_coalesce import coalesce_reasoning_into_content

COT = ("Thinking Process:\n\n1. The user wants a numbered plan. 2. I should "
       "enumerate the steps before answering.")


def _resp(content, finish, field="reasoning", side=COT):
    msg = {"role": "assistant", "content": content}
    if side is not None:
        msg[field] = side
    return {"choices": [{"index": 0, "message": msg, "finish_reason": finish}],
            "usage": {"prompt_tokens": 764, "completion_tokens": 218,
                      "total_tokens": 982}}


def _run(r):
    out = coalesce_reasoning_into_content(copy.deepcopy(r))
    c0 = out["choices"][0]
    return out, c0["message"].get("content"), c0.get("finish_reason")


# ---------------------------------------------------------------------------
# The non-stream twins of test_truncated_mid_thinking_still_delivers_empty_content
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field", ["reasoning", "thinking"])
def test_nonstream_truncated_mid_thinking_delivers_empty_content(field):
    """OpenRouter's documented shape (reasoning) and ollama's (thinking): empty content,
    finish "length". The side channel must NOT be promoted."""
    out, content, finish = _run(_resp("", "length", field=field))
    assert content == "", content
    assert COT not in (content or "")
    assert finish == "length", finish
    assert not out.get("_bifrost_reasoning_promoted")
    assert out.get("usage") is not None, "usage was lost"


def test_nonstream_truncated_content_equal_to_side_channel_is_emptied():
    """A backend that re-emits the CoT verbatim as content at "length" (the shape
    degenerate.content_is_cot catches on the stream path) must deliver empty content."""
    out, content, finish = _run(_resp(COT, "length"))
    assert content == "", content
    assert finish == "length", finish


def test_nonstream_truncated_empty_reply_passes_the_wedge_check():
    """Empty content + "length" is TRUNCATED, not WEDGED (degenerate.wedge_reason): the
    caller receives the backend's own "length" and no WedgedBackendError."""
    out, content, finish = _run(_resp("", "length"))
    check_openai_response(out, endpoint="test", model="m", empty_is_wedged=True)


# ---------------------------------------------------------------------------
# controls -- each must come out the OTHER way
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field", ["reasoning", "thinking"])
def test_nonstream_all_reasoning_reply_that_stopped_is_still_promoted(field):
    out, content, finish = _run(_resp("", "stop", field=field))
    assert content == COT, content
    assert finish == "stop", finish
    assert out.get("_bifrost_reasoning_promoted")


def test_nonstream_real_cut_answer_at_length_is_untouched():
    out, content, finish = _run(_resp("Red, blue and", "length"))
    assert content == "Red, blue and", content
    assert finish == "length", finish


def test_nonstream_short_content_equal_to_short_side_channel_is_below_the_floor():
    out, content, finish = _run(_resp("PONG", "length", side="PONG"))
    assert content == "PONG", content
