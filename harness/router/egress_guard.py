"""Cloud-egress circuit breaker + reversible sanitizer (CIRCUIT-BREAKER-SANITIZE-CASCADE).

PROTECTED: protected_files.json rule 1 by path, and c2 via main.py's module-level import
(corrected 2026-10-12, CEREMONY 114 -- this line used to say "Non-protected module", which
stopped being true when it was listed). main.py calls into it at the local->cloud cascade boundary -- the
"4th physical endpoint", the ARCHITECTED sanctioned escalation tier (3-* escalation_only
tiers, e.g. 3-claude). This is NOT the separate Drive/Gemini dev-tooling egress boundary.

Two INDEPENDENT behaviors at one hook point:

  (1) CloudBreaker -- a per-process circuit breaker over the sanctioned cloud tier.
      Sustained cloud failures TRIP it; while tripped the caller drops the escalation
      (cloud) tiers from the cascade -- the SAME effect as BIFROST_AIR_GAPPED / the v117
      `_non_esc` split -- instead of paying backends/_retry.py's 3x exponential backoff on
      every request while cloud is down. After a cooldown a single half-open probe is
      allowed. COMPLEMENTS backends/_retry.py: retry = transient per-call blips (429/503/
      504); breaker = sustained outage fail-fast. It does NOT reimplement retry.

  (2) sanitize_outbound / reconstitute_inbound -- DETERMINISTIC, REVERSIBLE substitution
      of sensitive tokens (API keys/secrets, bearer tokens, absolute user paths, private
      IPs, emails) with opaque placeholders BEFORE a task crosses to cloud, and exact
      restoration of the cloud's answer on return. A reversible substitution GUARANTEES
      fidelity (no LLM round-trip corruption) and a PROVABLE "no raw sensitive token
      crossed" invariant (see assert_no_leak). The per-request mapping stays in the Router
      and is never sent. An LLM-based task-abstraction layer (local gemma3:4b / 1a-hearth
      re-phrasing the whole task) is a SEPARATE, gated enhancement -- deliberately NOT here,
      because an LLM abstraction/reconstitution round-trip is lossy and cannot offer the
      reversible module's fidelity or leak guarantee.
"""
from __future__ import annotations

import json
import re
import time

import egress_shapes


# ---------------------------------------------------------------------------
# (1) CloudBreaker
# ---------------------------------------------------------------------------
class CloudBreaker:
    """Three-state breaker: closed -> open (after `fail_threshold` consecutive
    cloud failures) -> half_open (after `cooldown_s`) -> closed on a successful
    probe, or back to open on a failed probe. `now` is injectable for tests;
    at runtime it defaults to time.monotonic()."""

    def __init__(self, fail_threshold: int = 3, cooldown_s: float = 30.0):
        self.fail_threshold = fail_threshold
        self.cooldown_s = cooldown_s
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open = False

    def _now(self, now: float | None) -> float:
        return now if now is not None else time.monotonic()

    def allow_cloud(self, now: float | None = None) -> bool:
        """True if a cloud call should be attempted now. When open, returns False
        until the cooldown elapses, then permits exactly one half-open probe."""
        if self._opened_at is None:
            return True  # closed
        if self._now(now) - self._opened_at >= self.cooldown_s:
            self._half_open = True  # allow one probe
            return True
        return False  # open, cooling down

    def record_success(self, now: float | None = None) -> None:
        self._consecutive_failures = 0
        self._opened_at = None
        self._half_open = False

    def record_failure(self, now: float | None = None) -> None:
        self._consecutive_failures += 1
        if self._half_open:
            # a probe failed -> re-open and restart the cooldown
            self._opened_at = self._now(now)
            self._half_open = False
        elif self._consecutive_failures >= self.fail_threshold and self._opened_at is None:
            self._opened_at = self._now(now)

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return "closed"
        return "half_open" if self._half_open else "open"


# Module-level singleton breaker over the sanctioned cloud tier. main.py imports this.
CLOUD_BREAKER = CloudBreaker()


