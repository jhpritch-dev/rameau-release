# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc15): the N1 confirming review's non-blocking findings.

F1  AUTOPILOT: a leg counted against the egress hold must have a future behind it. If building the leg's spec
    or submitting it raises, the count is undone -- otherwise the release is deferred forever, the graph stays
    held and the global hold probe keeps tracing blocked for every later run.
F2  offline, `getaddrinfo("x.localhost", "http")` answers the service's port (80), not 0, still without
    reaching the resolver. A numeric port is unchanged; an unknown service name raises gaierror.
F3  holds are counted per graph id: a second hold on an id whose earlier release is still pending is not
    dropped when that earlier run's last late leg finishes.
"""
import os
import socket
import sys
import time
import types
import uuid

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://rc15.invalid"

import transport_guard as tg


class _Returned(Exception):
    pass


def _base(monkeypatch):
    import autopilot_graph as ag
    import subtask_graph as sg

    monkeypatch.setitem(sys.modules, "main", types.SimpleNamespace(_air_gapped=lambda: False))
    monkeypatch.delenv("BIFROST_AIR_GAPPED", raising=False)
    monkeypatch.setattr(ag, "SUBTASK_WALL_CLOCK_TIMEOUT", 0.3)
    monkeypatch.setattr(ag, "_update_job_registry", lambda *a, **k: None)
    monkeypatch.setattr(ag, "_run_subtask_with_semaphore",
                        lambda spec: types.SimpleNamespace(status="FAILED", cloud_cost_usd=0.0,
                                                           escalation_artifact={}))
    return ag, sg


def _invoke_with(ag, n_legs):
    def fake_invoke(initial, config=None):
        gid = initial["graph_id"]
        subtasks = {f"s{i}": types.SimpleNamespace(subtask_id=f"s{i}", dependencies=[], assigned_tier="2.5",
                                                   graph_id=gid, think=False) for i in range(n_legs)}
        ag.fan_out_node({"subtasks": subtasks, "dag_edges": {}, "graph_id": gid, "original_prompt": "x"})
        raise _Returned(gid)
    return fake_invoke


def _state(sg, gid):
    return (sg.graph_hold(gid), sg._HELD_LEGS.get(gid), gid in sg._RELEASE_PENDING, sg._any_graph_held())


def _scrub(sg, gid):
    with sg._EGRESS_HELD_LOCK:
        sg._HELD_LEGS.pop(gid, None)
        sg._RELEASE_PENDING.discard(gid)
        sg._EGRESS_HELD_GRAPHS.pop(gid, None)
        getattr(sg, "_HOLD_REFS", {}).pop(gid, None)


# ---------------------------------------------------------------------------------------------------------------
# F1 -- a counted leg always has a future behind it
# ---------------------------------------------------------------------------------------------------------------
def test_f1_spec_builder_raising_leaves_no_hold(monkeypatch):
    ag, sg = _base(monkeypatch)
    real = ag._with_dep_context
    calls = {"n": 0}

    def flaky(spec, completed):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("model_copy failed")
        return real(spec, completed)

    gid = "g-rc15-f1-spec-%s" % uuid.uuid4().hex[:8]
    monkeypatch.setattr(ag, "_with_dep_context", flaky)
    monkeypatch.setattr(ag.autopilot_graph, "invoke", _invoke_with(ag, 3))
    with pytest.raises(ValueError):
        ag.run_autopilot("p", egress_hold="directive", graph_id=gid)
    time.sleep(1.0)
    got = _state(sg, gid)
    _scrub(sg, gid)
    assert got == (None, None, False, False), "LEAK: hold=%r legs=%r pending=%r any_held=%r" % got


def test_f1_submit_raising_leaves_no_hold(monkeypatch):
    ag, sg = _base(monkeypatch)
    real_tpe = ag.ThreadPoolExecutor

    class FlakyExecutor(real_tpe):
        n = 0

        def submit(self, fn, *a, **k):
            FlakyExecutor.n += 1
            if FlakyExecutor.n == 2:
                raise RuntimeError("cannot schedule new futures")
            return super().submit(fn, *a, **k)

    gid = "g-rc15-f1-submit-%s" % uuid.uuid4().hex[:8]
    monkeypatch.setattr(ag, "ThreadPoolExecutor", FlakyExecutor)
    monkeypatch.setattr(ag.autopilot_graph, "invoke", _invoke_with(ag, 3))
    with pytest.raises(RuntimeError):
        ag.run_autopilot("p", egress_hold="directive", graph_id=gid)
    time.sleep(1.0)
    got = _state(sg, gid)
    _scrub(sg, gid)
    assert got == (None, None, False, False), "LEAK: hold=%r legs=%r pending=%r any_held=%r" % got


def test_f1_the_normal_path_still_counts_and_releases(monkeypatch):
    # control for the two tests above: with nothing raising, the graph is held while it runs and clean after
    ag, sg = _base(monkeypatch)
    seen = []
    monkeypatch.setattr(ag, "_run_subtask_with_semaphore",
                        lambda spec: (seen.append(sg.graph_hold(spec.graph_id)),
                                      types.SimpleNamespace(status="FAILED", cloud_cost_usd=0.0,
                                                            escalation_artifact={}))[1])
    gid = "g-rc15-f1-ok-%s" % uuid.uuid4().hex[:8]
    monkeypatch.setattr(ag.autopilot_graph, "invoke", _invoke_with(ag, 3))
    with pytest.raises(_Returned):
        ag.run_autopilot("p", egress_hold="directive", graph_id=gid)
    time.sleep(1.0)
    got = _state(sg, gid)
    _scrub(sg, gid)
    assert seen and all(h is not None for h in seen), seen
    assert got == (None, None, False, False), got


# ---------------------------------------------------------------------------------------------------------------
# F2 -- a service-name port on a *.localhost name
# ---------------------------------------------------------------------------------------------------------------
pytestmark_f2 = pytest.mark.outbound_exempt("rc15: resolves *.localhost names under a forced offline guard")


@pytest.fixture
def offline(monkeypatch):
    tg.install()
    state = {"offline": True}
    monkeypatch.setattr(tg, "_active_probe", lambda: state["offline"])
    monkeypatch.setattr(tg, "_allow_provider", lambda: [])
    monkeypatch.delenv("BIFROST_TRANSPORT_GUARD_FORCE", raising=False)
    monkeypatch.delenv("BIFROST_OFFLINE_ALLOW_HOSTS", raising=False)
    return state


def _http_port():
    try:
        return socket.getservbyname("http", "tcp")
    except OSError:
        pytest.skip("this platform has no services entry for http")


@pytestmark_f2
def test_f2_service_name_port_is_resolved(offline):
    want = _http_port()
    res = socket.getaddrinfo("svc-%s.localhost" % uuid.uuid4().hex[:8], "http", socket.AF_INET, socket.SOCK_STREAM)
    assert {info[4] for info in res} == {("127.0.0.1", want)}, res


@pytestmark_f2
@pytest.mark.parametrize("port", [8080, "8080", b"8080"])
def test_f2_numeric_port_unchanged(offline, port):
    res = socket.getaddrinfo("num.localhost", port, socket.AF_INET, socket.SOCK_STREAM)
    assert {info[4] for info in res} == {("127.0.0.1", 8080)}, res


@pytestmark_f2
def test_f2_none_port_is_zero_and_unknown_service_raises(offline):
    res = socket.getaddrinfo("none.localhost", None, socket.AF_INET, socket.SOCK_STREAM)
    assert {info[4] for info in res} == {("127.0.0.1", 0)}, res
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("bad.localhost", "no-such-service-rc15", socket.AF_INET, socket.SOCK_STREAM)


@pytestmark_f2
def test_f2_still_answered_locally(offline, monkeypatch):
    # As in rc14's N4 test: the test netguard (conftest) refuses any resolution of a loopback name, so an answer at
    # all proves the guard built it. Here we also observe the builder directly, and that the service name was looked
    # up in the services database (getservbyname), not through getaddrinfo.
    built, svc = [], []
    real_build, real_svc = tg._loopback_addrinfo, socket.getservbyname
    monkeypatch.setattr(tg, "_loopback_addrinfo", lambda *a, **k: built.append(a) or real_build(*a, **k))
    monkeypatch.setattr(socket, "getservbyname", lambda *a: svc.append(a) or real_svc(*a))
    res = socket.getaddrinfo("spy-%s.localhost" % uuid.uuid4().hex[:8], "http", socket.AF_INET, socket.SOCK_STREAM)
    assert len(built) == 1, "the guard must answer the *.localhost name itself"
    assert svc and svc[0][0] == "http", svc
    assert {info[4][0] for info in res} == {"127.0.0.1"}, res


# ---------------------------------------------------------------------------------------------------------------
# F3 -- holds are counted per graph id
# ---------------------------------------------------------------------------------------------------------------
def test_f3_reused_id_hold_survives_the_earlier_runs_last_leg():
    import subtask_graph as sg
    gid = "g-rc15-f3-%s" % uuid.uuid4().hex[:8]
    try:
        sg.hold_graph_local(gid, "directive")        # run 1
        sg.leg_enter(gid)                            # run 1 has a late leg still running
        sg.release_graph_hold(gid)                   # run 1 returns: release deferred
        assert sg.graph_hold(gid) is not None
        sg.hold_graph_local(gid, "directive")        # run 2 reuses the id while run 1's release is pending
        sg.leg_exit(gid)                             # run 1's last late leg finishes
        assert sg.graph_hold(gid) is not None, "run 2's hold was dropped by run 1's last leg"
        sg.release_graph_hold(gid)                   # run 2 returns, nothing in flight
        assert sg.graph_hold(gid) is None
        assert _state(sg, gid) == (None, None, False, False)
    finally:
        _scrub(sg, gid)


def test_f3_single_hold_release_unchanged():
    # control: one hold, one release, no legs -- released at once, as before
    import subtask_graph as sg
    gid = "g-rc15-f3c-%s" % uuid.uuid4().hex[:8]
    try:
        sg.hold_graph_local(gid, "directive")
        assert sg.graph_hold(gid) is not None
        sg.release_graph_hold(gid)
        assert _state(sg, gid) == (None, None, False, False)
    finally:
        _scrub(sg, gid)
