# SPDX-License-Identifier: Apache-2.0
"""Test-time guard: refuse connections to a LOCAL ollama port, so an unstubbed backend call fails
loudly instead of quietly loading a model on the developer's machine.

WHY. The suite is meant to be network-free -- every backend is a recorder or a MockTransport. A
test that stubs the dispatcher but not a strategy's own backend call (the TWO_PASS draft calls
the ollama helper directly) passes ANYWAY on a machine with no ollama, because the call fails and
the code falls back. On a machine that DOES run ollama the same call succeeds: it loads a model,
evicts whatever was resident, and the test still passes. Measured: one such test swapped a 7B
coder model into a developer's ollama seven times in one afternoon, and nothing in the test
output said so. A loopback connection to the ollama port range is therefore never legitimate in
this suite; this makes it an error.

Covered: socket.connect / connect_ex (every sync client), socket.getaddrinfo (host names, which
every async client resolves first), and the asyncio event loops' sock_connect (async clients given
a literal IP skip getaddrinfo, and the Windows proactor loop does not call socket.connect).

install() is idempotent. The root conftest.py installs it for the in-process suite; tests that
run code in a SUBPROCESS must install it there too (see services/router/tests).
"""
import asyncio
import socket

PORTS = range(11434, 11439)
HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "ip6-localhost"}


class LocalOllamaRefused(ConnectionRefusedError):
    pass


def _check(host, port):
    try:
        port = int(port)
    except (TypeError, ValueError):
        return
    h = str(host or "").strip("[]").lower()
    if port in PORTS and (h in HOSTS or h.startswith("127.")):
        raise LocalOllamaRefused(
            "netguard: test tried to connect to %s:%d (a local ollama port). Stub the backend call "
            "or point the tier at http://ollama.invalid:%d." % (h, port, port))


def _addr(address):
    if isinstance(address, tuple) and len(address) >= 2:
        _check(address[0], address[1])


def install():
    if getattr(socket, "_rameau_netguard", False):
        return
    _connect, _connect_ex, _gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def connect(self, address):
        _addr(address)
        return _connect(self, address)

    def connect_ex(self, address):
        _addr(address)
        return _connect_ex(self, address)

    def getaddrinfo(host, port, *a, **k):
        _check(host, port)
        return _gai(host, port, *a, **k)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo

    loops = [asyncio.BaseEventLoop]
    try:
        from asyncio import proactor_events
        loops.append(proactor_events.BaseProactorEventLoop)
    except ImportError:  # pragma: no cover - non-Windows builds still ship it, but be safe
        pass
    from asyncio import selector_events
    loops.append(selector_events.BaseSelectorEventLoop)
    for cls in loops:
        orig = cls.__dict__.get("sock_connect")
        if orig is None:
            continue

        def _wrap(orig):
            async def sock_connect(self, sock, address):
                _addr(address)
                return await orig(self, sock, address)
            return sock_connect
        cls.sock_connect = _wrap(orig)
    socket._rameau_netguard = True
