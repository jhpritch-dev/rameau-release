"""
BIFROST Complexity Router — Main Application
==============================================
FastAPI service on Bifrost:8080. Intercepts inference requests,
classifies complexity, routes to appropriate tier.

OpenAI-compatible API surface so Continue.dev (and any other
OpenAI-speaking client) works with a single config change:
    apiBase: "http://localhost:11434"  →  "http://localhost:8080"

Phase 0: Ollama direct (no router)
Phase 1: THIS — Router classifies and routes (WORKSHOP mode)
Phase 2: Full tier cascade with Forge
"""

import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

# The ONE place the router's version is written. FastAPI's OpenAPI version, GET / and the
# Prometheus bifrost_router_info label all read it (v1.1-rc2, review SF6: /metrics still said 1.0.0).
ROUTER_VERSION = "1.1.0"

# Ensure project root is on sys.path (uvicorn subprocess may not inherit it)
_project_root = str(Path(__file__).parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse

from classifier import classify, ClassificationResult
from config import (
    CASCADE_TABLES,
    ComplexityBand,
    DEFAULT_CASCADE_MODE,
    OperatingMode,
    RoutingStrategy,
    Tier,
    TIER_BACKENDS,
    mode_is_offline,
    settings,
)
import control  # rc8 (review 7, S3): POST /mode, POST /strategy and /review on|off need the control token
from backends.ollama import ollama_chat_completion, ollama_completion
from backends.anthropic import anthropic_chat_completion
from backends.openai_compat import openai_compat_chat_completion
from strategies import two_pass_stream, select_local_tier
from review_prompts import get_review_provider
from commands import handle_command
from metrics import metrics, MetricsCollector, RoutingEvent
import privacy_filter  # egress hold: private material / X-Bifrost-Egress: local stay local
from config import classifier_config

# The routing cache. OFF unless BIFROST_ROUTING_CACHE_SERVE is set in the environment, and
# off is the shipped default -- `routing_cache.serve_enabled()` returns False for an unset
# variable, so importing these three modules changes no routing decision by itself.
#
# routing_cache.py and routing_cache_serve_path.py are byte-identical copies of the published
# source under harness/router/ and a CI step asserts it. routing_cache_wiring.py holds
# everything this release decides for itself, which is why the edits to THIS file are an
# import, a startup block, one substituted call and one /status key.
import routing_cache
import routing_cache_serve_path
import routing_cache_wiring

# rc12: offline (WORKSHOP_OFFLINE) means no outbound CONNECTION, enforced at the socket for every client
# (transport_guard.py, byte-identical with the published source). Allowed while offline: loopback, every ollama tier's
# base_url, the configured ollama / broadcaster hosts and the routing cache's embed endpoint.
import transport_guard


def _offline_allowed_hosts():
    out = []
    for backend in list(TIER_BACKENDS.values()):
        if isinstance(backend, dict) and backend.get("type") == "ollama" and backend.get("base_url"):
            out.append(backend["base_url"])
    for name in ("ollama_base_url", "broadcaster_url"):
        val = getattr(settings, name, None)
        if val:
            out.append(val)
    try:
        url = routing_cache_wiring.embed_url()
        if url:
            out.append(url)
    except Exception:  # noqa: BLE001 -- no embed endpoint configured: nothing to allow
        pass
    return out


transport_guard.set_active_probe(lambda: mode_is_offline(settings.current_mode))
transport_guard.set_allow_provider(_offline_allowed_hosts)
transport_guard.install()


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("bifrost.router")


# ---------------------------------------------------------------------------
# Startup / Shutdown
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    transport_guard.assert_loop_guarded()   # rc13 (review A, F3): never serve on a loop the guard cannot see
    # Load API keys from environment if not in settings
    if not settings.anthropic_api_key:
        settings.anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not settings.gemini_api_key:
        settings.gemini_api_key = os.environ.get("GEMINI_API_KEY")
    if not settings.groq_api_key:
        settings.groq_api_key = os.environ.get("GROQ_API_KEY")

    cloud_status = []
    if settings.gemini_api_key:
        cloud_status.append("Gemini ✓")
    if settings.groq_api_key:
        cloud_status.append("Groq ✓")
    if settings.anthropic_api_key:
        cloud_status.append("Claude ✓")
    cloud_str = ", ".join(cloud_status) if cloud_status else "NONE"

    log.info("=" * 60)
    log.info("BIFROST Complexity Router starting")
    log.info(f"  Mode:    {settings.current_mode.value}")
    log.info(f"  Profile: {settings.bifrost_profile.value}")
    log.info(f"  Ollama:  {settings.ollama_base_url}")
    log.info(f"  Cloud:   {cloud_str}")
    log.info(f"  Listen:  {settings.host}:{settings.port}")
    log.info("=" * 60)

    # Quick health check on Ollama
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            models = [m["name"] for m in resp.json().get("models", [])]
            log.info(f"  Ollama models available: {models}")
    except Exception as e:
        log.warning(f"  Ollama not reachable: {e}")

    # Initialize Prometheus gauges
    metrics.set_mode(settings.current_mode.value)
    metrics.set_info(
        mode=settings.current_mode.value,
        profile=settings.bifrost_profile.value,
        version=ROUTER_VERSION,
    )
    log.info(f"  Prometheus: /metrics endpoint active")

    # Routing cache. build_cache returns None when the serve switch is off, and then nothing
    # is constructed and no persisted file is read -- see routing_cache_wiring.build_cache for
    # why that matters beyond saving a few milliseconds.
    _built = routing_cache_wiring.build_cache()
    if _built is None:
        app.state.routing_cache = None
        log.info(f"  Cache:   OFF (set {routing_cache.SERVE_ENV_VAR} to serve)")
    else:
        app.state.routing_cache, _loaded = _built
        # status_line is COMPUTED from the live switch rather than written as a literal. The
        # published source carries a note about why: its predecessor was the fixed string
        # "(shadow mode; serves nothing)", which stayed in the logs after the serve path went
        # live and was serving.
        log.info(f"  Cache:   {routing_cache_serve_path.status_line(_loaded)}")

    # Persistent httpx client for slash commands (Arbiter calls, etc.)
    app.state.http_client = httpx.AsyncClient()

    yield

    await app.state.http_client.aclose()
    log.info("BIFROST Router shutting down")


app = FastAPI(
    title="BIFROST Complexity Router",
    version=ROUTER_VERSION,
    description="Distributed AI inference routing — local-first, privacy-first",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_cascade(band: ComplexityBand) -> list[Tier]:
    """Get the tier cascade for a complexity band in the current mode."""
    mode = settings.current_mode
    table = CASCADE_TABLES.get(mode, CASCADE_TABLES.get(DEFAULT_CASCADE_MODE, {}))
    return table.get(band, [])


class EgressLeakRefused(RuntimeError):
    """A cloud dispatch refused by the leak check; nothing was sent. `kinds` names what was seen."""

    def __init__(self, kinds):
        self.kinds = sorted(kinds) or ["UNKNOWN"]
        super().__init__("egress leak check refused a cloud send (%s)" % ",".join(self.kinds))


def is_cloud_tier(tier: Tier) -> bool:
    """A tier whose backend is not a local ollama instance sends the prompt off the machine."""
    return TIER_BACKENDS.get(tier, {}).get("type") != "ollama"


def think_for_tier(tier: Tier, caller_thinking: bool | None) -> bool | None:
    """The ollama `think` value for one dispatch; None means "omit the field" (v1 behavior).

    A tier opts in by declaring "thinking" in its TIER_BACKENDS entry:
      "thinking": True    the model can reason; think defaults to False (so the token budget
                          is not spent on a side channel) and a caller's "thinking": true
                          turns it on.
      "thinking": False   reasoning off for this tier; a caller's "thinking": true is not
                          honored.
      (absent)            undeclared: the field is omitted, exactly as v1 did, unless the
                          caller sends an explicit "thinking": false.
    An explicit caller "thinking": false always reaches the model as think=False.

    Two exceptions keep the omission, because think=False does not switch reasoning off for
    them and makes the reply worse:
      gpt-oss (harmony): think=False with format= returns empty content AND empty thinking.
      any model named in BIFROST_THINK_OMIT_MODELS (comma list of case-insensitive substrings
      of the model string; default empty) -- a model whose chat template prefills <think>
      reasons anyway and returns the reasoning inside content. For these the router's own
      DEFAULT omits think; an explicit caller false is still sent, for templates fixed to
      honor it.
    """
    backend = TIER_BACKENDS.get(tier, {})
    model = str(backend.get("model") or "").lower()
    declared = backend.get("thinking")
    if "gpt-oss" in model:
        return True if (caller_thinking is True and declared is True) else None
    if caller_thinking is False:
        return False
    if caller_thinking is True:
        if declared is True:
            return True
        return False if declared is False else None
    if declared is None:
        return None
    omit = [s.strip().lower() for s in os.environ.get("BIFROST_THINK_OMIT_MODELS", "").split(",")
            if s.strip()]
    if model and any(s in model for s in omit):
        return None
    return False


async def dispatch_to_tier(
    tier: Tier,
    messages: list[dict],
    stream: bool,
    temperature: float,
    max_tokens: int | None,
    caller_thinking: bool | None = None,
) -> dict | AsyncIterator[str]:
    """Dispatch a request to a specific tier's backend."""
    backend = TIER_BACKENDS[tier]
    backend_type = backend["type"]

    # The last word before a cloud send (v1.1.0): with the leak check on (the default), a payload that
    # still carries a credential is refused here even if a path above forgot to hold it.
    # rc10 (review 9, B4): an UNREADABLE payload (SCAN_ERROR, e.g. nested past the walk limit) is refused here
    # whatever the leak check's setting; other credentials only while it is on.
    if is_cloud_tier(tier):
        _creds = privacy_filter.leak_refusal(messages)
        if _creds:
            raise EgressLeakRefused(_creds)

    if backend_type == "ollama":
        return await ollama_chat_completion(
            messages=messages,
            tier=tier,
            stream=stream,
            temperature=temperature,
            max_tokens=max_tokens,
            think=think_for_tier(tier, caller_thinking),
        )
    elif backend_type == "anthropic":
        return await anthropic_chat_completion(
            messages=messages,
            stream=stream,
            temperature=temperature,
            max_tokens=max_tokens or 4096,
        )
    elif backend_type == "openai_compat":
        return await openai_compat_chat_completion(
            messages=messages,
            provider=backend["provider"],
            model=backend.get("model"),
            stream=stream,
            temperature=temperature,
            max_tokens=max_tokens or 4096,
        )
    else:
        raise ValueError(f"Unsupported backend type: {backend_type}")


def extract_user_prompt(messages: list[dict]) -> str:
    """Extract the last user message for classification. Content given as a list of parts (the
    OpenAI multimodal form) is read as its text parts joined -- before v1.1.0-rc6 a list reached
    `user_prompt.startswith("/")` and every such request was a 500."""
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(p.get("text", "") for p in content
                                if isinstance(p, dict) and isinstance(p.get("text"), str))
            return content if isinstance(content, str) else ""
    return ""


# ---------------------------------------------------------------------------
# Routing-cache adapters
# ---------------------------------------------------------------------------
# These exist to meet `routing_cache_serve_path.serve_or_classify`'s contract without editing
# it: it awaits `classify_fn` and returns its result verbatim on the disabled and declined
# paths, while returning a (classification, routing_telemetry) PAIR on a hit. So classify_fn
# must be a coroutine returning the same pair shape, or the call site would unpack two
# different things depending on a switch it cannot see.

_ROUTING_SOURCE_CLASSIFIER = "classifier"

_cfg_version = None


def _cache_config_version() -> str:
    """The cache's invalidation key, computed at most once.

    Passed to serve_or_classify as a CALLABLE on purpose -- that function short-circuits
    before invoking it when the feature is off, so a disabled router never hashes the
    classifier config at all.
    """
    global _cfg_version
    if _cfg_version is None:
        _cfg_version = routing_cache_wiring.config_version(classifier_config)
    return _cfg_version


async def _classify_for_cache(prompt: str, file_count: int, hint: str | None):
    """The real classifier, in the shape serve_or_classify expects.

    `classify` is synchronous and cheap (keyword and threshold scoring, no I/O), so there is
    nothing to offload to a thread here; the coroutine exists only to satisfy the await.
    """
    return classify(prompt=prompt, file_count=file_count, hint=hint), {
        "routing_source": _ROUTING_SOURCE_CLASSIFIER,
    }


def add_routing_headers(response: Response, band: ComplexityBand, tier: Tier, classification: ClassificationResult):
    """Add X-Bifrost-* headers to response."""
    response.headers["X-Bifrost-Band"] = band.value
    response.headers["X-Bifrost-Tier"] = tier.value
    response.headers["X-Bifrost-Mode"] = settings.current_mode.value
    response.headers["X-Bifrost-Confidence"] = str(round(classification.confidence, 2))


# ---------------------------------------------------------------------------
# OpenAI-compatible endpoints
# ---------------------------------------------------------------------------

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """
    OpenAI-compatible chat completions endpoint.
    This is what Continue.dev hits for chat and inline edit.
    """
    body = await request.json()
    messages = body.get("messages", [])
    stream = body.get("stream", False)
    temperature = body.get("temperature", 0.7)
    max_tokens = body.get("max_tokens")
    model_hint = body.get("model", "")
    # Only a JSON boolean counts: absent, null, 0 or "" leave the v1 behavior untouched.
    _thinking = body.get("thinking")
    caller_thinking = _thinking if isinstance(_thinking, bool) else None

    # --- Slash command interception ---
    user_prompt = extract_user_prompt(messages)
    if user_prompt.startswith("/"):
        cmd_result = await handle_command(
            user_prompt,
            settings,
            metrics,
            app.state.http_client,
            control_ok=control.control_denial(request.headers) is None,
        )
        if cmd_result is not None:
            log.info(f"COMMAND: {user_prompt.split()[0]}")
            return JSONResponse({
                "id": f"cmd-{int(time.time())}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "bifrost-system",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": cmd_result},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })
    # --- End slash command interception ---

    # Extract classification inputs
    hint = request.headers.get("X-Complexity-Hint")
    file_count = int(request.headers.get("X-File-Count", "0"))

    # Classify -- or answer from the routing cache, when an operator has turned it on.
    # With the switch off this costs one function call and one boolean: serve_or_classify
    # short-circuits to _classify_for_cache before embedding, hashing or touching the cache.
    classification, routing_td = await routing_cache_serve_path.serve_or_classify(
        prompt=user_prompt,
        file_count=file_count,
        hint=hint,
        classify_fn=_classify_for_cache,
        cache=app.state.routing_cache,
        embed_fn=routing_cache_wiring.embed,
        config_version_fn=_cache_config_version,
    )
    band = classification.band

    # Feed the cache ONLY a genuine classification. Writing a cache-served result back would
    # hand the cache its own output as authoritative, and its errors would then compound with
    # nothing left to correct them. Detached, so a miss is never charged a second embed on the
    # request path -- see routing_cache_wiring.schedule_write_back.
    if app.state.routing_cache is not None and routing_cache_wiring.should_write_back(
        routing_td, hint
    ):
        routing_cache_wiring.schedule_write_back(
            prompt=user_prompt,
            classification=classification,
            cache=app.state.routing_cache,
            cfg_version=_cache_config_version(),
        )
    cascade = get_cascade(band)

    # EGRESS HOLD. When the messages carry private material (privacy_filter.py: credentials,
    # private addresses, user paths, operator terms from BIFROST_PRIVACY_TERMS) or the caller
    # sends X-Bifrost-Egress: local, every cloud tier is dropped from the cascade and the
    # request is served locally. Without this, a failing local tier hands the private prompt
    # to the next tier in the cascade, which may be a cloud one. Nothing local left -> 503,
    # never a cloud send.
    egress_hold = privacy_filter.egress_decision(
        messages,
        request.headers.get("X-Bifrost-Source", ""),
        privacy_filter.egress_header(request.headers),   # every header field (v1.1.0, review 4 S2)
    )
    # LEAK CHECK (v1.1.0, on by default; BIFROST_EGRESS_LEAK_ENFORCE=0 turns it off). This image has no
    # outbound mask, so a CREDENTIAL in the payload is held even when the filter would let the request
    # out -- an exempt source, or BIFROST_PRIVACY_FILTER=off. Exemptions cover private context (paths,
    # addresses, terms), never a key.
    # rc10 (review 9, B4): a payload the router cannot read (SCAN_ERROR) is held ALWAYS -- with the leak check
    # off (BIFROST_EGRESS_LEAK_ENFORCE=0), for an exempt source and with the filter off.
    if not egress_hold:
        _creds = privacy_filter.leak_refusal(messages)
        if _creds:
            egress_hold = "leak:" + ",".join(_creds)
    if egress_hold:
        _pre_n = len(cascade)
        cascade = [t for t in cascade if not is_cloud_tier(t)]
        log.info(f"EGRESS_HOLD {egress_hold}: dropped {_pre_n - len(cascade)} cloud tier(s); "
                 f"band={band.value}")
        if not cascade:
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "message": (
                            f"No local tier is available for {band.value} in "
                            f"{settings.current_mode.value} mode, and this request may not "
                            f"leave the machine ({egress_hold.split(':')[0]})."
                        ),
                        "type": "bifrost_routing_error",
                        "code": "EGRESS_HOLD_NO_LOCAL_TIER",
                        "band": band.value,
                        "hold": egress_hold.split(":")[0],
                    }
                },
            )

    if settings.log_routing_decisions:
        log.info(
            f"ROUTE: band={band.value} confidence={classification.confidence:.2f} "
            f"cascade={[t.value for t in cascade]} "
            f"reason='{classification.reasoning}'"
        )

    if not cascade:
        # No tiers available for this band (e.g., COMPLEX in WORKSHOP_OFFLINE)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": (
                        f"No tiers available for {band.value} in {settings.current_mode.value} mode. "
                        f"Task requires human intervention or mode upgrade."
                    ),
                    "type": "bifrost_routing_error",
                    "code": "FAILED_NEEDS_HUMAN",
                    "band": band.value,
                    "mode": settings.current_mode.value,
                }
            },
        )

    # --- Strategy branching ---
    strategy = settings.default_strategy
    min_band_for_two_pass = ComplexityBand(settings.two_pass_min_band)
    band_order = [ComplexityBand.TRIVIAL, ComplexityBand.MODERATE, ComplexityBand.COMPLEX, ComplexityBand.FRONTIER]

    use_two_pass = (
        strategy == RoutingStrategy.TWO_PASS
        and band_order.index(band) >= band_order.index(min_band_for_two_pass)
        # TWO_PASS sends the prompt to a cloud reviewer; a held request stays INTERACTIVE.
        and not egress_hold
        # rc8 (review 7, B1): nor in an offline mode -- this image has no local reviewer, and an offline
        # mode sends nothing to a cloud tier on any path. two_pass_stream re-checks before its review.
        and not mode_is_offline(settings.current_mode)
    )

    if use_two_pass:
        # --- TWO_PASS: stream draft live, then stream cloud review ---
        local_tier = select_local_tier(band)
        review_provider = get_review_provider(band)
        log.info(
            f"TWO_PASS: band={band.value} draft={local_tier.value} "
            f"review={review_provider}"
        )

        t_start = time.time()

        async def two_pass_with_metrics():
            async for chunk in two_pass_stream(
                messages=messages,
                band=band,
                local_tier=local_tier,
                temperature=temperature,
                max_tokens=max_tokens,
            ):
                yield chunk
            # Record metrics after full pipeline completes
            total_ms = (time.time() - t_start) * 1000
            metrics.record(RoutingEvent(
                timestamp=time.time(),
                band=band,
                tier=local_tier,
                latency_ms=total_ms,
                success=True,
            ))

        return StreamingResponse(
            two_pass_with_metrics(),
            media_type="text/event-stream",
            headers={
                "X-Bifrost-Band": band.value,
                "X-Bifrost-Tier": f"{local_tier.value}+{review_provider}",
                "X-Bifrost-Mode": settings.current_mode.value,
                "X-Bifrost-Strategy": "TWO_PASS",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )

    # --- INTERACTIVE strategy: try first available tier in cascade ---
    # (Full cascade with escalation is AUTOPILOT — Phase 3)
    last_error = None
    for tier in cascade:
        t_start = time.time()
        try:
            result = await dispatch_to_tier(
                tier=tier,
                messages=messages,
                stream=stream,
                temperature=temperature,
                max_tokens=max_tokens,
                caller_thinking=caller_thinking,
            )

            latency_ms = (time.time() - t_start) * 1000
            escalated = tier != cascade[0]

            if stream:
                # Streaming — measure real latency inside the generator
                async def stream_with_headers():
                    first_token_time = None
                    async for chunk in result:
                        if first_token_time is None:
                            first_token_time = time.time()
                        yield chunk
                    # Record metrics after stream completes with real TTFT
                    total_ms = (time.time() - t_start) * 1000
                    ttft_ms = ((first_token_time - t_start) * 1000) if first_token_time else 0
                    metrics.record(RoutingEvent(
                        timestamp=time.time(),
                        band=band,
                        tier=tier,
                        latency_ms=ttft_ms,
                        success=True,
                        escalated=escalated,
                        escalation_from=cascade[0] if escalated else None,
                    ))
                    log.info(
                        f"COMPLETE: tier={tier.value} ttft={ttft_ms:.0f}ms total={total_ms:.0f}ms"
                    )

                resp = StreamingResponse(
                    stream_with_headers(),
                    media_type="text/event-stream",
                    headers={
                        "X-Bifrost-Band": band.value,
                        "X-Bifrost-Tier": tier.value,
                        "X-Bifrost-Mode": settings.current_mode.value,
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                    },
                )
                return resp
            else:
                # Non-streaming — latency is real since we awaited the full response.
                # Recording the reply must never fail the request: an exception here used to
                # reach the `except` below, which ESCALATED -- the same request re-ran on the
                # next tier although this one had answered.
                try:
                    metrics.record(RoutingEvent(
                        timestamp=time.time(),
                        band=band,
                        tier=tier,
                        latency_ms=latency_ms,
                        success=True,
                        escalated=escalated,
                        escalation_from=cascade[0] if escalated else None,
                    ))
                except Exception as _m_exc:
                    log.warning(f"metrics record failed ({type(_m_exc).__name__}); "
                                f"the reply from tier={tier.value} is still delivered")
                response = JSONResponse(content=result)
                add_routing_headers(response, band, tier, classification)
                return response

        except Exception as e:
            last_error = e
            latency_ms = (time.time() - t_start) * 1000
            log.warning(
                f"ESCALATE: tier={tier.value} failed ({type(e).__name__}: {e}), "
                f"trying next in cascade"
            )
            metrics.record(RoutingEvent(
                timestamp=time.time(),
                band=band,
                tier=tier,
                latency_ms=latency_ms,
                success=False,
                escalated=True,
            ))
            continue

    # All tiers exhausted
    log.error(f"FAILED: All tiers exhausted for band={band.value}. Last error: {last_error}")
    return JSONResponse(
        status_code=502,
        content={
            "error": {
                "message": f"All tiers failed for {band.value}. Last error: {str(last_error)}",
                "type": "bifrost_cascade_exhausted",
                "code": "CASCADE_EXHAUSTED",
                "band": band.value,
                "tiers_tried": [t.value for t in cascade],
            }
        },
    )


@app.post("/v1/completions")
async def completions(request: Request):
    """
    OpenAI-compatible completions endpoint.
    Used by Continue.dev for tab autocomplete (FIM).
    Always routes to Tier 1a-coder for speed.
    """
    body = await request.json()
    prompt = body.get("prompt", "")
    stream = body.get("stream", False)
    temperature = body.get("temperature", 0.2)
    max_tokens = body.get("max_tokens", 256)

    tier = Tier.T1A_CODER
    band = ComplexityBand.TRIVIAL

    t_start = time.time()
    try:
        result = await ollama_completion(
            prompt=prompt,
            tier=tier,
            stream=stream,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        latency_ms = (time.time() - t_start) * 1000
        metrics.record(RoutingEvent(
            timestamp=time.time(),
            band=band,
            tier=tier,
            latency_ms=latency_ms,
            success=True,
        ))

        if stream:
            return StreamingResponse(
                result,
                media_type="text/event-stream",
                headers={
                    "X-Bifrost-Band": "TRIVIAL",
                    "X-Bifrost-Tier": "1a-coder",
                    "Cache-Control": "no-cache",
                },
            )
        else:
            response = JSONResponse(content=result)
            response.headers["X-Bifrost-Band"] = "TRIVIAL"
            response.headers["X-Bifrost-Tier"] = "1a-coder"
            return response

    except Exception as e:
        log.error(f"Autocomplete failed: {e}")
        return JSONResponse(
            status_code=502,
            content={"error": {"message": str(e), "type": "bifrost_error"}},
        )


# ---------------------------------------------------------------------------
# Model listing (Continue.dev queries this)
# ---------------------------------------------------------------------------

@app.get("/v1/models")
async def list_models():
    """
    OpenAI-compatible model listing. Exposes BIFROST routing
    as virtual models that Continue.dev can select.
    """
    mode = settings.current_mode.value
    models = [
        {
            "id": "bifrost-auto",
            "object": "model",
            "owned_by": "bifrost",
            "description": f"Auto-routed by complexity ({mode} mode)",
        },
        {
            "id": "bifrost-coder",
            "object": "model",
            "owned_by": "bifrost",
            # Derived from TIER_BACKENDS, never hand-typed: a hand-typed description kept
            # advertising a model after the tier was repointed.
            "description": f"Direct to Tier 1a-coder ({TIER_BACKENDS[Tier.T1A_CODER]['model']})",
        },
        {
            "id": "bifrost-cloud",
            "object": "model",
            "owned_by": "bifrost",
            "description": f"Direct to Tier 3-Claude ({TIER_BACKENDS[Tier.T3_CLAUDE]['model']})",
        },
    ]
    return {"object": "list", "data": models}


# ---------------------------------------------------------------------------
# BIFROST-specific endpoints
# ---------------------------------------------------------------------------

@app.get("/status")
async def status():
    """BIFROST system status."""
    return {
        "router": "online",
        "mode": settings.current_mode.value,
        "profile": settings.bifrost_profile.value,
        "strategy": settings.default_strategy.value,
        "cloud_configured": {
            "groq": bool(settings.groq_api_key),
            "gemini": bool(settings.gemini_api_key),
            "anthropic": bool(settings.anthropic_api_key),
        },
        "two_pass": {
            "active_reviewers": {
                "MODERATE": get_review_provider(ComplexityBand.MODERATE),
                "COMPLEX": get_review_provider(ComplexityBand.COMPLEX),
                "FRONTIER": get_review_provider(ComplexityBand.FRONTIER),
            },
            "min_band": settings.two_pass_min_band,
            "local_timeout": settings.two_pass_local_timeout,
        },
        "routing_cache": routing_cache_wiring.status(app.state.routing_cache),
        "metrics": metrics.summary(),
    }


@app.post("/strategy")
async def set_strategy(request: Request):
    """Switch routing strategy: INTERACTIVE, TWO_PASS, or AUTOPILOT. Needs X-Bifrost-Control (rc8)."""
    _denied = control.control_denial(request.headers)
    if _denied is not None:
        return JSONResponse(status_code=_denied[0], content={"error": _denied[1]})
    body = await request.json()
    strategy_str = body.get("strategy", "").upper()

    try:
        new_strategy = RoutingStrategy(strategy_str)
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={
                "error": f"Invalid strategy: {strategy_str}. "
                f"Use: {', '.join(s.value for s in RoutingStrategy)}"
            },
        )

    old = settings.default_strategy
    settings.default_strategy = new_strategy
    log.info(f"STRATEGY: {old.value} -> {new_strategy.value}")

    return {
        "strategy": new_strategy.value,
        "previous": old.value,
        "two_pass_config": {
            "active_reviewers": {
                "MODERATE": get_review_provider(ComplexityBand.MODERATE),
                "COMPLEX": get_review_provider(ComplexityBand.COMPLEX),
                "FRONTIER": get_review_provider(ComplexityBand.FRONTIER),
            },
            "min_band": settings.two_pass_min_band,
        },
    }


@app.get("/metrics")
async def prometheus_metrics():
    """Prometheus exposition format endpoint — scraped by Hearth Prometheus."""
    body, content_type = metrics.prometheus_export()
    return Response(content=body, media_type=content_type)


@app.get("/metrics/summary")
async def metrics_summary():
    """Routing metrics summary."""
    return metrics.summary()


@app.get("/metrics/recent")
async def metrics_recent(n: int = 20):
    """Recent routing events."""
    return metrics.recent(n)


@app.get("/cascade/{band}")
async def show_cascade(band: str):
    """Show the cascade for a given complexity band in current mode."""
    try:
        b = ComplexityBand(band.upper())
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"error": f"Invalid band: {band}. Use TRIVIAL/MODERATE/COMPLEX/FRONTIER"},
        )
    cascade = get_cascade(b)
    return {
        "band": b.value,
        "mode": settings.current_mode.value,
        "cascade": [t.value for t in cascade],
        "backends": [
            {"tier": t.value, **TIER_BACKENDS[t]}
            for t in cascade
        ],
    }


