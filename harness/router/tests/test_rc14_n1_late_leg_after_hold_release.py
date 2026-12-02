"""rc14 (review B, N1): a leg still running after its wave timed out must not reach a cloud tier
once run_autopilot has returned.

The path, read in the code:
  * run_autopilot(egress_hold=...) holds the graph, runs it, and releases the hold in `finally`
    as soon as the inner call returns;
  * fan_out_node arms as_completed(timeout=SUBTASK_WALL_CLOCK_TIMEOUT) and, on timeout, calls
    executor.shutdown(wait=False, cancel_futures=True) -- a RUNNING leg keeps running;
  * that leg's next attempt goes through subtask_graph._call_tier -> cloud_leg_refusal, whose
    only per-request gate is graph_hold(graph_id).

This test drives the REAL run_autopilot wrapper, the REAL fan_out_node wave (timeout and
shutdown) and the REAL _call_tier / cloud_leg_refusal. What is mocked: the leg's slow local
attempt (a sleep) and the escalation step that chooses the free cloud tier (the JARVIS COMPLEX
cascade is [2, 2.5, 3-claude, 3-synthesis, 3-coder-super]; paid legs are off by default, so the
first cloud tier a leg can be sent to is 3-synthesis), plus the OpenRouter backend (records
calls; no network).
"""
import asyncio
import os
import sys
import threading
import time
import types

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://n1-probe.invalid"

N_LEGS = 6          # > 4 workers, so one leg queues behind the others
WAVE_TIMEOUT = 0.3  # stands in for SUBTASK_WALL_CLOCK_TIMEOUT (720 s)
LOCAL_ATTEMPT = 0.7  # the slow local attempt, longer than the wave timeout
SETTLE = 2.0


class _Sentinel(Exception):
    pass


def _setup(monkeypatch, *, release_noop=False, hold_check_removed=False):
    import autopilot_graph as ag
    import subtask_graph as sg
    import backends.openai_compat as oc
    import free_tier_budget

    monkeypatch.setitem(sys.modules, "main", types.SimpleNamespace(_air_gapped=lambda: False))
    monkeypatch.delenv("BIFROST_AIR_GAPPED", raising=False)
    monkeypatch.setattr(ag, "SUBTASK_WALL_CLOCK_TIMEOUT", WAVE_TIMEOUT)
    monkeypatch.setattr(ag, "_update_job_registry", lambda *a, **k: None)
    monkeypatch.setattr(free_tier_budget, "get_budget", lambda: None)

    events = {"cloud": [], "released_at": None, "refused": []}
    lock = threading.Lock()

    async def fake_oc(**kw):
        with lock:
            events["cloud"].append((time.monotonic(), kw.get("model")))
        return {"choices": [{"message": {"content": "done"}}], "usage": {"total_tokens": 2}}

    monkeypatch.setattr(oc, "openai_compat_chat_completion", fake_oc)

    real_release = sg.release_graph_hold

    def tracking_release(gid):
        events["released_at"] = time.monotonic()
        events["gid"] = gid
        if not release_noop:
            real_release(gid)

    monkeypatch.setattr(sg, "release_graph_hold", tracking_release)
    if hold_check_removed:
        monkeypatch.setattr(sg, "graph_hold", lambda gid: None)

    def fake_leg(spec):
        time.sleep(LOCAL_ATTEMPT)                       # slow local attempt; the wave times out
        out = asyncio.run(sg._call_tier("3-synthesis",  # escalation: next tier in the cascade
                                        [{"role": "user", "content": "summarise the attached notes"}],
                                        graph_id=spec.graph_id))
        if out[0] == "":
            events["refused"].append(spec.subtask_id)
        return types.SimpleNamespace(status="FAILED", cloud_cost_usd=0.0, escalation_artifact={})

    monkeypatch.setattr(ag, "_run_subtask_with_semaphore", fake_leg)

    def fake_invoke(initial, config=None):
        gid = initial["graph_id"]
        subtasks = {
            f"s{i}": types.SimpleNamespace(subtask_id=f"s{i}", dependencies=[], assigned_tier="2.5",
                                           graph_id=gid, think=False)
            for i in range(N_LEGS)
        }
        ag.fan_out_node({"subtasks": subtasks, "dag_edges": {}, "graph_id": gid, "original_prompt": "x"})
        raise _Sentinel("graph returned")               # the hold is released right after this

    monkeypatch.setattr(ag.autopilot_graph, "invoke", fake_invoke)
    return ag, events


def _run(ag, events):
    with pytest.raises(_Sentinel):
        ag.run_autopilot("summarise the attached notes", egress_hold="directive")
    time.sleep(SETTLE)                                  # let the orphaned legs finish
    rel = events["released_at"]
    after = [c for c in events["cloud"] if rel is not None and c[0] >= rel]
    return after


def test_no_cloud_leg_after_a_held_graph_returns(monkeypatch):
    """THE GUARANTEE: a held graph sends nothing to a cloud tier, before or after it returns."""
    ag, events = _setup(monkeypatch)
    after = _run(ag, events)
    assert events["cloud"] == [], (
        f"G-LOCAL broken: {len(events['cloud'])} cloud dispatch(es) from a held graph, "
        f"{len(after)} after the hold was released")


def test_control_hold_kept_refuses_every_late_leg(monkeypatch):
    """Control: with the release suppressed, the same late legs are all refused -- so any cloud call
    in the test above comes from the release timing, not from the leg path."""
    import subtask_graph as sg
    ag, events = _setup(monkeypatch, release_noop=True)
    try:
        _run(ag, events)
        assert events["cloud"] == []
        assert len(events["refused"]) >= 1
    finally:
        # rc15: this control never releases its hold by design; drop it so it cannot leak into later tests
        # (a leaked hold keeps the global hold probe True, and tracing blocked, for the rest of the session)
        gid = events.get("gid")
        if gid:
            with sg._EGRESS_HELD_LOCK:
                sg._EGRESS_HELD_GRAPHS.pop(gid, None)
                sg._HELD_LEGS.pop(gid, None)
                sg._RELEASE_PENDING.discard(gid)
                getattr(sg, "_HOLD_REFS", {}).pop(gid, None)
            sg._offline_guard.tracing_blocked()


def test_control_recorder_sees_a_cloud_call(monkeypatch):
    """Positive control: with the hold check removed, the recorder sees the legs' cloud calls, so the
    assertion in the guarantee test can fail."""
    ag, events = _setup(monkeypatch, hold_check_removed=True)
    _run(ag, events)
    assert len(events["cloud"]) >= 1


def test_the_hold_is_released_once_the_late_legs_finish(monkeypatch):
    """The deferred release completes: no hold and no leg count is left behind for the graph."""
    import subtask_graph as sg
    ag, events = _setup(monkeypatch)
    _run(ag, events)
    gid = events["gid"]
    assert sg.graph_hold(gid) is None
    assert gid not in sg._HELD_LEGS and gid not in sg._RELEASE_PENDING
