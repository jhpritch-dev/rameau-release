"""Offline means NO outbound request (v1.1.0-rc8, review 7, B5).

An offline operating mode (JARVIS_OFFLINE, WORKSHOP_OFFLINE) or the air-gap switch (BIFROST_AIR_GAPPED=true,
or the API flip) already keeps every cloud TIER out of every cascade. Before rc8 the router still sent
request text to a web search engine (SearXNG) and opened third-party pages (content_fetch, /fetch) in those
modes -- not a cloud tier, but text leaving the machine, which is what an offline mode exists to prevent.

Every outbound web path asks `refusal()` first and makes no request when it returns a reason:
  the enrichment web leg and content_fetch (main.py), `_searxng_search`, GET/POST /search, POST /fetch,
  and the tool loop's web_search tool (igor_tool_loop.py).

main.py installs its own air-gap probe (`set_probe(_air_gapped)`), which knows the API flip and the
current mode; until then the default reads the environment and settings.current_mode.
"""
from __future__ import annotations

import os

OFFLINE_MODE_NAMES = frozenset({"JARVIS_OFFLINE", "WORKSHOP_OFFLINE"})


def _default_probe() -> bool:
    if os.environ.get("BIFROST_AIR_GAPPED", "false").strip().lower() == "true":
        return True
    try:
        from config import settings
        mode = getattr(settings.current_mode, "value", settings.current_mode)
        return str(mode) in OFFLINE_MODE_NAMES
    except Exception:  # noqa: BLE001 -- cannot tell -> treat as offline: fail closed
        return True


_probe = _default_probe


def set_probe(fn) -> None:
    global _probe
    _probe = fn


def refusal() -> str | None:
    """None when an outbound web request may be made, else the reason it may not."""
    try:
        offline = bool(_probe())
    except Exception:  # noqa: BLE001 -- fail closed
        offline = True
    return "offline mode / air-gapped: no outbound web request" if offline else None
