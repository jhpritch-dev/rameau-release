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

WHAT IS REFUSED EVEN ON LOOPBACK (rc13): the endpoints the deny provider names, matched by host AND port -- a service
that relays to the web (the search engine) may listen on loopback. And the guard sees only the standard asyncio loops:
`assert_loop_guarded()` refuses to serve on any other loop (uvloop). A TCP `sendto` / `sendmsg` that names a
destination (Linux `MSG_FASTOPEN` connects as it sends) is checked like `connect`.

WHAT IT DOES NOT SEE: unconnected UDP (`sendto`, `sendmsg`), a socket method captured before `install()` or reached through
`_socket` directly, `gethostbyname*` / `gethostbyaddr` / `getnameinfo`, and child processes (the published source
starts one only when the operator opts in with `BIFROST_LOCAL_PYTEST=1`). The README's offline section lists them.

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
_resolved: dict = {}           # rc16: name -> addresses getaddrinfo gave it (what the deny list judges; never allows)
_RESOLVED_MAX = 1024
_RESOLVED_ADDR_MAX = 64         # rc17: addresses kept per name (the most recent)
_logged: set = set()
_lock = threading.Lock()
_installed = False
_orig = {}
_guarded_loop_classes: set = set()   # the loop classes install() patched


def set_active_probe(fn) -> None:
    """fn() -> True while the router is offline (an offline mode or air-gap)."""
    global _active_probe
    _active_probe = fn


def set_allow_provider(fn) -> None:
    """fn() -> iterable of host names / addresses / URLs the deployment configures for its own fleet."""
    global _allow_provider
    _allow_provider = fn


# rc13 (review A, guarantees F2): a service that RELAYS to the web may itself run on loopback (the example search
# engine is `http://127.0.0.1:8888`). Allowing all of loopback let it through offline. The deny provider names such
# endpoints; while offline a connection to one of them is refused by HOST AND PORT, even on loopback. A loopback entry
# matches any loopback address or name on the same port.
_deny_provider = _no_hosts
_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}


def set_deny_provider(fn) -> None:
    """fn() -> iterable of URLs / `host:port` entries refused while offline even when the host is loopback."""
    global _deny_provider
    _deny_provider = fn


def _endpoint_of(entry):
    """(host, port) of a configured entry, or None. A URL without a port takes its scheme's default port."""
    s = str(entry or "").strip()
    h = host_of(s)
    if not h:
        return None
    scheme = s.split("://", 1)[0].lower() if "://" in s else ""
    rest = s.split("://", 1)[1] if "://" in s else s
    rest = rest.split("/", 1)[0].rsplit("@", 1)[-1]
    port = None
    if rest.startswith("["):
        tail = rest.split("]", 1)[1] if "]" in rest else ""
        port = tail[1:] if tail.startswith(":") else None
    elif rest.count(":") == 1:
        port = rest.split(":", 1)[1]
    try:
        p = int(port) if port else _DEFAULT_PORTS.get(scheme)
    except ValueError:
        return None
    if p is None:
        return None
    ip = _norm_ip(h)
    return (str(ip) if ip is not None else h, p)


def _is_loopback(h: str) -> bool:
    ip = _norm_ip(h)
    if ip is not None:
        return ip.is_loopback or ip.is_unspecified
    return h in LOOPBACK_NAMES or h.endswith(".localhost")


def _is_localhost_subdomain(h) -> bool:
    """rc14 (N4): True for a `*.localhost` name (not `localhost` itself), case- and trailing-dot-insensitive."""
    s = str(h).strip().strip("[]").lower().rstrip(".")
    return s.endswith(".localhost")


def _loopback_addrinfo(port, family=0, type=0, proto=0, flags=0):
    """rc14 (N4): the getaddrinfo answer for a `*.localhost` name, built locally: ::1 when IPv6 is asked for,
    127.0.0.1 otherwise. No resolver, hosts file or network is consulted."""
    socktypes = [type] if type else [socket.SOCK_STREAM, socket.SOCK_DGRAM]
    out = []
    for st in socktypes:
        p = _service_port(port, st)
        if family == socket.AF_INET6:
            out.append((socket.AF_INET6, st, proto, "", ("::1", p, 0, 0)))
        else:
            out.append((socket.AF_INET, st, proto, "", ("127.0.0.1", p)))
    return out


