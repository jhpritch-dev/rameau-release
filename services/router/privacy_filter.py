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
    # credential-shaped assignment: password=..., api_key: ..., token = "...". The match only FINDS
    # the shape; _keyvalue_is_credential below decides whether the value is a credential or code.
    # A quoted key (JSON / YAML: "password": "...") counts as well -- v1.1-rc3.
    ("KEYVALUE", re.compile(r"(?i)\b(?P<key>password|passwd|pwd|secret|api[_-]?key|access[_-]?key"
                            r"|auth[_-]?token|token)[\"']?\s*[:=]\s*(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'"
                            r"|\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}|\{[^{}\s]*\}|[^\s\"',;)\]}]+)")),
    # v1.1-rc3 (review 2, SF4): a UNC path names a host and a share (\\fileserver\finance\...).
    ("UNCPATH", re.compile(r"(?<![\\\w])\\\\[A-Za-z0-9][A-Za-z0-9.\-]+\\[A-Za-z0-9$._\-]+")),
    # v1.1-rc3 (review 2, SF4): an IPv6 unique-local address (fc00::/7), the v6 private range.
    ("PRIVIP6", re.compile(r"(?i)(?<![0-9a-f:])f[cd][0-9a-f]{2}:(?:[0-9a-f]{0,4}:){1,6}[0-9a-f]{0,4}"
                           r"(?![0-9a-f:])")),
]

# v1.1-rc2 (review SF1): the HOLD decision uses tighter versions of three shared patterns. The
# masking gate (egress_guard.sanitize_outbound) keeps its own, broader set -- masking a version
# string or a digest is harmless there, but HOLDING a request on one sends an ordinary code prompt
# to a 503 in a mode whose band is cloud-only. Keyed by kind; replaces the base pattern of that kind.
_HOLD_OVERRIDES: dict[str, re.Pattern] = {
    # not after a version operator or a v (a four-part version pinned with ==, >=, ~= or written
    # v-prefixed, whose first part happens to be 10), and not the first four parts of a longer
    # dotted run (a five-part version)
    "PRIVIP": re.compile(r"(?<![=<>~!]=)(?<![<>vV])\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])"
                         r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}\b(?!\.\d)"),
    "CGNAT": re.compile(r"(?<![=<>~!]=)(?<![<>vV])\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b(?!\.\d)"),
    # a LABELLED digest (sha256:..., sha512=..., image@sha256:...) is not a secret. A BARE 64-hex
    # still holds: nothing distinguishes it from a 64-hex key.
    "HEXSECRET": re.compile(r"(?<![Ss][Hh][Aa]1[:=])(?<![Ss][Hh][Aa]\d{3}[:=])"
                            r"\b(?![A-Fa-f0-9]{40}\b)[A-Fa-f0-9]{40,}\b"),
    # v1.1-rc3 (review 2, SF4): a Windows user path in ANY case, either slash (an all-lower-case one was missed).
    # One pattern for both WINPATH entries; the user segment is group "user" for the exemption below.
    "WINPATH": re.compile(r"(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/]Users[\\/](?P<user>[^\\/:*?\"<>|\r\n\s]+)"),
    "NIXPATH": re.compile(r"/(?:home|Users)/(?P<user>[^/\s\"':;,]+)"),
    # an scp-style git remote (git@github.com:org/repo.git) is not an e-mail address (rc2)
    "EMAIL": re.compile(r"\b(?!git@[A-Za-z0-9.\-]+:)[A-Za-z0-9._%+\-]+@(?P<domain>[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b"),
}

# ---- v1.1-rc3 (review 2, SF4): matches that are not private material ------------------------------
# RFC 2606 / RFC 6761 reserve these names for documentation and testing; nobody receives mail there.
_EXAMPLE_DOMAIN = re.compile(r"(?i)(?:^|\.)(?:example\.(?:com|org|net)|example|test|invalid|localhost)$")
# a placeholder user in a documentation path (a home directory named user, Public or <you>) names nobody
# (deliberately short: a word that could be someone's account name -- alice, admin, dev -- still holds)
_PLACEHOLDER_USERS = frozenset({
    "user", "username", "user-name", "user_name", "you", "your-name", "your_name", "yourname",
    "yourusername", "your-username", "public", "default", "all users", "<user>", "<username>",
    "<you>", "$user", "${user}", "%username%", "$env:username",
})


def _user_is_placeholder(user: str) -> bool:
    return user.strip().lower() in _PLACEHOLDER_USERS


# A value that is a TEMPLATE or a REFERENCE, not a literal: ${X}, {{x}}, {x}, <your-token>, %X%,
# $X / $env:X (an environment variable -- upper-case by convention, so $ecretPass still holds).
_KV_TEMPLATE = re.compile(r"^(?:\$\{[^}\s]*\}|\{\{[^}]*\}\}|\{[A-Za-z_][\w.\-]*\}|<[^<>\s][^<>]*>"
                          r"|%[A-Za-z_]\w*%|\$(?:env:)?[A-Z_][A-Z0-9_]*|\$env:[A-Za-z_]\w*)$")
