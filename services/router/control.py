"""Authentication for the image router's state-changing controls (v1.1.0-rc8, review 7, S3).

POST /mode, POST /strategy and the `/review on|off` slash command change how every later request is
routed -- `/review on` switches TWO_PASS on, which sends prompts to a cloud reviewer. Before rc8 any
client could call them. They now need the shared secret in BIFROST_CONTROL_TOKEN, sent as the
`X-Bifrost-Control` header -- the same rule the published source (harness/router) already had.

FAIL CLOSED: with no token configured every mutation is refused (503, so an operator can tell
"not configured" from "wrong secret", 401). The token is read per call, so a restart is not needed
after setting it and tests can set it per case.
"""
from __future__ import annotations

import hmac
import os


def control_token() -> str:
    return os.environ.get("BIFROST_CONTROL_TOKEN", "").strip()


def control_denial(headers) -> tuple[int, str] | None:
    """None when the caller may change router state, else (status, error message)."""
    token = control_token()
    if not token:
        return 503, "control endpoints disabled: BIFROST_CONTROL_TOKEN is not set"
    try:
        supplied = (headers.get("X-Bifrost-Control") or "") if headers is not None else ""
    except Exception:  # noqa: BLE001
        supplied = ""
    # compare_digest, not ==, so the comparison does not leak the secret through timing.
    if not supplied or not hmac.compare_digest(supplied.encode(), token.encode()):
        return 401, "unauthorized: X-Bifrost-Control header required"
    return None
