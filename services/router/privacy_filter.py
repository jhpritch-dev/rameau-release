# SPDX-License-Identifier: Apache-2.0
"""Privacy filter for cascade-routed cloud egress.

WHAT IT DECIDES. Not what to mask. It decides whether a cascade-routed request may reach a
cloud tier AT ALL. When the messages carry private material, the router drops every cloud tier
from the cascade and the request is served locally. Masking a few tokens is not enough when the
surrounding text leaves too, so the request is held instead.

WHAT IT DOES NOT COVER. A request with no local tier left in its cascade is refused (503) rather
than sent to the cloud; nothing here rewrites the cascade tables.

CONFIG (environment, read per call, so a change takes effect without a restart):
  BIFROST_PRIVACY_FILTER          "on" (default) | "off" -- kill switch
  BIFROST_PRIVACY_EXEMPT_SOURCES  comma list of request source labels (the X-Bifrost-Source
                                  header) exempt from the filter. Default: empty.
  BIFROST_PRIVACY_TERMS           comma list of operator-private terms (hostnames, user names,
                                  project names), matched case-insensitively on word boundaries.
                                  Default: empty. Kept OUT of the source on purpose -- set it in
                                  your deployment environment, never in this file.

A caller can also force a request local with the header `X-Bifrost-Egress: local`; that
directive applies to every source, exempt or not.

Never raises: a scanner fault must not take the request down. On an internal error it returns
the kind "SCAN_ERROR", which HOLDS the request local -- an unreadable request fails safe, not open.

The built-in pattern set below is the same set the published `egress_guard.py` defines; when
that module is importable (the full source under harness/router), its list is used so the two
cannot drift. The router image does not ship egress_guard.py, so it uses the copy here.
"""
import os
import re

_BUILTIN_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("SECRET", re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}"
                          r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b")),
    ("BEARER", re.compile(r"(?i)\bbearer\s+(?!__BIFROST_)[A-Za-z0-9._\-]{16,}")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("WINPATH", re.compile(r"[A-Za-z]:\\Users\\[^\\/:*?\"<>|\r\n]+")),
    ("NIXPATH", re.compile(r"/(?:home|Users)/[^/\s\"':;,]+")),
    ("PRIVIP", re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])"
                          r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}\b")),
    ("JWT", re.compile(r"(?<![A-Za-z0-9_.-])eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
                       r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])")),
    ("HEXSECRET", re.compile(r"\b(?![A-Fa-f0-9]{40}\b)[A-Fa-f0-9]{40,}\b")),
]

try:  # the full published source carries egress_guard; the image does not
    from egress_guard import _PATTERNS as _BASE_PATTERNS
except Exception:  # noqa: BLE001
    _BASE_PATTERNS = _BUILTIN_PATTERNS

_EXTRA_PATTERNS: list[tuple[str, re.Pattern]] = [
    # Windows user path written with forward slashes (WINPATH above needs backslashes).
    ("WINPATH", re.compile(r"\b[A-Za-z]:/Users/[^/\s\"'<>|]+")),
    # Carrier-grade NAT, the 100.64-127 block (used by several overlay VPNs).
    ("CGNAT", re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b")),
    # PEM private key block.
    ("PEM", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    # credential-shaped assignment: password=..., api_key: ..., token = "..."
    ("KEYVALUE", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token)"
                            r"\s*[:=]\s*[\"']?(?!__BIFROST_)[^\s\"']{6,}")),
]


def filter_enabled() -> bool:
    return os.environ.get("BIFROST_PRIVACY_FILTER", "on").strip().lower() not in ("off", "0", "false", "no")


def exempt_sources() -> frozenset[str]:
    raw = os.environ.get("BIFROST_PRIVACY_EXEMPT_SOURCES", "")
    return frozenset(s.strip().lower() for s in raw.split(",") if s.strip())


def _terms_pattern() -> re.Pattern | None:
    terms = [t.strip() for t in os.environ.get("BIFROST_PRIVACY_TERMS", "").split(",") if t.strip()]
    if not terms:
        return None
    return re.compile(r"(?i)(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(re.escape(t) for t in terms))


def _texts(messages) -> list[str]:
    out = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    out.append(part["text"])
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") if isinstance(tc, dict) else None
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                out.append(fn["arguments"])
    return out


def private_kinds(messages) -> list[str]:
    """Sorted list of the private-material kinds present in `messages` (empty = may egress)."""
    try:
        found = set()
        pats = list(_BASE_PATTERNS) + _EXTRA_PATTERNS
        terms = _terms_pattern()
        for text in _texts(messages):
            for kind, rx in pats:
                if kind not in found and rx.search(text):
                    found.add(kind)
            if terms is not None and "TERM" not in found and terms.search(text):
                found.add("TERM")
        return sorted(found)
    except Exception:  # noqa: BLE001
        return ["SCAN_ERROR"]


def egress_decision(messages, source: str, egress_header: str | None) -> str | None:
    """None = cloud tiers may stay in the cascade. Otherwise the hold reason:
      'directed:local'           the caller sent X-Bifrost-Egress: local
      'privacy:<KIND>,<KIND>'    the filter found private material
    The directive applies to every source; the filter skips exempt sources."""
    if (egress_header or "").strip().lower() == "local":
        return "directed:local"
    if not filter_enabled() or (source or "").strip().lower() in exempt_sources():
        return None
    kinds = private_kinds(messages)
    return ("privacy:" + ",".join(kinds)) if kinds else None
