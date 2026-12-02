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
# not after a version operator (a four-part version pinned with ==, >=, ~=, !=, <=), not glued to a
# letter, digit or dot (v10.1.2.3, a longer dotted run), not the first four parts of a five-part version.
# An underscore does not glue (host_10.1.2.3 holds). A single < or > is decided by _ip_context_ok.
_NOT_A_VERSION = r"(?<![=<>~!]=)(?<![0-9A-Za-z.])"

_EMAIL = re.compile(r"(?<!//)\b(?!git@[A-Za-z0-9.\-]+:)[A-Za-z0-9._%+\-]+@(?P<domain>[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b")
_WINPATH = re.compile(r"(?i)(?<![A-Za-z0-9])[A-Za-z]:(?:[\\/]+)Users(?:[\\/]+)(?P<user>[^\\/:*?\"<>|\r\n\s]+)")
_NIXPATH = re.compile(r"/(?:home|Users)/(?P<user>[^/\s\"':;,]+)")
_PRIVIP = re.compile(_NOT_A_VERSION + _PRIVATE_V4 + r"\b(?!\.\d)")
# Carrier-grade NAT, 100.64/10 (overlay VPNs) -- reported as its own kind as well as PRIVIP.
_CGNAT = re.compile(_NOT_A_VERSION + r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b(?!\.\d)")
# an IPv6 unique-local address (fc00::/7) with at least one hextet after the prefix -- the bare prefix
# `fd00::` or `fc00::/7` names a range, not a host (rc4)
_PRIVIP6 = re.compile(r"(?i)(?<![0-9a-f:])f[cd][0-9a-f]{2}:(?:[0-9a-f]{0,4}:){1,6}[0-9a-f]{1,4}(?![0-9a-f:])")
# a UNC path names a host and a share (\\fileserver\finance\...)
_UNCPATH = re.compile(r"(?<![\\\w])\\{2,}[A-Za-z0-9][A-Za-z0-9.\-]+\\+[A-Za-z0-9$._\-]+")
# a host on a private DNS suffix -- internal, local, lan, corp, intranet, home.arpa (rc4). Not code: the
# suffix word used as a call or inside an attribute chain, or after a well-known namespace, is not a
# hostname.
_INTERNAL_HOST = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?P<host>[A-Za-z0-9][A-Za-z0-9\-]*(?:\.[A-Za-z0-9\-]+)*)"
                            r"\.(?:local|internal|lan|corp|intranet|home\.arpa)\b(?![(\[]|\.[A-Za-z_])")
_CODE_LEFT = re.compile(r"(?i)^(?:self|this|cls|os|sys|threading|asyncio|contextvars|config|cfg|settings|app|ctx"
                        r"|obj|module|np|pd|torch|tf|_[a-z_]*)$")
# a hex run of 32+ with a credential word before it on the line (egress_shapes.hex_is_credential, rc6):
# a bare digest, a git SHA, an image id or a dash-less UUID is not a secret.
_HEXSECRET = _shapes.HEXSECRET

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
    # the default account of a CI runner or a stock cloud image (rc5, review 4, S6)
    "runner", "ubuntu", "ec2-user", "vagrant", "circleci", "travis",
})


def _user_is_placeholder(user: str) -> bool:
    return user.strip().lower() in _PLACEHOLDER_USERS


# Code syntax around a dotted name: assigned to, called, subscripted, or itself the right-hand side of an
# assignment, a return, or a call argument. Only THEN does a well-known code name on the left (self, app,
# config, ...) make `app.<suffix>` an attribute rather than a host. A URL, an ssh/curl target or a bare
# mention in prose is a host (rc5, review 4, S4).
_CODE_AFTER = re.compile(r"^\s*(?:[=(\[]|\)|,)")
_CODE_BEFORE = re.compile(r"(?:[=(,]|\breturn|\bawait)\s*$")


def _host_is_private(m: re.Match) -> bool:
    first = m.group("host").split(".")[0]
    if not _CODE_LEFT.match(first):
        return True
    before = m.string[max(0, m.start() - 40):m.start()]
    after = m.string[m.end():m.end() + 8]
    if before.endswith(("://", "@")) or re.match(r"^:\d", after) or after.startswith("/"):
        return True           # a URL, a user@host, host:port, host/path
    return not (_CODE_AFTER.match(after) or _CODE_BEFORE.search(before))


