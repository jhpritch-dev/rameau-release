# SPDX-License-Identifier: Apache-2.0
"""Test-time guard: refuse connections to a LOCAL service, so an unstubbed backend call fails
loudly instead of quietly reaching something real on the developer's machine or network.

WHY. The suite is meant to be network-free -- every backend is a recorder or a MockTransport. A
test that stubs the dispatcher but not a strategy's own backend call (the TWO_PASS draft calls
the ollama helper directly) passes ANYWAY on a machine with no ollama, because the call fails and
the code falls back. On a machine that DOES run ollama the same call succeeds: it loads a model,
evicts whatever was resident, and the test still passes. Measured: one such test swapped a 7B
coder model into a developer's ollama seven times in one afternoon, and nothing in the test
output said so.

WHAT IS REFUSED (v1.1-rc3, review 2 SF7 -- rc2 covered loopback ports 11434-11438 only):
  * a loopback address (127.0.0.0/8, ::1, ::ffff:127.0.0.1, localhost, 0.0.0.0) on any port below
    32768 -- every service a router config names lives there (ollama 11434-11438, llama-server
    8003, n8n 5678, the KB 8091, ...).
  * v1.1.0 (rc5, review 4 NIT): a loopback address on a port at or above 32768 too, UNLESS a socket
    in THIS process is listening on it. That range is the OS's ephemeral range, which asyncio's own
    self-pipe (socket.socketpair on Windows) and any in-process test server bound to port 0 use --
    both listen in this process, so they still connect; a service another process runs on a high
    port (a developer's model server on 50000, say) is refused.
  * a private, carrier-grade-NAT, link-local or unique-local address, and this machine's own
    host name and addresses, on ANY port -- a LAN service is never a legitimate test target.
Anything else (public names, `*.invalid`, which never resolve) is left alone.

Covered: socket.connect / connect_ex (every sync client), socket.getaddrinfo (host names, which
every async client resolves first), and the asyncio event loops' sock_connect (async clients given
a literal IP skip getaddrinfo, and the Windows proactor loop does not call socket.connect).

install() is idempotent. The root conftest.py installs it for the in-process suite; tests that
run code in a SUBPROCESS must install it there too (see services/router/tests and
harness/router/tests/test_logging_config.py).
"""
import asyncio
import ipaddress
import socket

EPHEMERAL_FLOOR = 32768
LOCAL_NAMES = {"localhost", "ip6-localhost", "ip6-loopback", "0.0.0.0", "::"}
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # rameau-scan: allow cgnat-literal -- the range the guard refuses
_OWN: set = set()          # this machine's host name(s) and addresses, filled by install()
_LISTENING: set = set()    # loopback ports a socket in THIS process listens on (filled by listen())


class LocalServiceRefused(ConnectionRefusedError):
    pass


LocalOllamaRefused = LocalServiceRefused   # rc2 name, kept for existing tests


def _classify(host: str):
    """'loopback' | 'lan' | None for a host string (a literal address or a name)."""
    h = str(host or "").strip().strip("[]").lower()
    if not h:
        return None
    if "%" in h:
        h = h.split("%", 1)[0]            # IPv6 scope id
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        if h in LOCAL_NAMES:
            return "loopback"
        if h in _OWN or h.endswith((".local", ".lan", ".internal", ".home.arpa")):
            return "lan"
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_unspecified:
        return "loopback"
    if str(ip) in _OWN:
        return "lan"
    if ip.is_private or ip.is_link_local or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT):
        return "lan"
    return None


def _check(host, port):
    try:
        port = int(port) if port is not None else None
    except (TypeError, ValueError):
        port = None
    kind = _classify(host)
    if kind is None:
        return
    if kind == "loopback" and (port is None or port == 0):
        return
    if kind == "loopback" and port >= EPHEMERAL_FLOOR and port in _LISTENING:
        return
    raise LocalServiceRefused(
        "netguard: test tried to connect to %s:%s (a %s service). Stub the backend call or point "
        "the tier at an http://<name>.invalid address." % (host, port, kind))


def _addr(address):
    if isinstance(address, tuple) and len(address) >= 2:
        _check(address[0], address[1])


def _own_addresses() -> set:
    own = set()
    try:
        name = socket.gethostname()
        own.add(name.lower())
        fqdn = socket.getfqdn(name)
        if fqdn:
            own.add(fqdn.lower())
        for info in socket.getaddrinfo(name, None):
            addr = info[4][0]
            try:
                if not ipaddress.ip_address(addr.split("%", 1)[0]).is_loopback:
                    own.add(addr.split("%", 1)[0].lower())
            except ValueError:
                pass
    except OSError:
        pass
    return own


def install():
    if getattr(socket, "_rameau_netguard", False):
        return
    _OWN.update(_own_addresses())        # read BEFORE patching getaddrinfo
    _connect, _connect_ex, _gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    _listen = socket.socket.listen

    def listen(self, *a):
        r = _listen(self, *a)
        try:
            _LISTENING.add(int(self.getsockname()[1]))
        except (OSError, TypeError, ValueError, IndexError):
            pass
        return r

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
    socket.socket.listen = listen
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
