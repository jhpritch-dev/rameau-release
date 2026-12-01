# SPDX-License-Identifier: Apache-2.0
"""Privacy filter for cloud egress.

WHAT IT DECIDES. Not what to mask. It decides whether a request may reach a cloud tier AT ALL.
When the messages carry private material, the router drops every cloud tier and the request is
served locally. Masking a few tokens is not enough when the surrounding text leaves too, so the
request is held instead.

WHAT IT DOES NOT COVER. A request with no local tier left is refused (503,
EGRESS_HOLD_NO_LOCAL_TIER) rather than sent to the cloud; nothing here rewrites the cascade tables.
What it catches and what it misses is listed, with a test per row, in the README's "Privacy
filter" section -- treat that table as the contract, not this docstring.

CONFIG (environment, read per call, so a change takes effect without a restart):
  BIFROST_PRIVACY_FILTER          "on" (default) | "off" -- kill switch
  BIFROST_PRIVACY_EXEMPT_SOURCES  comma list of request source labels (the X-Bifrost-Source
                                  header) exempt from the filter. Default: empty. The header is a
                                  caller HINT, not authentication -- see the README.
  BIFROST_PRIVACY_TERMS           comma list of operator-private terms (hostnames, user names,
                                  project names), matched case-insensitively on word boundaries.
                                  Default: empty. Kept OUT of the source on purpose -- set it in
                                  your deployment environment, never in this file.

THE X-Bifrost-Egress HEADER. `cloud` asks for no directive (the filter still decides, except where a
direct address honours it -- see the README). ANY other non-empty value -- `local`, `Local`,
`local, cloud`, `local-only`, a typo -- holds the request local: a directive that cannot be read
fails closed (v1.1-rc4, review 3). The directive applies to every source, exempt or not.

Never raises: a scanner fault must not take the request down. On an internal error it returns
the kind "SCAN_ERROR", which HOLDS the request local -- an unreadable request fails safe, not open.

The credential shapes come from egress_shapes.py, the same definitions the outbound mask uses
(v1.1-rc4, review 3, B2). This file and egress_shapes.py are byte-identical in harness/router and
services/router.
"""
import os
import re

import egress_shapes as _shapes

# ---- the hold's pattern set ------------------------------------------------------------------------
# kind -> (pattern, predicate or None). A predicate decides whether a match IS private material.
_PRIVATE_V4 = (r"(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254"
               r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}")
# not after a version operator or a v (a four-part version pinned with == or written v-prefixed), not
# the first four parts of a longer
# dotted run (a five-part version)
_NOT_A_VERSION = r"(?<![=<>~!]=)(?<![<>vV])"

_EMAIL = re.compile(r"\b(?!git@[A-Za-z0-9.\-]+:)[A-Za-z0-9._%+\-]+@(?P<domain>[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b")
_WINPATH = re.compile(r"(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/]Users[\\/](?P<user>[^\\/:*?\"<>|\r\n\s]+)")
_NIXPATH = re.compile(r"/(?:home|Users)/(?P<user>[^/\s\"':;,]+)")
_PRIVIP = re.compile(_NOT_A_VERSION + r"\b" + _PRIVATE_V4 + r"\b(?!\.\d)")
# Carrier-grade NAT, 100.64/10 (overlay VPNs) -- reported as its own kind as well as PRIVIP.
_CGNAT = re.compile(_NOT_A_VERSION + r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b(?!\.\d)")
# an IPv6 unique-local address (fc00::/7) with at least one hextet after the prefix -- the bare prefix
# `fd00::` or `fc00::/7` names a range, not a host (rc4)
_PRIVIP6 = re.compile(r"(?i)(?<![0-9a-f:])f[cd][0-9a-f]{2}:(?:[0-9a-f]{0,4}:){1,6}[0-9a-f]{1,4}(?![0-9a-f:])")
# a UNC path names a host and a share (\\fileserver\finance\...)
_UNCPATH = re.compile(r"(?<![\\\w])\\\\[A-Za-z0-9][A-Za-z0-9.\-]+\\[A-Za-z0-9$._\-]+")
# a host on a private DNS suffix -- internal, local, lan, corp, intranet, home.arpa (rc4). Not code: the
# suffix word used as a call or inside an attribute chain, or after a well-known namespace, is not a
# hostname.
_INTERNAL_HOST = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?P<host>[A-Za-z0-9][A-Za-z0-9\-]*(?:\.[A-Za-z0-9\-]+)*)"
                            r"\.(?:local|internal|lan|corp|intranet|home\.arpa)\b(?![(\[]|\.[A-Za-z_])")
_CODE_LEFT = re.compile(r"(?i)^(?:self|this|cls|os|sys|threading|asyncio|contextvars|config|cfg|settings|app|ctx"
                        r"|obj|module|np|pd|torch|tf|_[a-z_]*)$")
# a bare 64-hex (or any 41+ hex run): nothing distinguishes it from a key. A LABELLED digest
# (sha256:..., image@sha256:...) and a 40-hex git SHA-1 are not secrets.
_HEXSECRET = re.compile(r"(?<![Ss][Hh][Aa]1[:=])(?<![Ss][Hh][Aa]\d{3}[:=])\b(?![A-Fa-f0-9]{40}\b)[A-Fa-f0-9]{40,}\b")

# RFC 2606 / RFC 6761 reserve these names for documentation and testing; nobody receives mail there.
# GitHub's noreply domain forwards nowhere either (rc4).
_EXAMPLE_DOMAIN = re.compile(r"(?i)(?:^|\.)(?:example\.(?:com|org|net)|example|test|invalid|localhost"
                             r"|noreply\.github\.com)$")