# A value that is MASKED or a stand-in: ********, xxxxxx, ••••••, <redacted>, REDACTED, changeme ...
_KV_MASKED = re.compile(r"(?i)^(?:[*x\u2022.\-_#]+|\[?redacted\]?|<redacted>|changeme|change-me|placeholder"
                        r"|none|null|nil|true|false|undefined)$")
# Code: a call, a subscript, or an attribute of a well-known configuration namespace.
_KV_CALL = re.compile(r"^[A-Za-z_][\w.]*\s*[(\[]")
_KV_NAMESPACE = re.compile(r"(?i)^(?:self|this|cls|os|env|environ|process|config|cfg|conf|settings|secrets"
                           r"|ctx|context|args|opts|options|params|request|req|vault|app|creds|credentials"
                           r"|st|props|state|data)\.[A-Za-z_]")
# A bare identifier with an underscore (access_token, API_KEY) is a variable or constant reference.
# Known gap, documented: an UNQUOTED literal password that contains an underscore passes too.
_KV_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*$")


def _keyvalue_is_credential(m: re.Match) -> bool:
    """True if a KEYVALUE match carries a credential-like LITERAL. Literal values hold; masked values,
    templates, references and code do not. Replaces rc2's single regex, which let a dotted literal
    (password=Summer2024.Pass, read as an attribute) and a $-led one (password=$ecretPass) through."""
    key = m.group("key").lower()
    raw = m.group("val")
    quoted = raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2
    val = raw[1:-1] if quoted else raw
    val = val.strip()
    if len(val) < 6 or val.startswith("__BIFROST_"):
        return False
    if _KV_TEMPLATE.match(val) or _KV_MASKED.match(val):
        return False
    if key == "pwd" and re.match(r"^(?:[/~]|[A-Za-z]:[\\/])", val):
        return False          # `pwd: /var/www` -- a shell's working directory, not a password
    if not quoted:
        if _KV_CALL.match(val) or _KV_NAMESPACE.match(val) or _KV_IDENTIFIER.match(val):
            return False      # code: useToken(), os.environ["PW"], cfg.secret, access_token, API_KEY
    return True


# kind -> predicate(match) -> True if the match IS private material. Kinds without one always count.
_MATCH_IS_PRIVATE = {
    "KEYVALUE": _keyvalue_is_credential,
    "EMAIL": lambda m: not _EXAMPLE_DOMAIN.search(m.group("domain")),
    "NIXPATH": lambda m: not _user_is_placeholder(m.group("user")),
    "WINPATH": lambda m: not _user_is_placeholder(m.group("user")),
}


def _hold_patterns() -> list[tuple[str, re.Pattern]]:
    seen, out = set(), []
    for k, rx in list(_BASE_PATTERNS) + _EXTRA_PATTERNS:
        if k in _HOLD_OVERRIDES:
            if k in seen:
                continue          # one override pattern replaces every base/extra entry of its kind
            seen.add(k)
            rx = _HOLD_OVERRIDES[k]
        out.append((k, rx))
    return out


def _kind_present(kind: str, rx: re.Pattern, text: str) -> bool:
    check = _MATCH_IS_PRIVATE.get(kind)
    if check is None:
        return rx.search(text) is not None
    return any(check(m) for m in rx.finditer(text))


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
    (SCAN_ERROR) instead of skipping text it could not read -- review SF4, v1.1-rc2."""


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
    """All text a cloud tier would receive from `messages`.

    v1.1-rc2 (review SF4): this used to read only string content, list parts with a "text" key and
    string tool-call arguments, and SKIPPED everything else silently -- a non-dict message, dict
    content, dict tool-call arguments (ollama's native shape) and nested tool_result content all
    came out as "nothing private". Now every string anywhere in a message is scanned, and a message
    that is not a dict raises _Unreadable, which private_kinds turns into a SCAN_ERROR hold."""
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

    `tools` (the request's tool definitions) is scanned too, v1.1-rc3 (review 2): a cloud tier
    receives the tool schemas with the messages, and a description can name a path or a host."""
    try:
        found = set()
        pats = _hold_patterns()
        terms = _terms_pattern()
        texts = _texts(messages)
        if tools is not None:
            _strings(tools, texts)
        for text in texts:
            for kind, rx in pats:
                if kind not in found and _kind_present(kind, rx, text):
                    found.add(kind)
            if terms is not None and "TERM" not in found and terms.search(text):
                found.add("TERM")
        return sorted(found)
    except Exception:  # noqa: BLE001
        return ["SCAN_ERROR"]


def egress_decision(messages, source: str, egress_header: str | None, tools=None) -> str | None:
    """None = cloud tiers may stay in the cascade. Otherwise the hold reason:
      'directed:local'           the caller sent X-Bifrost-Egress: local
      'privacy:<KIND>,<KIND>'    the filter found private material
    The directive applies to every source; the filter skips exempt sources."""
    if (egress_header or "").strip().lower() == "local":
        return "directed:local"
    if not filter_enabled() or (source or "").strip().lower() in exempt_sources():
        return None
    kinds = private_kinds(messages, tools)
    return ("privacy:" + ",".join(kinds)) if kinds else None
