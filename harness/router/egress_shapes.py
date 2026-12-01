# SPDX-License-Identifier: Apache-2.0
"""Credential shapes shared by the egress HOLD (privacy_filter.py) and the outbound MASK
(egress_guard.py, published source only).

v1.1-rc4 (review 3, B2). Before this module the two lists were separate copies of one narrow
pattern, and both missed the most common pastes: a key NAMED with an underscore (OPENAI_API_KEY=,
DB_PASSWORD=, AWS_SECRET_ACCESS_KEY=) because the key pattern began with a word boundary, and the
current provider key formats (sk-proj-, github_pat_, AIza..., hf_..., sk_live_...). A pasted .env
therefore reached a cloud tier neither held nor masked. One definition now serves both, so the
mask can never be narrower than the hold.

This file is byte-identical in harness/router and services/router (a test checks it), and is
deliberately NOT named *credential* -- the router image's .dockerignore excludes that pattern.

Each entry of CREDENTIAL_SHAPES is (KIND, pattern, group, predicate):
  group      the named group the MASK replaces (None = the whole match). The hold only asks
             whether a qualifying match exists.
  predicate  match -> True if the match IS a credential (None = every match is).
"""
import re

# ---- provider key formats --------------------------------------------------------------------------
# A token is bounded by characters that cannot be part of it, not by \b: a key can start right after
# `=`, `:`, a quote or an underscore-free space, and several formats contain `-` or `_`.
_TOKEN_START = r"(?<![A-Za-z0-9])"
_TOKEN_END = r"(?![A-Za-z0-9_\-])"
SECRET = re.compile(
    _TOKEN_START + r"(?:"
    r"sk-ant-[A-Za-z0-9_\-]{20,}"                       # Anthropic
    r"|sk-(?:proj|svcacct|admin|None)-[A-Za-z0-9_\-]{20,}"  # OpenAI project / service-account / admin / no-project
    r"|sk-[A-Za-z0-9]{16,}"                              # OpenAI legacy
    r"|github_pat_[A-Za-z0-9_]{22,}"                     # GitHub fine-grained PAT
    r"|gh[pousr]_[A-Za-z0-9]{20,}"                       # GitHub classic tokens
    r"|glpat-[A-Za-z0-9_\-]{20,}"                        # GitLab PAT
    r"|AIza[0-9A-Za-z_\-]{35}"                           # Google API key
    r"|hf_[A-Za-z0-9]{30,}"                              # Hugging Face
    r"|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"         # Stripe secret / restricted
    r"|xox[abprs]-[A-Za-z0-9\-]{10,}"                    # Slack
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"                        # AWS access key id
    r")" + _TOKEN_END)

# `Authorization: Basic|Bearer|Token <credential>` -- a pasted request header.
AUTHHEADER = re.compile(r"(?i)\bauthorization\s*[:=]\s*[\"']?(?:basic|bearer|token)\s+"
                        r"(?P<cred>(?!__BIFROST_)[A-Za-z0-9._~+/=\-]{8,})")
# A bare `Bearer <token>` (no header name), as the router has always masked it.
BEARER = re.compile(r"(?i)\bbearer\s+(?!__BIFROST_)[A-Za-z0-9._\-]{16,}")
# A private key block -- PEM (RSA, EC, OPENSSH, PKCS#8, ENCRYPTED) or PGP. The mask takes the whole
# block, to its END line when it has one.
PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
                 r"(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----)?")
# A connection URL whose user-info carries a password (postgres, mysql, redis, ...).
DBURL = re.compile(r"(?i)\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@\"'<>]*:(?P<pw>[^\s@/\"'<>]+)@[^\s/\"'<>]+")
# JSON Web Token by shape: three base64url segments, the first opening "eyJ".
JWT = re.compile(r"(?<![A-Za-z0-9_.-])eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
                 r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])")

# ---- credential-shaped assignments -----------------------------------------------------------------
# The KEY ends in a credential word (rc5, review 4, B1). Decided by _key_is_credential, not by the regex,
# because the rule needs case: a camelCase key ends in a word that starts with a capital.
#   separated   password, DB_PASSWORD, POSTGRES_PASSWORD, client_secret, GITHUB_TOKEN, OPENAI_API_KEY,
#               AWS_SECRET_ACCESS_KEY, stripe.secret_key, "api-key", DB_PASS, MYSQL_PWD
#   camelCase   clientSecret, accessToken, dbPassword, apiToken, openaiApiKey, HTTPToken
#   glued       PGPASSWORD, pgpassword (only the long words: password / passwd / passphrase), apikey,
#               accesstoken, authtoken, clientsecret
# It must END in the word -- password_policy, max_tokens, token_type, secret_name, bypass are not
# credentials -- and a counter (max_token, token_limit) is never one.
# Separators: `=`, `:`, and `=>` (PHP / Ruby hashes: 'password' => '...').
KEYVALUE = re.compile(
    r"(?<![A-Za-z0-9_.\-])(?P<key>[A-Za-z0-9][A-Za-z0-9_.\-]*)"
    r"[\"']?\s*(?P<sep>=>|[:=])\s*"
    r"(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'|\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}|\{[^{}\s]*\}|[^\s\"',;)\]}]+)")