def _ip_context_ok(m: re.Match) -> bool:
    """A private address right after a single < or > is a version bound (pkg<ADDR) only when a package
    name sits against it. A tag (<host>ADDR</host>), an angle-bracketed address (<ADDR>) and a shell
    redirect (ping >ADDR) hold (rc5, review 4, S3). ADDR: any private four-part address."""
    i = m.start()
    s = m.string
    if i == 0 or s[i - 1] not in "<>":
        return True
    if i < 2 or not re.match(r"[A-Za-z0-9_\])]", s[i - 2]):
        return True           # nothing glued before the bracket: not a version bound
    if s[i - 1] == ">" and re.search(r"<[A-Za-z][\w:.\-]*(?:\s[^<>]*)?$", s[max(0, i - 120):i - 1]):
        return True           # the end of an opening tag
    return False


# rc11 (review 10, S): `git@host` / `hg@host` after `ssh`, `scp`, `sftp` or `mosh` (with options) is an SSH remote,
# not a person (`ssh git@github.com`, `ssh -T git@gitlab.com`) -- like `git@host:org/x`. Anywhere else it is an address.
_SSH_REMOTE_BEFORE = re.compile(r"(?:^|[\s;&|(\"'`]|\\[nrt])(?:ssh|scp|sftp|mosh)(?:[ \t]+-\S+)*[ \t]+$")


def _email_is_private(m: re.Match) -> bool:
    if _EXAMPLE_DOMAIN.search(m.group("domain")):
        return False
    s = m.string
    if s.startswith(("git@", "hg@"), m.start()):
        line = s[max(s.rfind("\n", 0, m.start()), s.rfind("\r", 0, m.start())) + 1:m.start()]
        if _SSH_REMOTE_BEFORE.search(line):
            return False
    return True


_HOLD_KINDS: list[tuple[str, re.Pattern, object]] = (
    [(k, rx, pred) for k, rx, _grp, pred in _shapes.CREDENTIAL_SHAPES]
    + [
        ("EMAIL", _EMAIL, _email_is_private),
        ("WINPATH", _WINPATH, lambda m: not _user_is_placeholder(m.group("user"))),
        ("NIXPATH", _NIXPATH, lambda m: not _user_is_placeholder(m.group("user"))),
        ("UNCPATH", _UNCPATH, None),
        ("PRIVIP", _PRIVIP, _ip_context_ok),
        ("CGNAT", _CGNAT, _ip_context_ok),
        ("PRIVIP6", _PRIVIP6, None),
        ("INTERNALHOST", _INTERNAL_HOST, _host_is_private),
        ("HEXSECRET", _HEXSECRET, _shapes.hex_is_credential),
    ]
)


def _kind_present(rx: re.Pattern, pred, text: str) -> bool:
    if pred is None:
        return rx.search(text) is not None
    return next(_shapes.qualifying_matches(rx, pred, text), None) is not None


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


def _strings(value, out, depth=0, cred_key=None):
    """Every string inside a JSON-like value: str, list/tuple, dict (keys and values), scalars
    skipped. Fails closed on anything else, and on nesting deeper than 32.
    rc7 (review 6, B2): a dict entry is also read as a PAIR -- `{"password": "..."}` is an assignment, which
    the key and the value read apart never showed. A credential pair adds a `KEY="..."` line (egress_shapes.
    pair_text) that the KEYVALUE shape holds. Under a credential-named key whose value is an object (a JSON
    schema), its default / example / examples / const literals are read as values of that key."""
    if depth > 32:
        raise _Unreadable("nesting too deep")
    if isinstance(value, str):
        out.append(value)
        for view in _shapes.unescaped_views(value):   # rc11 (review 10, B2/B4): every escape, every level
            out.append(view[0])
        dec = _shapes.json_container(value)          # rc8 (review 7, B2): a JSON string's contents too
        if dec is not None:
            _strings(dec, out, depth + 1)
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                out.append(k)
                line = _shapes.pair_text(k, v)
                if line is None and cred_key is not None and k in _shapes.SCHEMA_LITERAL_KEYS:
                    for item in (v if isinstance(v, list) else [v]):
                        line = _shapes.pair_text(cred_key, item)
                        if line is not None:
                            out.append(line)
                    line = None
                if line is not None:
                    out.append(line)
            nk = k if (_shapes.credential_key(k) and isinstance(v, dict)) else None
            _strings(v, out, depth + 1, nk)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _strings(v, out, depth + 1)
    elif value is None or isinstance(value, (bool, int, float)):
        pass
    else:
        raise _Unreadable(type(value).__name__)


