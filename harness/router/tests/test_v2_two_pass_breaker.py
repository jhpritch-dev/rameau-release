# SPDX-License-Identifier: Apache-2.0
"""v1.2: the TWO_PASS cloud review leg reads and feeds the shared cloud breaker.

Before v1.2 strategies.two_pass_stream refused a cloud review on the egress hold and the air gap but
never read the breaker, and a cloud failure on that leg never counted against it. Every backend is a
stub; no network call is made. Each defect case has a CONTROL that behaves the same before and after.
"""
import asyncio

import pytest

import egress_guard
import strategies


def _sse_gen(text):
    async def gen():
        yield strategies.make_sse_chunk(text)
        yield strategies.make_sse_chunk("", finish_reason="stop")
        yield "data: [DONE]\n\n"
    return gen()


class _Cloud:
    def __init__(self, exc=None):
        self.n = 0
        self.exc = exc

    async def __call__(self, *a, **kw):
        self.n += 1
        if self.exc is not None:
            raise self.exc
        return _sse_gen("cloud review text")


@pytest.fixture
def two_pass(monkeypatch):
    brk = egress_guard.CloudBreaker()
    monkeypatch.setattr(egress_guard, "CLOUD_BREAKER", brk)

    async def draft(*a, **kw):
        return _sse_gen("local draft text")

    monkeypatch.setattr(strategies, "ollama_chat_completion", draft)
    monkeypatch.setattr(strategies, "confidence_gate", lambda *a, **k: (True, "forced_by_test"))
    monkeypatch.setattr(strategies, "get_review_target", lambda band: ("cloud", "openrouter", "m:free"))
    monkeypatch.setattr(strategies.airgap, "air_gapped", lambda: False)
    cloud = _Cloud()
    monkeypatch.setattr(strategies, "openai_compat_chat_completion", cloud)
    return brk, cloud, monkeypatch


def _run(**kw):
    async def go():
        out = []
        async for c in strategies.two_pass_stream(
                messages=[{"role": "user", "content": "explain tcp"}],
                band=strategies.ComplexityBand.COMPLEX, local_tier=strategies.Tier.T2, **kw):
            out.append(c)
        return "".join(out)
    return asyncio.run(go())


def _open(brk):
    for _ in range(brk.fail_threshold):
        brk.record_failure()
    assert brk.state == "open"


def test_control_cloud_review_runs_when_nothing_holds(two_pass):
    brk, cloud, _ = two_pass
    out = _run()
    assert cloud.n == 1 and "cloud review text" in out
    assert brk.state == "closed"


def test_open_breaker_refuses_the_cloud_review(two_pass):
    brk, cloud, _ = two_pass
    _open(brk)
    out = _run()
    assert cloud.n == 0, "the cloud reviewer was called through an OPEN breaker"
    assert "Cloud review refused: the cloud breaker is open" in out
    assert "local draft text" in out and out.rstrip().endswith("data: [DONE]")


def test_cloud_failure_feeds_the_breaker(two_pass):
    brk, _, mp = two_pass
    bad = _Cloud(exc=RuntimeError("stub cloud failure"))
    mp.setattr(strategies, "openai_compat_chat_completion", bad)
    for _ in range(brk.fail_threshold):
        _run()
    assert bad.n == brk.fail_threshold
    assert brk.state == "open"


def test_a_cloud_success_closes_a_half_open_breaker(two_pass):
    brk, cloud, _ = two_pass
    brk.cooldown_s = 0.0          # an open breaker allows one half-open probe immediately
    _open(brk)
    out = _run()
    assert cloud.n == 1 and "cloud review text" in out
    assert brk.state == "closed"


def test_an_empty_cloud_answer_does_not_close_a_half_open_breaker(two_pass):
    brk, _, mp = two_pass
    brk.cooldown_s = 0.0
    _open(brk)

    async def empty(*a, **kw):
        return _sse_gen("")

    mp.setattr(strategies, "openai_compat_chat_completion", empty)
    _run()
    assert brk.state != "closed", "an empty cloud answer closed the breaker"


def test_control_local_review_ignores_the_breaker(two_pass):
    brk, cloud, mp = two_pass
    mp.setattr(strategies, "get_review_target",
               lambda band: ("local", strategies.Tier.T2_5_SOLO.value, None))
    _open(brk)
    out = _run()
    assert cloud.n == 0 and "refused" not in out and "local draft text" in out


def test_control_egress_hold_still_refuses_first(two_pass):
    brk, cloud, _ = two_pass
    out = _run(egress_hold="privacy:TERM")
    assert cloud.n == 0
    assert "held local" in out and "breaker" not in out
    assert brk.state == "closed"


def test_control_an_egress_leak_refusal_is_not_a_cloud_failure(two_pass):
    """Our own gate refusing a payload is a policy decision; it must not open the breaker."""
    brk, _, mp = two_pass
    mp.setattr(strategies, "openai_compat_chat_completion", _Cloud())

    def refuse(messages):
        raise egress_guard.EgressLeakRefused(["TEST"])

    mp.setattr(egress_guard, "gate_cloud_payload", refuse)
    for _ in range(brk.fail_threshold + 1):
        out = _run()
        assert "Review failed" in out
    assert brk.state == "closed"