# a placeholder user in a documentation path names nobody (deliberately short: a word that could be
# someone's account name -- alice, admin, dev -- still holds)
_PLACEHOLDER_USERS = frozenset({
    "user", "username", "user-name", "user_name", "you", "your-name", "your_name", "yourname",
    "yourusername", "your-username", "public", "default", "all users", "<user>", "<username>",
    "<you>", "$user", "${user}", "%username%", "$env:username", "me", "shared",
})


def _user_is_placeholder(user: str) -> bool:
    return user.strip().lower() in _PLACEHOLDER_USERS


def _host_is_private(m: re.Match) -> bool:
    first = m.group("host").split(".")[0]
    return not _CODE_LEFT.match(first)


_HOLD_KINDS: list[tuple[str, re.Pattern, object]] = (
    [(k, rx, pred) for k, rx, _grp, pred in _shapes.CREDENTIAL_SHAPES]
    + [
        ("EMAIL", _EMAIL, lambda m: not _EXAMPLE_DOMAIN.search(m.group("domain"))),
        ("WINPATH", _WINPATH, lambda m: not _user_is_placeholder(m.group("user"))),
        ("NIXPATH", _NIXPATH, lambda m: not _user_is_placeholder(m.group("user"))),
        ("UNCPATH", _UNCPATH, None),
        ("PRIVIP", _PRIVIP, None),
        ("CGNAT", _CGNAT, None),
        ("PRIVIP6", _PRIVIP6, None),
        ("INTERNALHOST", _INTERNAL_HOST, _host_is_private),
        ("HEXSECRET", _HEXSECRET, None),
    ]
)


def _kind_present(rx: re.Pattern, pred, text: str) -> bool:
    if pred is None:
        return rx.search(text) is not None
    return any(pred(m) for m in rx.finditer(text))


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


class _Unreadable(Exception):
    """A message shape the scanner does not understand. Raised so private_kinds HOLDS the request
    (SCAN_ERROR) instead of skipping text it could not read."""


def _strings(value, out, depth=0):
    """Every string inside a JSON-like value: str, list/tuple, dict (keys and values), scalars
    skipped. Fails closed on anything else, and on nesting deeper than 32."""
    if depth > 32:
        raise _Unreadable("nesting too deep")
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                out.append(k)
            _strings(v, out, depth + 1)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _strings(v, out, depth + 1)
    elif value is None or isinstance(value, (bool, int, float)):
        pass
    else:
        raise _Unreadable(type(value).__name__)


def _texts(messages) -> list[str]:
    """All text a cloud tier would receive from `messages`: every string anywhere in a message (the
    role excepted). A message that is not a dict raises _Unreadable -> SCAN_ERROR hold."""
    out: list[str] = []
    if messages is None:
        return out
    if not isinstance(messages, (list, tuple)):
        raise _Unreadable("messages is %s" % type(messages).__name__)
    for m in messages:
        if not isinstance(m, dict):
            raise _Unreadable("message is %s" % type(m).__name__)
        for key, value in m.items():
            if key == "role":
                continue
            _strings(value, out)
    return out


def private_kinds(messages, tools=None) -> list[str]:
    """Sorted list of the private-material kinds present in `messages` (empty = may egress).
    `tools` (the request's tool definitions) is scanned too: a cloud tier receives them as well."""
    try:
        found = set()
        terms = _terms_pattern()
        texts = _texts(messages)
        if tools is not None:
            _strings(tools, texts)
        for text in texts:
            for kind, rx, pred in _HOLD_KINDS:
                if kind not in found and _kind_present(rx, pred, text):
                    found.add(kind)
            if terms is not None and "TERM" not in found and terms.search(text):
                found.add("TERM")
        return sorted(found)
    except Exception:  # noqa: BLE001
        return ["SCAN_ERROR"]


def directive(egress_header: str | None) -> str | None:
    """The caller's X-Bifrost-Egress directive: None (absent or empty), "cloud", or "local". Any value
    other than exactly `cloud` (case and surrounding space ignored) is "local" -- fail closed (rc4)."""
    v = (egress_header or "").strip().lower()
    if not v:
        return None
    return "cloud" if v == "cloud" else "local"


def egress_decision(messages, source: str, egress_header: str | None, tools=None) -> str | None:
    """None = cloud tiers may stay in the cascade. Otherwise the hold reason:
      'directed:local'           the caller sent an X-Bifrost-Egress directive other than `cloud`
      'privacy:<KIND>,<KIND>'    the filter found private material
    The directive applies to every source; the filter skips exempt sources."""
    if directive(egress_header) == "local":
        return "directed:local"
    if not filter_enabled() or (source or "").strip().lower() in exempt_sources():
        return None
    kinds = private_kinds(messages, tools)
    return ("privacy:" + ",".join(kinds)) if kinds else None


def forward_headers(headers) -> dict:
    """The privacy headers an INTERNAL re-dispatch must carry (X-Bifrost-Egress, X-Bifrost-Source).
    v1.1-rc4 (review 3, B1): the A2A endpoint looped back to /v1/chat/completions without them, so a
    request marked `local` lost its directive on the way. `headers` is any mapping with .get()."""
    out = {}
    for name in ("X-Bifrost-Egress", "X-Bifrost-Source"):
        try:
            v = headers.get(name)
        except Exception:  # noqa: BLE001
            v = None
        if v:
            out[name] = v
    return out