@app.post("/classify")
async def classify_request(request: Request):
    """Debug endpoint: classify a prompt without routing."""
    body = await request.json()
    prompt = body.get("prompt", "")
    hint = body.get("hint")
    file_count = body.get("file_count", 0)

    result = classify(prompt=prompt, file_count=file_count, hint=hint)
    cascade = get_cascade(result.band)

    return {
        "band": result.band.value,
        "confidence": round(result.confidence, 3),
        "reasoning": result.reasoning,
        "scores": result.scores,
        "cascade": [t.value for t in cascade],
        "mode": settings.current_mode.value,
    }


@app.post("/mode")
async def set_mode(request: Request):
    """
    Manually override operating mode.
    In production, the Arbiter sets this via Broadcaster state.
    For Phase 1 testing, manual override is useful.
    Needs X-Bifrost-Control (rc8, review 7, S3). The mode lives in memory only: a restart returns to
    the configured default.
    """
    _denied = control.control_denial(request.headers)
    if _denied is not None:
        return JSONResponse(status_code=_denied[0], content={"error": _denied[1]})
    body = await request.json()
    mode_str = body.get("mode", "").upper()
    try:
        new_mode = OperatingMode(mode_str)
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"error": f"Invalid mode: {mode_str}. Valid: {[m.value for m in OperatingMode]}"},
        )

    old_mode = settings.current_mode
    settings.current_mode = new_mode
    log.info(f"MODE CHANGE: {old_mode.value} → {new_mode.value}")

    return {
        "previous": old_mode.value,
        "current": new_mode.value,
        "cascade_tables": {
            band.value: [t.value for t in get_cascade(band)]
            for band in ComplexityBand
        },
    }


# ---------------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "service": "bifrost-router"}


@app.get("/")
async def root():
    return {
        "service": "BIFROST Complexity Router",
        "version": ROUTER_VERSION,
        "mode": settings.current_mode.value,
        "docs": "/docs",
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
        log_level="info",
        loop="asyncio",       # rc13 (review A, F3): the transport guard patches asyncio's loops, not uvloop
    )
