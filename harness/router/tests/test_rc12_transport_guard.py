# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc12): offline means no outbound CONNECTION, enforced at the transport (transport_guard.py).

Reviews 7-10 each found one more client that sent text out in an offline mode; each fix was one more call-site check.
rc12 closes the class at the socket. These tests plant calls through every client family -- httpx (sync and async),
requests, urllib, a raw socket, socket.create_connection, asyncio.open_connection, aiohttp when installed -- and
assert each is refused while offline, that the configured local hosts and loopback are not, that a mode change takes
effect on the next connection, and that the router itself installs the guard with its own probe.

No test here reaches the network: every planted destination is refused by the guard BEFORE resolution or connection,
or is a reserved `.invalid` name that cannot resolve.
"""
import asyncio
import hashlib
import json
import os
import socket
import threading
import urllib.request

import httpx
import pytest

pytestmark = pytest.mark.outbound_exempt(
    "rc12: planted calls (the positive controls) to TEST-NET / example.com and online controls to .invalid names")

import transport_guard as tg

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(ROUTER))
PUBLIC_NAME = "example.com"
PUBLIC_IP = "203.0.113.10"        # TEST-NET-3: documentation range, never routed
LAN_IP = "10.11.12.13"            # a private address nobody configured  rameau-scan: allow -- test fixture


@pytest.fixture
def offline(monkeypatch):
    tg.install()
    state = {"offline": True}
    monkeypatch.setattr(tg, "_active_probe", lambda: state["offline"])
    monkeypatch.setattr(tg, "_allow_provider", lambda: ["http://ollama.fleet.invalid:11434", "kb.fleet.invalid"])
    monkeypatch.delenv("BIFROST_TRANSPORT_GUARD_FORCE", raising=False)
    monkeypatch.delenv("BIFROST_OFFLINE_ALLOW_HOSTS", raising=False)
    return state


def _refused(fn):
    with pytest.raises(Exception) as ei:
        fn()
    chain, e = [], ei.value
    while e is not None and len(chain) < 8:
        chain.append(e)
        e = e.__cause__ or e.__context__
    assert any(isinstance(x, tg.OfflineNoOutbound) or tg.REASON in str(x) for x in chain), repr(chain)


def test_module_is_byte_identical_in_both_trees():
    a = open(os.path.join(ROUTER, "transport_guard.py"), "rb").read()
    b = open(os.path.join(REPO, "services", "router", "transport_guard.py"), "rb").read()
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()


# ---- every client family is refused offline ----------------------------------------------------------------------
@pytest.mark.parametrize("host", [PUBLIC_NAME, PUBLIC_IP, LAN_IP])
def test_httpx_sync_refused_offline(offline, host):
    _refused(lambda: httpx.get("http://%s/x" % host, timeout=2))


@pytest.mark.parametrize("host", [PUBLIC_NAME, PUBLIC_IP])
def test_httpx_async_refused_offline(offline, host):
    async def go():
        async with httpx.AsyncClient(timeout=2) as c:
            await c.get("http://%s/x" % host)
    _refused(lambda: asyncio.run(go()))


@pytest.mark.parametrize("host", [PUBLIC_NAME, PUBLIC_IP])
def test_requests_refused_offline(offline, host):
    requests = pytest.importorskip("requests")
    _refused(lambda: requests.get("http://%s/x" % host, timeout=2))


@pytest.mark.parametrize("host", [PUBLIC_NAME, PUBLIC_IP])
def test_urllib_refused_offline(offline, host):
    _refused(lambda: urllib.request.urlopen("http://%s/x" % host, timeout=2))


def test_raw_socket_and_create_connection_refused_offline(offline):
    def raw():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.connect((PUBLIC_IP, 443))
        finally:
            s.close()
    _refused(raw)
    _refused(lambda: socket.create_connection((PUBLIC_IP, 443), timeout=2))
    _refused(lambda: socket.create_connection((PUBLIC_NAME, 443), timeout=2))
    _refused(lambda: socket.getaddrinfo(PUBLIC_NAME, 443))


def test_asyncio_open_connection_refused_offline(offline):
    _refused(lambda: asyncio.run(asyncio.open_connection(PUBLIC_IP, 80)))
    _refused(lambda: asyncio.run(asyncio.open_connection(PUBLIC_NAME, 80)))


def test_aiohttp_refused_offline_when_installed(offline):
    aiohttp = pytest.importorskip("aiohttp")

    async def go():
        async with aiohttp.ClientSession() as s:
            await s.get("http://%s/x" % PUBLIC_IP)
    _refused(lambda: asyncio.run(go()))


# ---- what is allowed offline -------------------------------------------------------------------------------------
def test_loopback_allowed_offline(offline):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    t = threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True)
    t.start()
    try:
        c = socket.create_connection(("127.0.0.1", port), timeout=2)
        c.close()
    finally:
        srv.close()
    assert tg.allowed("localhost") and tg.allowed("::1") and tg.allowed("127.0.0.5")


def test_configured_local_hosts_allowed_offline(offline):
    for h in ("ollama.fleet.invalid", "kb.fleet.invalid"):
        with pytest.raises(socket.gaierror):          # passed through to the resolver (a reserved name: no answer)
            socket.getaddrinfo(h, 11434)
    assert not tg.allowed("other.fleet.invalid")


def test_operator_allow_list_env(offline, monkeypatch):
    monkeypatch.setenv("BIFROST_OFFLINE_ALLOW_HOSTS", "http://10.11.12.13:8091, extra.fleet.invalid")  # rameau-scan: allow -- test fixture
    assert tg.allowed(LAN_IP) and tg.allowed("extra.fleet.invalid")
    assert not tg.allowed("10.11.12.14")  # rameau-scan: allow -- test fixture


def test_host_of_parses_every_configured_shape():
    for entry, host in [("http://ollama.x.invalid:11434/api", "ollama.x.invalid"), ("10.0.0.5:8091", "10.0.0.5"),  # rameau-scan: allow -- test fixture
                        ("https://user:pw@h.invalid/p", "h.invalid"), ("[fd00::5]:11434", "fd00::5"),  # rameau-scan: allow -- test fixture
                        ("http://[::1]:8080", "::1"), ("kb.invalid", "kb.invalid"), ("", None)]:
        assert tg.host_of(entry) == host, entry


# ---- online, and a mode change ----------------------------------------------------------------------------------
def test_online_is_not_refused_and_mode_change_is_immediate(offline):
    offline["offline"] = False
    tg.check(PUBLIC_NAME, 443)                      # no raise
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("nothing.example.invalid", 80)   # the real resolver ran (reserved name)
    offline["offline"] = True
    _refused(lambda: socket.getaddrinfo("nothing.example.invalid", 80))
    offline["offline"] = False
    tg.check(PUBLIC_NAME, 443)


def test_a_probe_that_fails_counts_as_offline(monkeypatch):
    tg.install()

    def boom():
        raise RuntimeError("cannot tell")
    monkeypatch.setattr(tg, "_active_probe", boom)
    assert tg.active()
    _refused(lambda: tg.check(PUBLIC_NAME, 443))


def test_a_broken_allow_provider_allows_nothing_extra(monkeypatch):
    def boom():
        raise RuntimeError("bad config")
    monkeypatch.setattr(tg, "_allow_provider", boom)
    assert not tg.allowed("ollama.fleet.invalid")
    assert tg.allowed("localhost")


def test_force_and_record_write_one_line_per_refusal(monkeypatch, tmp_path):
    tg.install()
    rec = tmp_path / "rec.jsonl"
    monkeypatch.setattr(tg, "_active_probe", lambda: False)
    monkeypatch.setenv("BIFROST_TRANSPORT_GUARD_FORCE", "1")
    monkeypatch.setenv("BIFROST_TRANSPORT_GUARD_RECORD", str(rec))
    _refused(lambda: socket.getaddrinfo(PUBLIC_NAME, 443))
    rows = [json.loads(x) for x in rec.read_text(encoding="utf-8").splitlines()]
    assert rows and rows[-1]["host"] == PUBLIC_NAME and rows[-1]["where"] == "getaddrinfo"


# ---- the router installs it, with its own probe -------------------------------------------------------------------
def test_router_installs_the_guard_and_offline_refuses_a_planted_call(monkeypatch):
    import main
    from config import OperatingMode
    assert tg.installed()
    assert getattr(socket.socket.connect, "_bifrost_transport_guard", False) or tg.installed()
    monkeypatch.setattr(main, "_AIR_GAPPED", False)
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    assert not tg.active()
    for set_offline in (lambda: monkeypatch.setattr(main, "_AIR_GAPPED", True),
                        lambda: monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP_OFFLINE,
                                                    raising=False),
                        lambda: monkeypatch.setattr(main.settings, "current_mode", OperatingMode.JARVIS_OFFLINE,
                                                    raising=False)):
        monkeypatch.setattr(main, "_AIR_GAPPED", False)
        monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
        set_offline()
        assert tg.active()
        _refused(lambda: httpx.get("https://api.smith.langchain.com/runs", timeout=2))
        _refused(lambda: httpx.get("https://%s/hook" % PUBLIC_NAME, timeout=2))


def test_router_allow_list_names_local_tiers_and_never_search(monkeypatch):
    import main
    hosts = {tg.host_of(h) for h in main._offline_allowed_hosts()}
    for tier, backend in main.TIER_BACKENDS.items():
        tv = getattr(tier, "value", tier)
        url = backend.get("base_url") if isinstance(backend, dict) else None
        if url and main._cloud_tier(str(tv)):
            assert tg.host_of(url) not in hosts or tg.host_of(url) in {tg.host_of(main.settings.ollama_base_url)}, tv
    assert "search" not in main._OFFLINE_SERVICE_ENDPOINTS
    try:
        search_host = tg.host_of(main.settings.searxng_url)
    except Exception:  # noqa: BLE001
        search_host = None
    other = {tg.host_of(h) for h in main._offline_allowed_hosts() if tg.host_of(h) != search_host}
    assert hosts == other or search_host in {tg.host_of(main.settings.ollama_base_url)}
