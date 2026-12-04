# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc13): a TCP sendto / sendmsg that names a destination is checked like connect.

On Linux, `sendto(data, MSG_FASTOPEN, address)` on an unconnected TCP socket opens the connection as it sends; the
guard wrapped connect and connect_ex only, so offline it went out (measured in the image with --network none:
ENETUNREACH from the kernel, no refusal from the guard). The flag is irrelevant to the check: a TCP send with a
destination is refused offline before the OS sees it. UDP sendto stays a documented blind spot.

Targets are TEST-NET-1 (192.0.2.1) only; offline the guard refuses before any packet leaves.
"""
import socket

import pytest

pytestmark = pytest.mark.outbound_exempt("rc13: planted TCP sendto / sendmsg to TEST-NET-1 (the positive controls)")

import transport_guard as tg

TARGET = ("192.0.2.1", 443)


@pytest.fixture
def mode(monkeypatch):
    tg.install()
    state = {"offline": True}
    monkeypatch.setattr(tg, "_active_probe", lambda: state["offline"])
    monkeypatch.setattr(tg, "_allow_provider", lambda: [])
    monkeypatch.delenv("BIFROST_TRANSPORT_GUARD_FORCE", raising=False)
    monkeypatch.delenv("BIFROST_OFFLINE_ALLOW_HOSTS", raising=False)
    return state


def _attempt(call):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.0)
    try:
        call(s)
    except Exception as e:  # noqa: BLE001
        return e
    finally:
        s.close()
    return None


def _flag():
    return getattr(socket, "MSG_FASTOPEN", 0)


def test_tcp_sendto_with_destination_refused_offline(mode):
    e = _attempt(lambda s: s.sendto(b"x", _flag(), TARGET))
    assert isinstance(e, tg.OfflineNoOutbound), repr(e)
    e = _attempt(lambda s: s.sendto(b"x", TARGET))
    assert isinstance(e, tg.OfflineNoOutbound), repr(e)


@pytest.mark.skipif(not hasattr(socket.socket, "sendmsg"), reason="no sendmsg on this platform")
def test_tcp_sendmsg_with_destination_refused_offline(mode):
    e = _attempt(lambda s: s.sendmsg([b"x"], [], _flag(), TARGET))
    assert isinstance(e, tg.OfflineNoOutbound), repr(e)


def test_online_control_is_not_refused_by_the_guard(mode):
    # online the guard stays out of the way: whatever the OS answers, it is not the guard's refusal
    mode["offline"] = False
    e = _attempt(lambda s: s.sendto(b"x", 0, TARGET))
    assert not isinstance(e, tg.OfflineNoOutbound), repr(e)


def test_a_send_without_a_destination_is_not_judged(mode):
    # no destination: nothing to connect to, so the wrapper passes it through (the OS binding answers)
    e = _attempt(lambda s: s.sendto(b"x"))
    assert not isinstance(e, tg.OfflineNoOutbound), repr(e)
