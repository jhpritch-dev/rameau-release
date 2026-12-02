# SPDX-License-Identifier: Apache-2.0
"""Offline means no outbound connection -- enforced at the TRANSPORT, not client by client (v1.1.0-rc12).

WHY. Reviews 7 to 10 each found one more client that still sent text out in an offline mode: web search and page
fetch (rc8), the GitHub webhook (rc9), the Home Assistant breach webhook (rc10), LangSmith tracing (rc11). Each was
fixed by asking `offline_guard.refusal()` at that call site, so the guarantee was only as complete as the list of
call sites -- and the next reviewer simply searched wider. This module closes the class instead: while the router is
offline, EVERY new connection the process opens is checked where all clients meet -- the socket -- whichever library
asked for it (httpx, requests, urllib, aiohttp, an SDK's own exporter, or one added next year).

WHAT IS CHECKED (when `install()` has run): `socket.socket.connect` / `connect_ex` (every sync client, and
`socket.create_connection`), `socket.getaddrinfo` (host NAMES, which every client resolves first -- sync clients
directly, async ones through the event loop's executor), and the asyncio event loops' `sock_connect` (an async
client given a literal address skips name resolution, and the Windows proactor loop never calls socket.connect).

WHEN IT REFUSES: only while the ACTIVE probe says the router is offline (an offline operating mode, or air-gap). The
probe is asked on every connection, so a mode change takes effect on the next connection, in both directions --
nothing is re-installed. Online, the guard only asks the probe and returns.

WHAT IS ALLOWED OFFLINE: loopback (127.0.0.0/8, ::1, `localhost`), AF_UNIX sockets, and the hosts the deployment
configures for its own fleet -- the allow provider each tree installs returns them (every local model tier's
`base_url`, the configured local services, and any host in `BIFROST_OFFLINE_ALLOW_HOSTS`, comma-separated). An
address a configured NAME resolved to is allowed with it. Everything else -- a public host, and also a private
address nobody configured -- raises `OfflineNoOutbound` (a ConnectionRefusedError, so every client reports an
ordinary connection failure) and is logged once per host with the reason `OFFLINE_NO_OUTBOUND`.

`offline_guard` (the per-call-site checks) and the README's outbound-client table stay: they refuse earlier, with a
clearer error, and document what each client is. This module is what makes "no outbound connection offline" true for
a client nobody listed.

RECORD MODE (tests only): `BIFROST_TRANSPORT_GUARD_RECORD=<path>` appends one JSON line per refused connection
(host, port, call site) to that file; `BIFROST_TRANSPORT_GUARD_FORCE=1` treats the process as offline for every
connection. The two together are how the test suite proves that no code path in it opens a non-local connection.
Neither variable can loosen the guard: FORCE only makes it refuse more, and RECORD still refuses.

This module is byte-identical in harness/router and services/router (a test pins it).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import socket
import threading
import traceback

log = logging.getLogger("transport_guard")

REASON = "OFFLINE_NO_OUTBOUND"
LOOPBACK_NAMES = frozenset({"localhost", "ip6-localhost", "ip6-loopback", "localhost.localdomain"})


class OfflineNoOutbound(ConnectionRefusedError):
    """A connection the router refused because it is offline (an offline mode or air-gap)."""


def _never_offline() -> bool:
    return False


def _no_hosts():
    return ()


_active_probe = _never_offline
_allow_provider = _no_hosts
_allowed_ips: set = set()      # addresses that a configured host NAME resolved to (filled by getaddrinfo)
_logged: set = set()
_lock = threading.Lock()
_installed = False
_orig = {}


def set_active_probe(fn) -> None:
    """fn() -> True while the router is offline (an offline mode or air-gap)."""
    global _active_probe
    _active_probe = fn


def set_allow_provider(fn) -> None:
    """fn() -> iterable of host names / addresses / URLs the deployment configures for its own fleet."""
    global _allow_provider
    _allow_provider = fn


def _forced() -> bool:
    return os.environ.get("BIFROST_TRANSPORT_GUARD_FORCE", "").strip() == "1"


def active() -> bool:
    """True when a non-allowed connection is refused right now. A probe that fails counts as offline (fail closed)."""
    if _forced():
        return True
    try:
        return bool(_active_probe())
    except Exception:  # noqa: BLE001 -- cannot tell -> refuse
        return True


def host_of(entry) -> str | None:
    """The host part of a configured entry: a URL (`http://h:11434/x`), `h:port`, `[v6]:port`, or a bare host."""
    s = str(entry or "").strip()
    if not s:
        return None
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in s:
        s = s.rsplit("@", 1)[1]
    if s.startswith("["):
        s = s[1:].split("]", 1)[0]
    elif s.count(":") == 1:
        s = s.split(":", 1)[0]
    s = s.strip().lower().rstrip(".")
    return s or None


def _norm_ip(h: str):
    h = h.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def _allowed_hosts() -> set:
    hosts = set()
    try:
        entries = list(_allow_provider() or ())
    except Exception:  # noqa: BLE001 -- a broken provider allows nothing extra (fail closed)
        entries = []
    entries += [e for e in os.environ.get("BIFROST_OFFLINE_ALLOW_HOSTS", "").split(",") if e.strip()]
    for e in entries:
        h = host_of(e)
        if h:
            ip = _norm_ip(h)
            hosts.add(str(ip) if ip is not None else h)
    return hosts


def allowed(host) -> bool:
    """True when a connection to `host` (a name or an address) is allowed while offline."""
    if host is None:
        return True
    h = str(host).strip().strip("[]").lower().rstrip(".")
    if not h:
        return True
    ip = _norm_ip(h)
    if ip is not None:
        if ip.is_loopback:
            return True
        if ip.is_unspecified:
            return True          # 0.0.0.0 / :: as a target means this host
        return str(ip) in _allowed_ips or str(ip) in _allowed_hosts()
    if h in LOOPBACK_NAMES or h.endswith(".localhost"):
        return True
    return h in _allowed_hosts()


def _record(host, port, where) -> None:
    path = os.environ.get("BIFROST_TRANSPORT_GUARD_RECORD", "").strip()
    if not path:
        return
    frame = ""
    for fs in reversed(traceback.extract_stack(limit=40)[:-3]):
        if "transport_guard" not in fs.filename and "/socket.py" not in fs.filename.replace("\\", "/"):
            frame = "%s:%s" % (os.path.basename(fs.filename), fs.lineno)
            break
    test = os.environ.get("PYTEST_CURRENT_TEST", "")
    line = json.dumps({"host": str(host), "port": port, "where": where, "frame": frame, "test": test})
    with _lock:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def check(host, port=None, where="connect") -> None:
    """Raise OfflineNoOutbound when the router is offline and `host` is not allowed. Otherwise return."""
    if not active() or allowed(host):
        return
    _record(host, port, where)
    key = (str(host), where)
    if key not in _logged:
        _logged.add(key)
        log.warning("%s: refused a connection to %s:%s (%s) -- the router is offline", REASON, host, port, where)
    raise OfflineNoOutbound("%s: the router is offline (an offline mode or air-gap); %s:%s is not a configured "
                            "local host" % (REASON, host, port))


def _addr(address, where):
    if isinstance(address, tuple) and len(address) >= 2:
        check(address[0], address[1], where)
    # AF_UNIX (a str / bytes path) is local by definition


def install() -> bool:
    """Patch the socket layer once (idempotent). Returns True when this call installed it."""
    global _installed
    if _installed:
        return False
    _orig["connect"] = socket.socket.connect
    _orig["connect_ex"] = socket.socket.connect_ex
    _orig["getaddrinfo"] = socket.getaddrinfo
    _connect, _connect_ex, _gai = _orig["connect"], _orig["connect_ex"], _orig["getaddrinfo"]

    def connect(self, address):
        _addr(address, "socket.connect")
        return _connect(self, address)

    def connect_ex(self, address):
        _addr(address, "socket.connect_ex")
        return _connect_ex(self, address)

    def getaddrinfo(host, port, *a, **k):
        h = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        check(h, port, "getaddrinfo")
        res = _gai(host, port, *a, **k)
        if h is not None and active() and _norm_ip(str(h)) is None:
            # a configured NAME was allowed: the addresses it resolved to are allowed with it
            for info in res:
                try:
                    _allowed_ips.add(str(_norm_ip(str(info[4][0]))))
                except (IndexError, TypeError):
                    pass
        return res

    connect._bifrost_transport_guard = True
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo

    loops = [asyncio.BaseEventLoop]
    try:
        from asyncio import proactor_events
        loops.append(proactor_events.BaseProactorEventLoop)
    except ImportError:  # pragma: no cover
        pass
    from asyncio import selector_events
    loops.append(selector_events.BaseSelectorEventLoop)
    for cls in loops:
        orig = cls.__dict__.get("sock_connect")
        if orig is None:
            continue

        def _wrap(orig):
            async def sock_connect(self, sock, address):
                _addr(address, "loop.sock_connect")
                return await orig(self, sock, address)
            return sock_connect
        cls.sock_connect = _wrap(orig)
    _installed = True
    return True


def installed() -> bool:
    return _installed