# A command-line flag: `mysql --password X`, `--token=X`, `--api-key "X"`. Never a short flag (-p is too
# ambiguous to read as a credential).
CLIFLAG = re.compile(
    r"(?i)(?<![\w\-])--(?!no-)(?P<key>(?:[a-z0-9]+-)*(?:password|passwd|passphrase|pass|token|secret"
    r"|api-?key|access-key|secret-key|auth-token))(?:=|[ \t]+)"
    r"(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s\"']+)")

_KEY_WORDS = frozenset({"password", "passwd", "passphrase", "pwd", "pass", "secret", "token", "credential",
                        "credentials", "apikey"})
_KEY_QUALIFIERS = frozenset({"api", "access", "secret", "private", "signing", "encryption", "master",
                             "client", "account", "service", "auth"})
_KEY_GLUED = frozenset({"apikey", "apitoken", "accesstoken", "authtoken", "secretkey", "accesskey",
                        "privatekey", "clientsecret", "refreshtoken", "idtoken", "bearertoken"})
_KEY_COUNTERS = frozenset({"max", "min", "num", "count", "limit", "limits", "budget", "len", "length",
                           "size", "per", "total"})
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")


def _key_words(key: str) -> list[str]:
    """`openaiApiKey` -> [openai, api, key]; `DB_PASSWORD` -> [db, password]; `PGPASSWORD` -> [pgpassword]."""
    parts = [p for p in re.split(r"[_.\-]+", key) if p]
    if not parts:
        return []
    return [w.lower() for w in parts[:-1]] + [w.lower() for w in _CAMEL.findall(parts[-1])]


def _key_is_credential(key: str) -> bool:
    words = _key_words(key)
    if not words or _KEY_COUNTERS.intersection(words):
        return False
    last, prev = words[-1], (words[-2] if len(words) > 1 else "")
    if last in _KEY_WORDS:
        return True
    if last == "key" and prev in _KEY_QUALIFIERS:
        return True
    if last in _KEY_GLUED:
        return True
    return last.endswith(("password", "passwd", "passphrase"))


# A value that is a TEMPLATE or a REFERENCE, not a literal: ${X}, {{x}}, {x}, <your-token>, %X%,
# $X / $env:X (an environment variable -- upper-case by convention, so $ecretPass still counts).
_KV_TEMPLATE = re.compile(r"^(?:\$\{[^}\s]*\}|\{\{[^}]*\}\}|\{[A-Za-z_][\w.\-]*\}|<[^<>\s][^<>]*>"
                          r"|%[A-Za-z_]\w*%|\$(?:env:)?[A-Z_][A-Z0-9_]*|\$env:[A-Za-z_]\w*)$")
# A value that is MASKED or a stand-in: ********, xxxxxx, <redacted>, changeme, the words people type as a
# placeholder (password=password, token=example), and the schema words of a form or a config reference
# (Password: required, secrets: inherit).
_KV_MASKED = re.compile(r"(?i)^(?:[*x•….\-_#]+|\[?redacted\]?|<redacted>|changeme|change-me|placeholder"
                        r"|none|null|nil|true|false|undefined|password|passwd|secret|token|example|dummy"
                        r"|sample|notasecret|not-a-secret|required|optional|string|str|text|hidden|yes|no|ok"
                        r"|n/a|na|tbd|todo|inherit|empty|blank|unset|auto|default|any|bool|boolean|int|integer"
                        r"|number|object"
                        r"|(?:your|my)[-_]?(?:own[-_]?)?(?:password|passwd|pass|secret|token|api[-_]?key|key"
                        r"|pw|pwd)(?:[-_]?here)?|your[-_ ].+)$")
# Code: a call, a subscript, or an attribute of a well-known configuration namespace.
_KV_CALL = re.compile(r"^[A-Za-z_][\w.]*\s*[(\[]")
_KV_NAMESPACE = re.compile(r"(?i)^(?:self|this|cls|os|env|environ|process|config|cfg|conf|settings|secrets"
                           r"|ctx|context|args|opts|options|params|request|req|vault|app|creds|credentials"
                           r"|st|props|state|data)\.[A-Za-z_]")
