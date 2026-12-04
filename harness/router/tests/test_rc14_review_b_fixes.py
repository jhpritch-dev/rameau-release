# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc14): review B's non-blocking findings.

N2  three common credential forms are neither claimed nor held -- pinned as known misses (README "Known misses").
N4  offline, a `*.localhost` name is answered as loopback without reaching the resolver (no DNS side channel), and
    nothing it resolves to joins the allowed addresses. `localhost` itself is unchanged.
(N5 -- /fleet/load needs the control token -- is in test_rc14_fleet_load_control.py.)
"""
import socket
import uuid

import pytest

import privacy_filter as pf
import transport_guard as tg

V = "Qx7" + "havoK3nQ9vLp2Xw8RtY5mZa"


def U(t):
    return [{"role": "user", "content": t}]


# ---------------------------------------------------------------------------------------------------------------
# N2 -- pinned known misses
# ---------------------------------------------------------------------------------------------------------------
N2_MISSES = [
    "env:\n  - name: DB_PASSWORD\n    value: %s" % V,             # Kubernetes container env form
    "setx API_TOKEN %s" % V,                                     # Windows setx
    '<add key="password" value="%s"/>' % V,                      # .NET XML appSettings
]


def test_rc14_known_misses_pinned():
    for t in N2_MISSES:
        assert pf.private_kinds(U(t)) == [], t


def test_rc14_known_miss_controls_with_a_claimed_shape_still_hold():
    # the same values in a claimed shape still hold -- the pins above are about the FORM, not the value
    for t in ["DB_PASSWORD=%s" % V, 'password = "%s"' % V]:
        assert pf.private_kinds(U(t)) != [], t


# ---------------------------------------------------------------------------------------------------------------
# N4 -- *.localhost never reaches the resolver offline
# ---------------------------------------------------------------------------------------------------------------
pytestmark_n4 = pytest.mark.outbound_exempt("rc14: resolves *.localhost names under a forced offline guard")


@pytest.fixture
def offline(monkeypatch):
    tg.install()
    state = {"offline": True}
    monkeypatch.setattr(tg, "_active_probe", lambda: state["offline"])
    monkeypatch.setattr(tg, "_allow_provider", lambda: [])
    monkeypatch.delenv("BIFROST_TRANSPORT_GUARD_FORCE", raising=False)
    monkeypatch.delenv("BIFROST_OFFLINE_ALLOW_HOSTS", raising=False)
    return state


@pytest.mark.parametrize("name", ["data.localhost", "A.B.LOCALHOST.", b"x.localhost"])
def test_helper_recognises_localhost_subdomains(name):
    h = name.decode() if isinstance(name, bytes) else name
    assert tg._is_localhost_subdomain(h)


@pytest.mark.parametrize("name", ["localhost", "localhost.example", "notlocalhost", "example.com", "127.0.0.1"])
def test_helper_rejects_other_names(name):
    assert not tg._is_localhost_subdomain(name)


@pytestmark_n4
def test_offline_localhost_subdomain_answers_loopback_without_dns(offline):
    # The test netguard (conftest) refuses any resolution of a loopback name, so getting an answer back at all proves
    # the guard answered the name itself, without a resolver; the address set proves nothing else was returned.
    name = "rc14-n4-%s.localhost" % uuid.uuid4().hex[:12]
    before = set(tg._allowed_ips)
    res = socket.getaddrinfo(name, 80, socket.AF_INET, socket.SOCK_STREAM)
    addrs = {info[4][0] for info in res}
    assert addrs == {"127.0.0.1"}, addrs
    assert set(tg._allowed_ips) == before, "a *.localhost answer must not widen the allowed addresses"


def test_online_localhost_subdomain_is_not_rewritten(offline, monkeypatch):
    # Online the guard stays out of the way: the local answer is built only offline. Observed directly (the builder
    # is called or not), so the result does not depend on how this platform's resolver treats *.localhost.
    calls = []
    real = tg._loopback_addrinfo
    monkeypatch.setattr(tg, "_loopback_addrinfo", lambda *a, **k: calls.append(a) or real(*a, **k))
    socket.getaddrinfo("rc14-offline.localhost", 80, socket.AF_INET, socket.SOCK_STREAM)
    assert len(calls) == 1, "control: offline, the guard answers the name itself"
    offline["offline"] = False
    try:
        socket.getaddrinfo("rc14-online.localhost", 80, socket.AF_INET, socket.SOCK_STREAM)
    except Exception:  # noqa: BLE001 -- the platform resolver (or the test netguard) may refuse it; either is fine
        pass
    assert len(calls) == 1, "online, the guard must not answer *.localhost itself"


def test_loopback_addrinfo_shapes():
    assert tg._loopback_addrinfo(80, socket.AF_INET, socket.SOCK_STREAM) == [
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 80))]
    assert tg._loopback_addrinfo("443", socket.AF_INET6, socket.SOCK_STREAM)[0][4] == ("::1", 443, 0, 0)
    assert len(tg._loopback_addrinfo(None)) == 2
