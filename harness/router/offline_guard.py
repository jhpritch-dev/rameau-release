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


# ---- rc11 (review 10, B5): LangSmith / LangChain tracing -------------------------------------------------------
# langgraph pulls in langchain-core and langsmith. With LANGSMITH_TRACING=true (or LANGCHAIN_TRACING_V2=true) and an
# API key in the environment -- common in a LangChain developer's shell -- every graph invoke (router_graph,
# subtask_graph, autopilot_graph) uploads its state, prompts included, to api.smith.langchain.com. The router never
# configures it; the environment does. In an offline mode or air-gap that is outbound traffic, so the guard below:
#   1. answers "tracing is off" to langsmith and langchain-core whenever refusal() says offline -- before any tracer
#      or run tree is created (langsmith.utils.tracing_is_enabled, and langchain-core's env_var_is_set for the
#      LANGCHAIN_TRACING* / LANGSMITH_TRACING* names, which it reads first);
#   2. sets those environment variables to "false" for as long as the router is offline (process level), and
#      restores the operator's values when it is online again;
#   3. makes the LangSmith client's senders drop everything while offline -- a hard stop for anything queued.
# install_tracing_guard() is idempotent and a no-op when langsmith is not installed.
_TRACING_VARS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
_TRACING_SENDERS = ("request_with_retries", "_send_multipart_req", "_send_compressed_multipart_req",
                    "batch_ingest_runs", "multipart_ingest", "create_run", "update_run")
_saved_tracing_env = None
_tracing_installed = False


def _sync_tracing_env(offline: bool) -> None:
    global _saved_tracing_env
    if offline:
        if _saved_tracing_env is None:
            _saved_tracing_env = {k: os.environ.get(k) for k in _TRACING_VARS}
        for k in _TRACING_VARS:
            os.environ[k] = "false"
    elif _saved_tracing_env is not None:
        for k, v in _saved_tracing_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _saved_tracing_env = None
    else:
        return
    try:
        from langsmith import utils as _lu
        _lu.get_env_var.cache_clear()
    except Exception:  # noqa: BLE001
        pass


# rc13 (review A, guarantees F1): a HELD run must not trace either. X-Bifrost-Egress: local, or private material,
# holds a graph run local (subtask_graph.hold_graph_local); the run's state carries the prompt, so while ANY run
# is held, tracing is off process-wide -- the same three stops as offline. Over-blocking an unheld run that
# overlaps a held one is the safe direction. A probe that raises counts as held (fail closed).
_hold_probes: list = []


def register_hold_probe(fn) -> None:
    """Register a callable that returns True while some request or graph run is held local."""
    if fn not in _hold_probes:
        _hold_probes.append(fn)


def held() -> bool:
    for fn in list(_hold_probes):
        try:
            if fn():
                return True
        except Exception:  # noqa: BLE001 -- fail closed
            return True
    return False


def tracing_blocked() -> bool:
    """True when LangSmith / LangChain tracing must send nothing: offline mode, air-gap, or a held run in flight."""
    blocked = refusal() is not None or held()
    _sync_tracing_env(blocked)
    return blocked


def _drop_when_offline(fn, name):
    def _guarded(*a, **k):
        if tracing_blocked():
            if name == "request_with_retries":
                from langsmith.utils import LangSmithConnectionError
                raise LangSmithConnectionError("offline mode / air-gapped: no outbound request")
            return None
        return fn(*a, **k)
    _guarded.__wrapped__ = fn
    _guarded._bifrost_offline_guard = True
    return _guarded


def install_tracing_guard() -> bool:
    """Install the LangSmith / LangChain tracing guard (idempotent). False when langsmith is not installed."""
    global _tracing_installed
    if _tracing_installed:
        tracing_blocked()
        return True
    try:
        from langsmith import utils as _lu
        from langsmith import client as _lc
    except Exception:  # noqa: BLE001 -- not installed: nothing can trace
        return False
    _orig_enabled = _lu.tracing_is_enabled

    def _tracing_is_enabled(ctx=None):
        if tracing_blocked():
            return False
        return _orig_enabled(ctx)

    _tracing_is_enabled.__wrapped__ = _orig_enabled
    _lu.tracing_is_enabled = _tracing_is_enabled
    try:
        import langchain_core.callbacks.manager as _cm
        _orig_set = _cm.env_var_is_set

        def _env_var_is_set(name):
            if str(name).upper().startswith(("LANGCHAIN_TRACING", "LANGSMITH_TRACING")) and tracing_blocked():
                return False
            return _orig_set(name)

        _cm.env_var_is_set = _env_var_is_set
    except Exception:  # noqa: BLE001 -- langchain-core absent: only langsmith can trace
        pass
    for name in _TRACING_SENDERS:
        fn = getattr(_lc.Client, name, None)
        if fn is not None and not getattr(fn, "_bifrost_offline_guard", False):
            setattr(_lc.Client, name, _drop_when_offline(fn, name))
    _tracing_installed = True
    tracing_blocked()
    return True