# A bare identifier with an underscore (access_token, API_KEY) is a variable or constant reference.
# Known miss, documented: an UNQUOTED literal password that is shaped like one (my_pass_1) passes.
_KV_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*$")
# After a `key: value` with an unquoted value, what may follow on the same line for the value to be the
# WHOLE value (YAML, a header, a JSON-ish object) rather than the first word of prose ("password: my dog").
_KV_LINE_END = re.compile(r"^[ \t]*(?:$|[,;}\])]|#|//)")


def _literal_is_credential(key: str, val: str, quoted: bool) -> bool:
    if len(val) < 2 or val.startswith(("__BIFROST_", "=")):
        return False
    if _KV_TEMPLATE.match(val) or _KV_MASKED.match(val):
        return False
    words = _key_words(key)
    if words and words[-1] == "pwd" and re.match(r"^(?:[/~]|[A-Za-z]:[\\/])", val):
        return False          # `pwd: /var/www` -- a shell's working directory, not a password
    if val.isdigit() and len(val) < 6 and not (words and words[-1] in (
            "password", "passwd", "passphrase", "pwd", "pass") or (words and words[-1].endswith("password"))):
        return False          # token=42 is a count; password=1234 is a PIN
    if not quoted:
        if _KV_CALL.match(val) or _KV_NAMESPACE.match(val) or _KV_IDENTIFIER.match(val):
            return False      # code: useToken(), os.environ["PW"], cfg.secret, access_token, API_KEY
        if val.startswith("{") and ('"' in val or ":" in val):
            return False      # an object literal, not a value
    return True


def keyvalue_is_credential(m: re.Match) -> bool:
    """True if a KEYVALUE match is a credential: the key ends in a credential word and the value is a
    LITERAL (two characters or more). Masked values, placeholders, templates, references and code do not
    count. With `key: value` and no quotes, the value must be the whole rest of the line -- `password: my
    dog` is a sentence, `password: hunter2` is a credential."""
    key = m.group("key")
    if not _key_is_credential(key):
        return False
    raw = m.group("val")
    quoted = raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2
    val = (raw[1:-1] if quoted else raw).strip()
    if not quoted and m.group("sep") == ":":
        rest = m.string[m.end():].split("\n", 1)[0]
        if not _KV_LINE_END.match(rest):
            return False
    return _literal_is_credential(key, val, quoted)


def cliflag_is_credential(m: re.Match) -> bool:
    raw = m.group("val")
    quoted = raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2
    val = (raw[1:-1] if quoted else raw).strip()
    if val.startswith("-"):
        return False          # the next flag, not a value
    return _literal_is_credential(m.group("key"), val, quoted)


# A passphrase is several words by design ("correct horse battery staple"), so for a key ending in
# `passphrase` the value is the whole rest of the line -- the mask takes all of it.
PASSPHRASE = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?P<key>[A-Za-z0-9_.\-]*?passphrase)"
                        r"[\"']?\s*(?:=>|[:=])\s*(?P<val>[^\r\n]*[^\s\r\n])")


def passphrase_is_credential(m: re.Match) -> bool:
    raw = m.group("val").strip().rstrip(",;")
    quoted = raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2
    val = (raw[1:-1] if quoted else raw).strip()
    return _literal_is_credential(m.group("key"), val, True)


def _dburl_is_credential(m: re.Match) -> bool:
    pw = m.group("pw")
    return not (pw.startswith("__BIFROST_") or _KV_TEMPLATE.match(pw) or _KV_MASKED.match(pw))


# Order matters for the MASK: the most specific shapes claim their text first, so a KEYVALUE whose value
# is already a placeholder is left alone.
CREDENTIAL_SHAPES: list[tuple[str, re.Pattern, str | None, object]] = [
    ("PEM", PEM, None, None),
    ("SECRET", SECRET, None, None),
    ("AUTHHEADER", AUTHHEADER, "cred", None),
    ("BEARER", BEARER, None, None),
    ("DBURL", DBURL, "pw", _dburl_is_credential),
    ("JWT", JWT, None, None),
    ("KEYVALUE", PASSPHRASE, "val", passphrase_is_credential),
    ("KEYVALUE", KEYVALUE, "val", keyvalue_is_credential),
    ("KEYVALUE", CLIFLAG, "val", cliflag_is_credential),
]

CREDENTIAL_KINDS = frozenset(k for k, _, _, _ in CREDENTIAL_SHAPES)