def _texts(messages) -> list[str]:
    """All text a cloud tier would receive from `messages`: every string anywhere in a message, the role
    included (rc7, review 6: the role is sent too). A message that is not a dict raises _Unreadable ->
    SCAN_ERROR hold."""
    out: list[str] = []
    if messages is None:
        return out
    if not isinstance(messages, (list, tuple)):
        raise _Unreadable("messages is %s" % type(messages).__name__)
    for m in messages:
        if not isinstance(m, dict):
            raise _Unreadable("message is %s" % type(m).__name__)
        for key, value in m.items():
            line = _shapes.pair_text(key, value)
            if line is not None:
                out.append(line)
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


def egress_header(headers) -> str | None:
    """EVERY X-Bifrost-Egress field of a request, joined with ", " (None if there is none). A header sent
    twice is two fields; reading only the first let `cloud` then `local` count as `cloud` (rc5, review 4,
    S2). `headers` is a Starlette Headers (getlist), any mapping with .get(), or None."""
    if headers is None:
        return None
    try:
        vals = headers.getlist("X-Bifrost-Egress")
    except AttributeError:
        v = headers.get("X-Bifrost-Egress")
        vals = [] if v is None else [v]
    vals = [v for v in vals if v is not None]
    return ", ".join(vals) if vals else None


def directive(egress_header: str | None) -> str | None:
    """The caller's X-Bifrost-Egress directive: None (no such header), "cloud", or "local". The value may
    list several (comma-separated, or several header fields joined by egress_header): it is "cloud" only if
    EVERY listed value is exactly `cloud` (case and surrounding space ignored); anything else -- `local`,
    `local, cloud`, `cloud, local`, a typo, an EMPTY value or an empty item (`cloud,`, `,`, a second field
    left empty) -- is "local". Fail closed (rc4, rc5; empty values rc6, review 5 S2)."""
    if egress_header is None:
        return None
    parts = [p.strip().lower() for p in egress_header.split(",")]
    return "cloud" if all(p == "cloud" for p in parts) else "local"


def leak_enforce_enabled() -> bool:
    """BIFROST_EGRESS_LEAK_ENFORCE: "1" (default since v1.1.0) refuses a cloud dispatch whose payload still
    carries a credential the router can see; "0" only logs it. Read per call."""
    return os.environ.get("BIFROST_EGRESS_LEAK_ENFORCE", "1").strip().lower() not in ("0", "off", "false", "no")


_LEAK_KINDS = frozenset(_shapes.CREDENTIAL_KINDS | {"HEXSECRET"})


def credential_kinds(messages, tools=None) -> list[str]:
    """The CREDENTIAL kinds (egress_shapes + bare long hex) present in `messages` / `tools`, regardless of
    exempt sources or the filter switch -- the leak check's question, not the hold's. SCAN_ERROR when the
    payload cannot be read."""
    try:
        texts = _texts(messages)
        if tools is not None:
            _strings(tools, texts)
        found = set()
        for text in texts:
            for kind, rx, pred in _HOLD_KINDS:
                if kind in _LEAK_KINDS and kind not in found and _kind_present(rx, pred, text):
                    found.add(kind)
        return sorted(found)
    except Exception:  # noqa: BLE001
        return ["SCAN_ERROR"]


def leak_refusal(messages, tools=None) -> list[str]:
    """rc10 (review 9, B4): the credential kinds a cloud send must be REFUSED for. SCAN_ERROR (a payload the
    router cannot read, e.g. nested past the walk limit) is refused ALWAYS -- with the leak check off, for an
    exempt source and with the filter off -- because an unread payload is not known to be clean. The other kinds
    are refused only while the leak check is on (BIFROST_EGRESS_LEAK_ENFORCE, the default)."""
    kinds = credential_kinds(messages, tools)
    if "SCAN_ERROR" in kinds:
        return ["SCAN_ERROR"]
    return kinds if leak_enforce_enabled() else []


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
    eg = None
    try:
        eg = egress_header(headers)
    except Exception:  # noqa: BLE001
        eg = None
    if eg is not None:
        # rc6: an empty or partly empty directive is forwarded as `local` -- what it means here -- so the
        # inner request cannot read it as "no directive".
        out["X-Bifrost-Egress"] = "local" if directive(eg) == "local" else eg
    try:
        v = headers.get("X-Bifrost-Source")
    except Exception:  # noqa: BLE001
        v = None
    if v:
        out["X-Bifrost-Source"] = v
    return out