def _service_port(port, socktype) -> int:
    """rc15 (N1 review, F2): the numeric port for a getaddrinfo `port` argument, as getaddrinfo would give it:
    None -> 0, a number or numeric string -> itself, a service name ("http") -> its number from the local
    services database (getservbyname; no resolver). An unknown name raises gaierror, as getaddrinfo does."""
    if port is None:
        return 0
    if isinstance(port, int):
        return port
    s = port.decode("ascii", "replace") if isinstance(port, bytes) else str(port)
    s = s.strip()
    if s.isdigit():
        return int(s)
    protos = ("udp",) if socktype == socket.SOCK_DGRAM else ("tcp", "udp")
    for pr in protos:
        try:
            return socket.getservbyname(s, pr)
        except OSError:
            continue
    raise socket.gaierror(getattr(socket, "EAI_SERVICE", -8), "Servname not supported for ai_socktype")


def _key(host) -> str:
    h = str(host).strip().strip("[]").lower().rstrip(".")
    ip = _norm_ip(h)
    return str(ip) if ip is not None else h


def _deny_names() -> frozenset:
    """rc17: the normalised hosts of the current deny entries. A provider that fails gives none (not deny-listed)."""
    try:
        entries = list(_deny_provider() or ())
    except Exception:  # noqa: BLE001 -- as in denied(): a broken provider protects nothing extra
        return frozenset()
    out = set()
    for e in entries:
        ep = _endpoint_of(e)
        if ep is not None:
            out.add(ep[0])
    return frozenset(out)


def _remember(host, infos) -> None:
    """rc16 (agy review of rc15, #6): note the addresses a NAME resolved to, so the deny list can judge a later
    connection to one of those addresses as the name it came from. Records only; it never allows anything."""
    k = _key(host)
    if not k or _norm_ip(k) is not None:
        return
    ips = []
    for info in infos:
        try:
            ip = _norm_ip(str(info[4][0]))
        except (IndexError, TypeError):
            continue
        if ip is not None and str(ip) not in ips:
            ips.append(str(ip))
    if not ips:
        return
    deny_names = _deny_names()
    with _lock:
        # rc17 (agy review of rc16, #6): UNION the new addresses into the name's set. A dual-stack name is looked up
        # once per family (v4, then v6); overwriting kept only the last lookup's family and lost the other link.
        # Oldest first, so the per-name cap (_RESOLVED_ADDR_MAX) keeps the most recent; a re-seen address is refreshed.
        seen = [a for a in _resolved.pop(k, ()) if a not in ips] + ips   # a re-resolved name becomes the most recent
        if len(_resolved) >= _RESOLVED_MAX:
            victim = next((n for n in _resolved if n not in deny_names), None)   # the oldest NON-deny name
            if victim is not None:
                _resolved.pop(victim)                 # the table stays bounded by the names that are not deny-listed
        # A host of a CURRENT deny entry is never evicted and its address set is never capped: its links are the ones
        # the deny list needs, while `_allowed_ips` keeps every allowed address for good. Deny entries are written by
        # the operator and are few, so the memory this protects stays small in practice.
        _resolved[k] = tuple(seen if k in deny_names else seen[-_RESOLVED_ADDR_MAX:])


def denied(host, port) -> bool:
    """True when (host, port) is a deny-listed endpoint (refused offline even on loopback).

    rc16 (agy review of rc15, #6): the decision is made on the CANONICAL endpoint, not on the strings given.
    The port is a NUMBER (a service name such as "http" is read through the services database, as getaddrinfo reads
    it), and the host is the name AND every address the guard has seen it resolve to: an entry matches when its host
    and the target share a name or an address. An address the deny-listed host resolved to is therefore refused on
    the denied port, however the connection names it."""
    if host is None or port is None:
        return False
    try:
        port = int(port)
    except (TypeError, ValueError):
        try:
            port = _service_port(port, socket.SOCK_STREAM)
        except (OSError, TypeError, ValueError):
            return False      # not a port: getaddrinfo itself raises, so nothing is connected
    h = _key(host)
    ids = {h} | set(_resolved.get(h, ()))
    try:
        entries = list(_deny_provider() or ())
    except Exception:  # noqa: BLE001 -- a broken deny provider denies nothing extra; the per-call-site
        entries = []    # offline_guard checks still refuse the clients they list
    for e in entries:
        ep = _endpoint_of(e)
        if ep is None or ep[1] != port:
            continue
        if ep[0] == h or (_is_loopback(ep[0]) and _is_loopback(h)):
            return True
        if ({ep[0]} | set(_resolved.get(ep[0], ()))) & ids:
            return True       # the same machine under another name or address
    return False