def is_cloud_tier_value(tier_value: str) -> bool:
    """A sanctioned cloud/escalation tier is a `3-*` Tier enum value (3-claude, 3-gemini,
    3-openrouter, ...). String-based so this module has no import cycle with config.py."""
    return isinstance(tier_value, str) and tier_value.startswith("3-")


# ---------------------------------------------------------------------------
# (2) Reversible sanitizer
# ---------------------------------------------------------------------------
# Order matters: most specific / highest-entropy first so a broad pattern cannot
# swallow a token a narrower one should own. Each entry: (KIND, compiled-regex).
_PATTERNS_REST: list[tuple[str, re.Pattern]] = [
    # v1.1-rc4 (review 3, B2): every credential shape -- provider keys (old and current formats), the
    # Authorization header, bare Bearer, private key blocks, passwords in connection URLs, JWTs and
    # credential-shaped assignments (DB_PASSWORD=..., OPENAI_API_KEY=...) -- comes from egress_shapes,
    # the SAME definitions the hold (privacy_filter) uses, so the mask can never be narrower than the
    # hold. They are prepended below (_PATTERNS = _CREDENTIAL + ...). Before rc4 this list held one
    # narrow SECRET pattern and a pasted .env crossed to cloud unmasked.
    ("EMAIL",  re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("WINPATH", re.compile(r"[A-Za-z]:\\Users\\[^\\/:*?\"<>|\r\n]+")),
    ("NIXPATH", re.compile(r"/(?:home|Users)/[^/\s\"':;,]+")),
    # C174: the carrier-grade NAT range (CGNAT, used by overlay VPNs) added.
    ("PRIVIP", re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}\b")),
    # JSON Web Token: from egress_shapes (rc4), with the other credential shapes.
    # Bare high-entropy hex. LAST because it is the LEAST specific -- the provider
    # formats above must claim their tokens first. 2026-10-06: ported verbatim from
    # bifrost_shell.py:311, which governs a DIFFERENT boundary (tool output to a LOCAL
    # model) and was never carried to this one, so a SHA-256-length key carrying no
    # sk-/xox/AKIA prefix and no key=value shape crossed to cloud unmasked.
    # Excluding EXACTLY 40 is load-bearing and is not an off-by-one: a 40-char git
    # SHA-1 is not a secret, and the earlier fix that spared commit hashes by raising
    # the floor to {65,} also stopped redacting every 40-64 char secret. Excluding 40
    # keeps hashes readable and redacts everything from 41 up.
]

# Entries are (KIND, pattern, group, predicate): the mask replaces `group` (None = the whole match) when
# `predicate(match)` is true (None = always). The credential shapes first, most specific first.
# rc6 (review 5, S1): HEXSECRET comes from egress_shapes with its predicate (a credential word before it),
# and stays LAST -- the least specific shape.
_PATTERNS: list[tuple[str, re.Pattern, str | None, object]] = (
    list(egress_shapes.CREDENTIAL_SHAPES) + [(k, rx, None, None) for k, rx in _PATTERNS_REST]
    + [("HEXSECRET", egress_shapes.HEXSECRET, None, egress_shapes.hex_is_credential)])

_PLACEHOLDER = re.compile(r"__BIFROST_[A-Z]+_\d+__")

# rc11 (review 10, B1-B4): the kinds whose value the mask carries to the end of its logical line when the value is
# quoted, escaped, prefixed or unterminated (see sanitize_outbound). KEYVALUE covers every assignment-shaped
# credential (KEYVALUE, CLIFLAG, PHP define, SQL, XML, ...).
_TO_EOL_KINDS = frozenset({"KEYVALUE"})
_QUOTED_START = re.compile(r"(?:[bBrRuUfF]{1,2}|@)?\\*[\"']")
_LINE_END = re.compile(r"\r|\n|\\+[rn]")


def _quoted_value(text: str, a: int, b: int) -> bool:
    """True when the value text[a:b] opens with a quote -- plain, escaped (`\\"`), or after a string prefix."""
    return _QUOTED_START.match(text, a, b) is not None


# rc12: the conservative mask. A KEYVALUE-family value is masked to its closing delimiter ONLY when it is cleanly
# quoted -- one quote character, no backslash and no other quote inside, closed on the same line -- and what follows
# the closing quote is plainly the end of the value (end of line, a separator, a closing bracket, a comment). Every
# other value -- unquoted, escaped, prefixed with an inner quote, unterminated -- is masked to the end of its logical
# line. Over-masking the rest of a line is acceptable; leaving part of a value behind is not.
_CLEAN_QUOTED = re.compile(r"(?:[bBrRuUfF]{1,2}|@)?([\"'])[^\"'\\\r\n]*\1")
_SAFE_AFTER = re.compile(r"[ \t]*(?:$|\r|\n|[,;)\]}]|#|//|\\+[nrt])")


def _value_end(text: str, a: int, b: int, claimed) -> int:
    if _CLEAN_QUOTED.fullmatch(text, a, b) and _SAFE_AFTER.match(text, b):
        return b
    return _line_end(text, b, claimed)


def _line_end(text: str, b: int, claimed) -> int:
    """The end of the logical line that position b is on: the next CR, LF or escaped `\\r` / `\\n` (at any escape
    depth). Stops short of a span another shape has already claimed."""
    m = _LINE_END.search(text, b)
    end = m.start() if m else len(text)
    for ca, _cb, _ph in claimed:
        if b <= ca < end:
            end = ca
    return end


# Leak-critical classes only. SECRET/BEARER/HEXSECRET are credentials that must NEVER
# egress; EMAIL/WINPATH/NIXPATH/PRIVIP are privacy/fidelity concerns whose masking would
# degrade the cloud's context without a leak-severity payoff -> excluded from the gate.
# HEXSECRET registered here 2026-10-06, and THIS LINE is what arms it: the outbound gate
# (sanitize_messages_secrets) filters on this set, so a pattern added to _PATTERNS alone
# is inert at the cloud boundary. Constructed is not registered.
# JWT registered 2026-10-12 (CEREMONY 114), for the same reason.
# rc4: every credential kind egress_shapes defines, plus HEXSECRET.
_SECRET_KINDS = frozenset(egress_shapes.CREDENTIAL_KINDS | {"HEXSECRET"})


def sanitize_outbound(text: str, kinds: frozenset[str] | None = None) -> tuple[str, dict[str, str]]:
    """Replace sensitive tokens with opaque, reversible placeholders. Returns
    (sanitized_text, mapping) where mapping is {placeholder: original}. Identical
    originals reuse ONE placeholder so the cloud can still reason about repeated
    entities. The mapping never leaves the Router. `kinds` (default = all _PATTERNS)
    restricts which classes are masked -- e.g. _SECRET_KINDS for the credential-only gate."""
    if not text:
        return text, {}
    mapping: dict[str, str] = {}
    orig_to_ph: dict[str, str] = {}
    counters: dict[str, int] = {}

    def _make_repl(kind: str):
        def _r(m: re.Match) -> str:
            orig = m.group(0)
            if orig in orig_to_ph:
                return orig_to_ph[orig]
            counters[kind] = counters.get(kind, 0) + 1
            ph = f"__BIFROST_{kind}_{counters[kind]}__"
            mapping[ph] = orig
            orig_to_ph[orig] = ph
            return ph
        return _r

    # rc7 (review 6, B3): every shape is decided against the ORIGINAL text -- spans first, then one
    # substitution. Masking kind by kind let an earlier placeholder change what a later predicate read: a
    # short `pass=zq` became a 22-character placeholder and pushed the credential word out of HEXSECRET's
    # context window, so the hex key was held but sent unmasked under an override. An earlier shape still
    # claims its text first; a later span that overlaps a claimed one is skipped.
    claimed: list[tuple[int, int, str]] = []
    # rc11 (review 10, B1-B4): FAIL CLOSED. A credential value that is quoted, escaped, prefixed, unterminated, or
    # found only through an unescaped view of the text (escaped or double-escaped JSON) is masked to the END OF ITS
    # LOGICAL LINE -- the next CR, LF, or escaped `\r` / `\n` -- not to the end of what the pattern read. Escapes and
    # truncation are where a pattern's idea of "the value" and the real value part company; past the value there is
    # nothing on that line the cloud needs more than the credential needs to stay home.
    for kind, pat, group, pred in _PATTERNS:
        if kinds is not None and kind not in kinds:
            continue
        repl = _make_repl(kind)
        for m in egress_shapes.qualifying_matches(pat, pred, text):
            a, b = (m.span(group) if group is not None else m.span())
            if a < 0 or b <= a or any(a < cb and ca < b for ca, cb, _ in claimed):
                continue
            if kind in _TO_EOL_KINDS:
                b = _value_end(text, a, b, claimed)
            claimed.append((a, b, repl(_Span(text[a:b]))))
    # rc9 (review 8, S1): the same shapes over an UNESCAPED VIEW of text that carries string escapes -- a JSONL log,
    # a prefixed log line. A view match is mapped back onto the original text, which is what gets masked.
    # rc11 (review 10, B2/B4): every escape (`\"`, `\\`, `\n`, ...) and every level up to egress_shapes.VIEW_DEPTH;
    # a view match that overlaps text already claimed is MERGED with it (the wider span wins) instead of skipped --
    # a PEM header claimed on the original text no longer leaves the key body the view found.
    for vtext, vstarts, vends in egress_shapes.canonical_views(text):   # rc12: one normalisation
        for kind, pat, group, pred in _PATTERNS:
            if kinds is not None and kind not in kinds:
                continue
            repl = _make_repl(kind)
            for m in egress_shapes.qualifying_matches(pat, pred, vtext):
                va, vb = (m.span(group) if group is not None else m.span())
                if va < 0 or vb <= va:
                    continue
                a, b = vstarts[va], vends[vb - 1]
                if kind in _TO_EOL_KINDS:
                    # rc12: a value the view found WITHOUT decoding an escape inside it (a view that only
                    # normalised line endings, or an escape elsewhere on the line) gets the same extent rule as
                    # the original text; a value hidden behind an escape is masked to the end of its line.
                    if "\\" not in text[a:b]:
                        b = max(b, _value_end(text, a, b, []))
                    else:
                        b = max(b, _line_end(text, b, []))
                over = [c for c in claimed if a < c[1] and c[0] < b]
                if over:
                    ua, ub = min([a] + [c[0] for c in over]), max([b] + [c[1] for c in over])
                    if all(c[0] <= a and b <= c[1] for c in over):
                        continue          # already inside one claimed span
                    claimed = [c for c in claimed if c not in over]
                    a, b = ua, ub
                claimed.append((a, b, repl(_Span(text[a:b]))))
    if not claimed:
        return text, mapping
    out, last = [], 0
    for a, b, ph in sorted(claimed):
        out.append(text[last:a])
        out.append(ph)
        last = b
    out.append(text[last:])
    return "".join(out), mapping


def _sub_kind(pat: re.Pattern, group, pred, repl, text: str) -> str:
    """Replace every qualifying match of `pat` (or only its `group`) with repl(match-or-group)."""
    if group is None and pred is None:
        return pat.sub(repl, text)
    parts, last = [], 0
    for m in pat.finditer(text):
        if pred is not None and not pred(m):
            continue
        a, b = (m.span(group) if group is not None else m.span())
        if a < 0 or a < last:
            continue
        parts.append(text[last:a])
        parts.append(repl(_Span(text[a:b])))
        last = b
    if not parts:
        return text
    parts.append(text[last:])
    return "".join(parts)


class _Span:
    """The slice of a match the mask replaces, shaped like a match for _make_repl's group(0)."""
    __slots__ = ("_s",)

    def __init__(self, s: str):
        self._s = s

    def group(self, i=0):
        return self._s


class EgressLeakRefused(RuntimeError):
    """A cloud dispatch refused because its payload still carries a credential after masking
    (BIFROST_EGRESS_LEAK_ENFORCE, on by default since v1.1.0). `kinds` names what was seen -- never a value."""

    def __init__(self, kinds):
        self.kinds = sorted(kinds) or ["UNKNOWN"]
        super().__init__("egress leak check: credential-shaped content would reach a cloud tier (%s)"
                         % ",".join(self.kinds))


# v1.1.0-rc6 (review 5, B1): the deepest nesting either walker below will read. A payload nested deeper
# is REFUSED (SCAN_ERROR) -- before rc6 both walkers returned the deep value untouched and unread, so a
# credential nested ~30 levels into tool arguments reached a cloud tier under every documented override.
# The refusal does not depend on BIFROST_EGRESS_LEAK_ENFORCE: a value that cannot be read cannot be masked.
MAX_WALK_DEPTH = 32


def _too_deep():
    return EgressLeakRefused(["SCAN_ERROR"])


def _mask_value(value, san, depth=0, pair=None, cred_key=None):
    """Return `value` with every string inside it masked by `san` (dict KEYS are left alone: a key that is
    itself a credential is caught by the leak check, which then refuses). Returns the SAME object when
    nothing changed, so callers can tell. Raises EgressLeakRefused(["SCAN_ERROR"]) past MAX_WALK_DEPTH.
    rc7 (review 6, B2): a dict entry whose key names a credential and whose value is a literal string is a
    PAIR (`{"password": "..."}`): `pair(value)` replaces the whole value, the key is kept. Under a
    credential-named key whose value is a JSON-schema object, its default / example / examples / const
    literals are masked the same way."""
    if depth > MAX_WALK_DEPTH:
        raise _too_deep()
    if isinstance(value, str):
        # rc8 (review 7, B2): a string holding a JSON object or array (a tool call's `arguments`) is masked
        # through its DECODED structure -- pairs and lines as written, not through escapes -- and re-encoded
        # when anything changed; the text mask then runs over the result (a no-op on placeholders).
        # rc11 (review 10, B4): JSON encoded twice (a JSON string literal holding JSON text) is decoded too, and
        # re-encoded the same number of times, so the cloud model receives the shape it was sent.
        dec, layers = egress_shapes.json_container_layers(value)
        if dec is not None:
            mdec = _mask_value(dec, san, depth + 1, pair)
            if mdec is not dec:
                value = json.dumps(mdec, ensure_ascii=False)
                for _ in range(layers):
                    value = json.dumps(value, ensure_ascii=False)
        return san(value)
    if isinstance(value, dict):
        out, changed = {}, False
        for k, v in value.items():
            if pair is not None and egress_shapes.pair_is_credential(k, v):
                nv = pair(v)
            elif (pair is not None and cred_key is not None and k in egress_shapes.SCHEMA_LITERAL_KEYS
                  and isinstance(v, (str, list))):
                items = v if isinstance(v, list) else [v]
                masked = [pair(i) if egress_shapes.pair_is_credential(cred_key, i)
                          else _mask_value(i, san, depth + 2, pair) for i in items]
                nv = masked if isinstance(v, list) else masked[0]
                if all(a is b for a, b in zip(masked, items)):
                    nv = v
            else:
                nk = k if (egress_shapes.credential_key(k) and isinstance(v, dict)) else None
                nv = _mask_value(v, san, depth + 1, pair, nk)
            changed = changed or (nv is not v)
            out[k] = nv
        return out if changed else value
    if isinstance(value, (list, tuple)):
        out = [_mask_value(v, san, depth + 1, pair) for v in value]
        if not any(a is not b for a, b in zip(out, value)):
            return value
        return tuple(out) if isinstance(value, tuple) else out
    return value


def _pair_masker(mapping: dict[str, str], count: list):
    """The `pair` callback for _mask_value: one placeholder per distinct original, recorded in `mapping`;
    count[0] counts every value masked."""
    seen: dict[str, str] = {}

    def _p(v) -> str:
        v = str(v)            # rc9 (review 8, S3): a numeric credential is masked as text
        count[0] += 1
        if v in seen:
            return seen[v]
        ph = "__BIFROST_KEYVALUE_%d__" % (900 + len(seen) + 1)
        seen[v] = ph
        mapping[ph] = v
        return ph
    return _p


def sanitize_messages_secrets(messages: list[dict]) -> tuple[list[dict], dict[str, str], int]:
    """Credential-only outbound gate for a chat-messages list. Masks ONLY the _SECRET_KINDS (every
    egress_shapes credential kind, plus bare long hex) in EVERY string a message carries except its role:
    `content` in any shape (string, content blocks, nested tool_result blocks), tool_calls arguments as a
    string OR an object, `name`, and any other field (v1.1-rc5, review 4, S1 -- the walk used to stop at
    `content`, block `text` and string arguments, so the mask was narrower than the hold, which reads every
    string). Returns (new_messages, merged_mapping, num_masked). Non-mutating: builds a fresh list and copies
    only what changed. No inbound reconstitution is paired -- the client never needs a masked credential
    echoed back, and the cloud model can transform a placeholder mid-stream, so masking is one-way."""
    if not messages:
        return messages, {}, 0
    mapping: dict[str, str] = {}
    n = 0

    def _san(s: str) -> str:
        nonlocal n
        # CEREMONY 114: NO placeholder skip -- a re-scan is idempotent by construction (no _SECRET_KINDS
        # pattern matches a placeholder).
        if not s:
            return s
        out, m = sanitize_outbound(s, kinds=_SECRET_KINDS)
        if m:
            mapping.update(m)
            n += len(m)
        return out

    pcount = [0]
    pair = _pair_masker(mapping, pcount)
    new_msgs: list[dict] = []
    for msg in messages:
        if isinstance(msg, dict):
            out, changed = {}, False
            for key, value in msg.items():
                if key == "role":
                    out[key] = value
                    continue
                if egress_shapes.pair_is_credential(key, value):
                    nv = pair(value)
                else:
                    nv = _mask_value(value, _san, 0, pair)
                changed = changed or (nv is not value)
                out[key] = nv
            msg = out if changed else msg
        new_msgs.append(msg)
    return new_msgs, mapping, n + pcount[0]


def sanitize_tools_secrets(tools):
    """The same credential mask over a request's tool DEFINITIONS (names, descriptions, schemas, enums):
    a cloud tier receives them too (rc5, review 4, S1). Returns (tools, mapping, num_masked)."""
    if not tools:
        return tools, {}, 0
    mapping: dict[str, str] = {}
    n = 0

    def _san(s: str) -> str:
        nonlocal n
        out, m = sanitize_outbound(s, kinds=_SECRET_KINDS) if s else (s, {})
        if m:
            mapping.update(m)
            n += len(m)
        return out

    pcount = [0]
    out = _mask_value(tools, _san, 0, _pair_masker(mapping, pcount))
    return out, mapping, n + pcount[0]


def reconstitute_inbound(text: str, mapping: dict[str, str]) -> str:
    """Restore original sensitive values in the cloud's response. Exact inverse of
    sanitize_outbound for placeholders the cloud echoed back verbatim."""
    if not text or not mapping:
        return text
    for ph, orig in mapping.items():
        text = text.replace(ph, orig)
    return text


def assert_no_leak(sanitized: str, mapping: dict[str, str]) -> list[str]:
    """Leak invariant: NO original sensitive value may survive in the outbound text.
    Returns the list of leaked originals (empty == clean). main.py calls it, through
    outbound_leak_report, at the dispatch_to_tier choke point (CEREMONY 114). Until
    2026-10-12 this docstring said main.py did so, and it had ZERO call sites."""
    if not sanitized or not mapping:
        return []
    return [orig for orig in mapping.values() if orig in sanitized]


_PH_KIND = re.compile(r"__BIFROST_([A-Z]+)_\d+__")


def outbound_leak_report(messages: list[dict], mapping: dict[str, str], tools=None) -> dict:
    """The leak invariant over the WHOLE outbound payload, as COUNTS ONLY -- it never returns a
    value, so the report itself can be logged. 2026-10-12, CEREMONY 114.

    The gate walks `content` and tool-call arguments; anything else in a message crosses
    unwalked. This serializes the entire list and answers two questions:
      leaked    how many originals the gate DID mask still appear elsewhere in the payload
                (assert_no_leak over the serialized list -- its first real caller);
      residual  per kind, how many distinct credential-shaped tokens remain anywhere,
                including ones the gate never saw because they sat only in an unwalked field.
    {"leaked": 0, "residual": {}} means clean."""
    if not messages and not tools:
        return {"leaked": 0, "residual": {}}
    # rc5: the report scans each STRING in the payload (messages and tool definitions), not the JSON
    # serialisation -- a scan over escaped JSON reads `\"` and `\n` as text and both invents and hides
    # matches. The leaked check still runs over the serialised whole.
    try:
        payload = json.dumps([messages, tools], ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 -- a report must never break a dispatch
        payload = str(messages) + str(tools)
    strings: list[str] = []
    _collect_strings(messages, strings)
    _collect_strings(tools, strings)
    leaked = len(assert_no_leak(payload, mapping))
    residual: dict[str, int] = {}
    seen: set[str] = set()
    for text in strings:
        # rc9 (review 8, B2/B3): credential text left GLUED to a placeholder (a key body after a PEM placeholder,
        # base64 after a BEARER one) is residue -- the leak check refuses it instead of reading it as clean.
        for rm in egress_shapes.MASK_REMNANT.finditer(text):
            # rc10 (review 9, B2): KEYVALUE and DBURL remnants too; the kind is the placeholder's own.
            kind = egress_shapes.REMNANT_KIND.match(rm.group(0)).group(1)
            if rm.group(0) not in seen:
                seen.add(rm.group(0))
                residual[kind] = residual.get(kind, 0) + 1
        _, rmap = sanitize_outbound(text, kinds=_SECRET_KINDS)
        for ph, orig in rmap.items():
            if orig in seen:
                continue
            seen.add(orig)
            m = _PH_KIND.fullmatch(ph)
            kind = m.group(1) if m else "UNKNOWN"
            residual[kind] = residual.get(kind, 0) + 1
    return {"leaked": leaked, "residual": residual}


def _collect_strings(value, out: list[str], depth: int = 0, cred_key=None) -> None:
    """Every string in a JSON-like value, dict keys included (the leak check reads what the mask skips).
    Raises EgressLeakRefused(["SCAN_ERROR"]) past MAX_WALK_DEPTH (rc6, review 5, B1) -- never skips."""
    if depth > MAX_WALK_DEPTH:
        raise _too_deep()
    if value is None:
        return
    if isinstance(value, str):
        out.append(value)
        dec = egress_shapes.json_container(value)     # rc8 (review 7, B2): read a JSON string's contents too
        if dec is not None:
            _collect_strings(dec, out, depth + 1)
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                out.append(k)
                line = egress_shapes.pair_text(k, v)      # rc7 (review 6, B2): read the entry as a pair
                if line is None and cred_key is not None and k in egress_shapes.SCHEMA_LITERAL_KEYS:
                    for item in (v if isinstance(v, list) else [v]):
                        li = egress_shapes.pair_text(cred_key, item)
                        if li is not None:
                            out.append(li)
                if line is not None:
                    out.append(line)
            nk = k if (egress_shapes.credential_key(k) and isinstance(v, dict)) else None
            _collect_strings(v, out, depth + 1, nk)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _collect_strings(v, out, depth + 1)


def leak_enforce_enabled() -> bool:
    """BIFROST_EGRESS_LEAK_ENFORCE -- default "1" since v1.1.0 (refuse); "0" logs only. Read per call."""
    import os
    return os.environ.get("BIFROST_EGRESS_LEAK_ENFORCE", "1").strip().lower() not in ("0", "off", "false", "no")


def gate_cloud_payload(messages, tools=None, where: str = "dispatch"):
    """THE outbound gate for any cloud-bound payload: mask credentials in messages AND tool definitions,
    then run the leak report over both; with enforcement on (the default) raise EgressLeakRefused when
    anything credential-shaped is still there. Returns (messages, tools, num_masked, report)."""
    messages, mmap, n1 = sanitize_messages_secrets(messages)
    tools, tmap, n2 = sanitize_tools_secrets(tools)
    report = outbound_leak_report(messages, {**mmap, **tmap}, tools=tools)
    if (report["leaked"] or report["residual"]) and leak_enforce_enabled():
        raise EgressLeakRefused(list(report["residual"]) or ["LEAKED"])
    return messages, tools, n1 + n2, report
