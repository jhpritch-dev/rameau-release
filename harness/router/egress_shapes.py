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
    r"|sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{20,}"   # OpenAI project / service-account / admin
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
# The KEY ends in a credential word, with any prefix of identifier parts joined by _ . or -:
#   password, DB_PASSWORD, POSTGRES_PASSWORD, client_secret, passphrase, GITHUB_TOKEN, OPENAI_API_KEY,
#   AWS_SECRET_ACCESS_KEY, stripe.secret_key, "api-key".
# It must END in the word -- password_policy, max_tokens, token_type, secret_name are not credentials.
_KEY_WORD = (r"(?:password|passwd|passphrase|pwd|secret|token|credentials?|api[_\-]?key|apikey"
             r"|(?:access|secret|private|signing|encryption|master|client|account|service)[_\-]?key"
             r"|auth[_\-]?token)")
KEYVALUE = re.compile(
    r"(?i)(?<![A-Za-z0-9_.\-])(?P<key>(?:[A-Za-z0-9]+[_.\-])*" + _KEY_WORD + r")"
    r"[\"']?\s*[:=]\s*"
    r"(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'|\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}|\{[^{}\s]*\}|[^\s\"',;)\]}]+)")

# A value that is a TEMPLATE or a REFERENCE, not a literal: ${X}, {{x}}, {x}, <your-token>, %X%,
# $X / $env:X (an environment variable -- upper-case by convention, so $ecretPass still counts).
_KV_TEMPLATE = re.compile(r"^(?:\$\{[^}\s]*\}|\{\{[^}]*\}\}|\{[A-Za-z_][\w.\-]*\}|<[^<>\s][^<>]*>"
                          r"|%[A-Za-z_]\w*%|\$(?:env:)?[A-Z_][A-Z0-9_]*|\$env:[A-Za-z_]\w*)$")
# A value that is MASKED or a stand-in: ********, xxxxxx, <redacted>, changeme, and the words people
# type as a placeholder (password=password, token=example).
_KV_MASKED = re.compile(r"(?i)^(?:[*x\u2022.\-_#]+|\[?redacted\]?|<redacted>|changeme|change-me|placeholder"
                        r"|none|null|nil|true|false|undefined|password|passwd|secret|token|example|dummy"
                        r"|sample|notasecret|not-a-secret)$")
# Code: a call, a subscript, or an attribute of a well-known configuration namespace.
_KV_CALL = re.compile(r"^[A-Za-z_][\w.]*\s*[(\[]")
_KV_NAMESPACE = re.compile(r"(?i)^(?:self|this|cls|os|env|environ|process|config|cfg|conf|settings|secrets"
                           r"|ctx|context|args|opts|options|params|request|req|vault|app|creds|credentials"
                           r"|st|props|state|data)\.[A-Za-z_]")
# A bare identifier with an underscore (access_token, API_KEY) is a variable or constant reference.
# Known miss, documented: an UNQUOTED literal password that is shaped like one (my_pass_1) passes.
_KV_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*$")


def keyvalue_is_credential(m: re.Match) -> bool:
    """True if a KEYVALUE match carries a credential-like LITERAL. Literal values count; masked values,
    placeholders, templates, references and code do not. A numeric literal counts (a PIN, a one-time code)."""
    key = m.group("key").lower()
    raw = m.group("val")
    quoted = raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2
    val = (raw[1:-1] if quoted else raw).strip()
    if len(val) < 6 or val.startswith("__BIFROST_"):
        return False
    if _KV_TEMPLATE.match(val) or _KV_MASKED.match(val):
        return False
    if key.endswith("pwd") and re.match(r"^(?:[/~]|[A-Za-z]:[\\/])", val):
        return False          # `pwd: /var/www` -- a shell's working directory, not a password
    if not quoted:
        if _KV_CALL.match(val) or _KV_NAMESPACE.match(val) or _KV_IDENTIFIER.match(val):
            return False      # code: useToken(), os.environ["PW"], cfg.secret, access_token, API_KEY
    return True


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
    ("KEYVALUE", KEYVALUE, "val", keyvalue_is_credential),
]

CREDENTIAL_KINDS = frozenset(k for k, _, _, _ in CREDENTIAL_SHAPES)