def loop_is_guarded(loop=None) -> bool:
    """rc13 (review A, F3): True when `loop` (default: the running loop) is an asyncio loop whose sock_connect is the
    guarded one. uvloop's Loop is not a BaseEventLoop: its connects and lookups never reach the patched methods."""
    if loop is None:
        loop = asyncio.get_running_loop()
    if not isinstance(loop, asyncio.BaseEventLoop):
        return False
    # The class that supplies sock_connect must be one install() patched. Checked by CLASS, not by a marker on the
    # function: another wrapper installed later on the same class (a test netguard) still calls ours inside.
    owner = next((c for c in type(loop).__mro__ if "sock_connect" in c.__dict__), None)
    return owner in _guarded_loop_classes


def assert_loop_guarded(loop=None) -> None:
    """Refuse to serve on an event loop the guard cannot see (call from the app's startup)."""
    if _installed and not loop_is_guarded(loop):
        lp = loop or asyncio.get_running_loop()
        owner = next((c for c in type(lp).__mro__ if "sock_connect" in c.__dict__), None)
        raise RuntimeError("%s: the event loop %r is not guarded by transport_guard (uvloop?); run uvicorn with "
                           "--loop asyncio [sock_connect from %r, marker %r]"
                           % (REASON, type(lp).__name__, getattr(owner, "__qualname__", owner),
                              getattr(getattr(owner, "__dict__", {}).get("sock_connect"), "_bifrost_transport_guard",
                                      None)))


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
    if not active() or (allowed(host) and not denied(host, port)):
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
    _orig["sendto"] = socket.socket.sendto
    _orig["sendmsg"] = getattr(socket.socket, "sendmsg", None)
    _connect, _connect_ex, _gai = _orig["connect"], _orig["connect_ex"], _orig["getaddrinfo"]
    _sendto, _sendmsg = _orig["sendto"], _orig["sendmsg"]

    def _stream(sock):
        return sock.type == socket.SOCK_STREAM

    def sendto(self, data, *args):
        # sendto(data, address) or sendto(data, flags, address). On a TCP socket a destination means a connect
        # (MSG_FASTOPEN); UDP stays a documented blind spot.
        if args and _stream(self):
            _addr(args[-1], "socket.sendto")
        return _sendto(self, data, *args)

    def sendmsg(self, buffers, *args):
        # sendmsg(buffers, ancdata, flags, address)
        if len(args) >= 3 and _stream(self):
            _addr(args[2], "socket.sendmsg")
        return _sendmsg(self, buffers, *args)

    def connect(self, address):
        _addr(address, "socket.connect")
        return _connect(self, address)

    def connect_ex(self, address):
        _addr(address, "socket.connect_ex")
        return _connect_ex(self, address)

    def getaddrinfo(host, port, *a, **k):
        h = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        check(h, port, "getaddrinfo")
        if h is not None and active() and _is_localhost_subdomain(h):
            # rc14 (review B, N4): RFC 6761 says *.localhost is loopback, but a resolver that does not follow it
            # forwards the label upstream -- a DNS side channel. Offline, answer it locally: resolve the loopback
            # literal instead, so the name never reaches the resolver and nothing it returns joins _allowed_ips.
            return _loopback_addrinfo(port, *a, **k)
        res = _gai(host, port, *a, **k)
        if h is not None and _norm_ip(str(h)) is None:
            _remember(h, res)     # rc16: any state (a name resolved online is judged by the deny list when offline)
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
    socket.socket.sendto = sendto
    if _sendmsg is not None:
        socket.socket.sendmsg = sendmsg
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
            sock_connect._bifrost_transport_guard = True
            return sock_connect
        cls.sock_connect = _wrap(orig)
        _guarded_loop_classes.add(cls)
    _installed = True
    return True


def installed() -> bool:
    return _installed
