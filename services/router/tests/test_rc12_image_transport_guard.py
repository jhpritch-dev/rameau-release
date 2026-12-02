# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc12) in the IMAGE: WORKSHOP_OFFLINE means no outbound CONNECTION, enforced at the socket
(transport_guard.py, byte-identical with the published source). Run in a subprocess like the other image tests.

A planted call through httpx (sync and async), urllib, a raw socket and asyncio.open_connection is refused while the
image is in WORKSHOP_OFFLINE, and the same planted call is NOT refused by the guard in WORKSHOP (it fails on the
reserved `.invalid` name in the resolver instead -- no test reaches the network). The configured ollama host is
allowed offline. The mode is read on every connection, so a change takes effect at once.
"""
import pytest

from test_v11_image_ports import PRELUDE, _run  # noqa: F401  (PRELUDE is used by _run)

pytestmark = pytest.mark.outbound_exempt(
    "rc12: the image subprocess plants calls (the positive controls) and online controls to .invalid names")

_SNIPPET = r'''
import socket, urllib.request, httpx
import main, transport_guard as tg
from config import OperatingMode

def outcome(fn):
    try:
        fn()
        return "ok"
    except Exception as e:  # noqa: BLE001
        chain, x = [], e
        while x is not None and len(chain) < 8:
            chain.append(x); x = x.__cause__ or x.__context__
        if any(isinstance(c, tg.OfflineNoOutbound) or tg.REASON in str(c) for c in chain):
            return "refused"
        return type(e).__name__

async def _async_get(u):
    async with httpx.AsyncClient(timeout=2) as c:
        await c.get(u)

def planted(host):
    return {
        "httpx": outcome(lambda: httpx.get("http://%s/x" % host, timeout=2)),
        "httpx_async": outcome(lambda: asyncio.run(_async_get("http://%s/x" % host))),
        "urllib": outcome(lambda: urllib.request.urlopen("http://%s/x" % host, timeout=2)),
        "socket": outcome(lambda: socket.create_connection((host, 443), timeout=2)),
        "asyncio": outcome(lambda: asyncio.run(asyncio.open_connection(host, 80))),
    }

res = {"installed": tg.installed()}
main.settings.current_mode = OperatingMode.WORKSHOP_OFFLINE
res["offline_public_name"] = planted("example.com")
res["offline_public_ip"] = planted("203.0.113.10")
res["offline_ollama_allowed"] = tg.allowed(tg.host_of(main.settings.ollama_base_url))
res["offline_tier_hosts"] = sorted({tg.host_of(b["base_url"]) for b in main.TIER_BACKENDS.values()
                                    if isinstance(b, dict) and b.get("type") == "ollama" and b.get("base_url")})
res["offline_tier_hosts_allowed"] = all(tg.allowed(h) for h in res["offline_tier_hosts"])
main.settings.current_mode = OperatingMode.WORKSHOP
res["online_reserved_name"] = planted("nothing.example.invalid")
main.settings.current_mode = OperatingMode.WORKSHOP_OFFLINE
res["offline_again"] = planted("nothing.example.invalid")
print(json.dumps(res))
'''


def test_image_offline_refuses_every_planted_client_and_online_does_not():
    out = _run(_SNIPPET)
    assert out["installed"] is True
    for k in ("offline_public_name", "offline_public_ip", "offline_again"):
        assert set(out[k].values()) == {"refused"}, (k, out[k])
    assert "refused" not in out["online_reserved_name"].values(), out["online_reserved_name"]
    assert out["offline_ollama_allowed"] and out["offline_tier_hosts_allowed"], out
