# SPDX-License-Identifier: Apache-2.0
"""Credential shapes shared by the egress HOLD (privacy_filter.py) and the outbound MASK
(egress_guard.py, published source only).

v1.1-rc4 (review 3, B2). Before this module the two lists were separate copies of one narrow
pattern, and both missed the most common pastes: a key NAMED with an underscore (OPENAI_API_KEY=,
DB_PASSWORD=, AWS_SECRET_ACCESS_KEY=) because the key pattern began with a word boundary, and the
current provider key formats (sk-proj-, github_pat_, AIza..., hf_..., sk_live_...). A pasted .env
therefore reached a cloud tier neither held nor masked. One definition now serves both, so the
mask reads the same shapes as the hold.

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
# rc8 (review 7, B2): text pasted INSIDE another string -- an OpenAI tool call's `arguments`, a JSON value, a
# log line -- carries its line breaks as the two characters `\n` (and `\t`, `\r`). A key right after one
# (`...\nSECRET_KEY = '...'`) used to be read as `nSECRET_KEY`, which is not a credential word. These two
# fragments make a literal escape a boundary: a key may start right after `\n` / `\t` / `\r`, an unquoted
# value stops at one, and a line-anchored shape (Dockerfile ENV) may start after one. The walkers also
# JSON-decode a string that holds a JSON object or array (privacy_filter._strings, egress_guard).
_ESC_BEFORE = r"(?<=\\[nrt])"
_ESC_AHEAD = r"\\[nrt]"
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
    r"|sk-or-v1-[A-Fa-f0-9]{32,}"                        # OpenRouter (rc6)
    r"|npm_[A-Za-z0-9]{30,}"                             # npm access token (rc6)
    r"|ya29\.[A-Za-z0-9_\-]{20,}"                        # Google OAuth access token (rc6)
    r"|SG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43,}"      # SendGrid (rc9, review 8, S4)
    r"|SK[0-9a-f]{32}"                                   # Twilio API key SID (rc10, review 9)
    r")" + _TOKEN_END)

# rc11 (review 10, B3): a provider token CUT OFF by a truncation -- the text ends inside it, or the next line is a
# `[... truncated ...]` marker. The full-length formats above cannot match a cut token, and what is left of it is
# still most of a live credential. Only at a cut, and only with a body that reads as key material (a digit, or
# both cases; AWS ids are upper-case), so `npm_install` at the end of a message is not one.
_CUT = r"(?=[ \t]*(?:\Z|(?:\r?\n|\\r?\\n)[ \t]*\[\.\.\.[ \t]*truncated))"
CUTSECRET = re.compile(
    _TOKEN_START + r"(?:(?:sk-(?:ant-(?:api\d+-)?|proj-|svcacct-|admin-|None-|or-v1-)?|github_pat_|gh[pousr]_"
    r"|glpat-|AIza|hf_|(?:sk|rk)_(?:live|test)_|xox[abprs]-|npm_|ya29\.|SG\.)(?P<body>[A-Za-z0-9_\-.]{6,})"
    r"|(?:AKIA|ASIA)(?P<aws>[0-9A-Z]{6,15})|SK(?P<twilio>[0-9a-f]{12,31}))" + _CUT)


def cutsecret_is_credential(m: re.Match) -> bool:
    if m.group("aws") or m.group("twilio"):
        return True
    body = m.group("body")
    return bool(re.search(r"\d", body) or (re.search(r"[a-z]", body) and re.search(r"[A-Z]", body)))


# `Authorization: Basic|Bearer|Token <credential>` -- a pasted request header.
# rc8 (review 7, B3): also the header written as CODE or JSON -- the key in quotes, a subscript, a call:
#   {"Authorization": "Basic ..."}  {'Authorization': 'Token ...'}  headers["Authorization"] = "Token ..."
#   req.Header.Set("Authorization", "Basic ...")  { 'Authorization': 'Basic ...' }  (and Proxy-Authorization)
AUTHHEADER = re.compile(r"(?i)(?:" + _ESC_BEFORE + r"|(?<![A-Za-z0-9_]))(?:proxy-)?authorization"
                        r"\\?[\"']?\]?[ \t]*(?:=>|[:=,])[ \t]*\\?[\"']?(?:basic|bearer|token)[ \t]+"
                        r"(?P<cred>(?!__BIFROST_)(?:[A-Za-z0-9._~+/=\-]|\\/|%[0-9A-Fa-f]{2}"
                        r"|:(?=[A-Za-z0-9])){8,})")
_AUTH_VALUE = re.compile(r"(?i)^(?:basic|bearer|token)[ \t]+(?P<cred>[A-Za-z0-9._~+/=\-]{8,})$")
# A bare `Bearer <token>` (no header name), as the router has always masked it.
# rc9 (review 8, B3): the token charset is base64's too -- `+`, `/`, `=` -- and a JSON-escaped `\/`. Before rc9
# it stopped at the first `/` or `+`, so `Bearer AbCd.../QrSt...+45==` was masked up to the `/` and the rest
# went out in clear. The AUTHHEADER credential above takes `\/` for the same reason.
# rc10 (review 9): a percent-encoded byte (`%2F`) and an inner `:` are part of the token too -- the mask used to
# stop at either and send the rest in clear.
BEARER = re.compile(r"(?i)\bbearer\s+(?!__BIFROST_)(?:[A-Za-z0-9._~+/=\-]|\\/|%[0-9A-Fa-f]{2}"
                    r"|:(?=[A-Za-z0-9])){16,}")


def bearer_is_credential(m: re.Match) -> bool:
    """rc9: `Bearer token/credential` is prose (lower-case words joined by `/`), not a token."""
    tok = re.sub(r"(?i)^bearer\s+", "", m.group(0))
    if "\n" in m.group(0) and ("=" in tok or "__BIFROST_" in tok):
        return False      # `TOKEN_TYPE=bearer` then the NEXT line `KEY=...`: an assignment, not a token
    return not re.fullmatch(r"[a-z]+(?:(?:\\?/|[+.\-])[a-z]+)+", tok)


# A private key block -- PEM (RSA, EC, OPENSSH, PKCS#8, ENCRYPTED) or PGP. The mask takes the whole
# block, to its END line when it has one.
# rc9 (review 8, B2): with NO END line (a truncated file read, `head id_rsa`) the mask used to take only the
# BEGIN line and the key body went out. Now it takes the BEGIN line and every line after it that is part of
# a key body: base64 (`[A-Za-z0-9+/=]`), a PEM header (`Proc-Type: ...`, `DEK-Info: ...`) or blank, joined by a
# real line break or an escaped one (`\n`, `\r\n`, inside JSON). It stops at the first other line.
_PEM_NL = r"(?:\r?\n|\\r\\n|\\n)"
PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
                 r"(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
                 r"|(?:[ \t]*" + _PEM_NL + r"[ \t]*(?:[A-Z][A-Za-z\-]*:[^\r\n\\]*|[A-Za-z0-9+/=]+)?)*)")
# rc13 (review A, detection B3): a body line may carry trailing blanks before its line break (above), and the
# residue rule below allows blanks between a PEM placeholder and the line break.
# rc9 (review 8, B2/B3): what a mask left GLUED to its placeholder is still a credential -- a key body after a
# PEM placeholder, or base64 after a BEARER / AUTHHEADER placeholder. The leak check reads these as residue
# (egress_guard.outbound_leak_report), so a narrower mask is refused rather than sent.
# rc10 (review 9, B2): the same for a KEYVALUE placeholder followed, with no space, by punctuation and a further run
# of value characters that is not itself a key (`__BIFROST_KEYVALUE_1__;Qz9vN2pLk9Rt4WmB`), and for a DBURL placeholder
# followed by `@` and a second `...@` in the same authority (`:__BIFROST_DBURL_1__@Zq7v...@db.acme.io`).
MASK_REMNANT = re.compile(r"__BIFROST_(?:BEARER|AUTHHEADER)_\d+__(?:\\?/|[+=:%])"
                          r"|__BIFROST_PEM_\d+__[ \t]*" + _PEM_NL + r"[ \t]*[A-Za-z0-9+/]{16,}"
                          r"|__BIFROST_KEYVALUE_\d+__[,;)\]}'\"`][A-Za-z0-9+/!#$%^&*_.~\-]{8,}"
                          r"(?![=:(A-Za-z0-9+/!#$%^&*_.~\-])"
                          r"|__BIFROST_DBURL_\d+__@[^\s/\"'<>@]+@"
                          # rc11 (review 10, B1): FAIL CLOSED on any remnant -- a run of 8+ value characters glued to
                          # ANY credential placeholder, directly or after one quote (escaped or not). A placeholder is
                          # never followed by more value with no separator; when it is, the mask stopped inside a value.
                          r"|__BIFROST_[A-Z]+_\d+__(?:\\*[\"'])?(?!_*__BIFROST_)[A-Za-z0-9+/=_\-]{8,}")
REMNANT_KIND = re.compile(r"__BIFROST_([A-Z]+)_\d+__")
# rc8 (review 7, S4): a Slack incoming-webhook URL -- the path IS the credential.
SLACKHOOK = re.compile(r"https?://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9_/\-]{20,}")
# rc8 (review 7, S4): a base64-encoded PEM private key (kubeconfig client-key-data, a k8s Secret's tls.key,
# an env var holding a key). "-----BEGIN" in base64 starts LS0tLS1CRUdJTi; the predicate decodes the head
# and accepts only a PRIVATE KEY (a certificate is public).
B64PEM = re.compile(r"(?<![A-Za-z0-9+/=])LS0tLS1CRUdJTi[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")


def b64pem_is_credential(m: re.Match) -> bool:
    import base64
    head = m.group(0)[:200]
    head = head[: len(head) - len(head) % 4]
    try:
        dec = base64.b64decode(head, validate=False)
    except Exception:  # noqa: BLE001
        return False
    return b"PRIVATE KEY" in dec


# A connection URL whose user-info carries a password (postgres, mysql, redis, ...).
# rc10 (review 9, B2): a password may itself contain `@`. The password runs to the LAST `@` of the authority;
# before rc10 it stopped at the first, and the part after it went out in clear with the host.
DBURL = re.compile(r"(?i)\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@\"'<>]*:"
                   r"(?P<pw>(?:[^\s@/\"'<>]|@(?=[^\s/\"'<>]*@))+)@[^\s/\"'<>@]+")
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
# rc7 (review 6): the separator's whitespace never crosses a line (B1 -- `environment:\n  POSTGRES_PASSWORD: x`
# used to read `environment` as the key and swallow the real pair); `:=` (Go) is a separator; a key may begin
# with underscores (`_authToken`, .npmrc); a `scheme://` is never a separator (a URL is not a key: value);
# a string literal may carry a prefix (b'', r"", f"", u"", @"").
KEYVALUE = re.compile(
    r"(?:" + _ESC_BEFORE + r"|(?<![A-Za-z0-9_.\-\\]))(?<!\$\{)(?P<key>_*[A-Za-z0-9][A-Za-z0-9_.\-]*)"
    r"\\?[\"']?[ \t]*(?P<sep>=>|:=|[:=])(?!//)[ \t]*"
    # rc11 (review 10, B1): a quoted value honours backslash escapes -- `"Zq\"Lk8..."` is ONE value. Before rc11 it
    # stopped at the escaped quote and the rest of the password went out after the placeholder. A literal `\n` /
    # `\r` (an escaped line break) still ends it.
    r"(?P<val>(?:[bBrRuUfF]{1,2}|@)(?:" + r"\"(?:[^\"\\\r\n]|\\[^nr\r\n])*\"|'(?:[^'\\\r\n]|\\[^nr\r\n])*')"
    r"|\\\"[^\"\r\n]*?\\\"|\"(?:[^\"\\\r\n]|\\[^nr\r\n])*\"|'(?:[^'\\\r\n]|\\[^nr\r\n])*'"
    r"|\$\{\{[^}\r\n]*\}\}|\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}"
    # rc11 (review 10, B3): an UNTERMINATED quoted value -- the opening quote and no closing quote before the end of
    # the line (a file read cut off mid-value, `SECRET_KEY = 'Qyk4de...`). Also prefixed and JSON-escaped.
    r"|(?:(?:[bBrRuUfF]{1,2}|@)?(?:\"(?:[^\"\\\r\n]|\\[^nr\r\n])*|'(?:[^'\\\r\n]|\\[^nr\r\n])*)"
    r"|\\\"(?:[^\"\\\r\n]|\\[^\"nr\r\n])*)(?=\r|\n|\\[nr]|\Z)"
    r"|\{[^{}\s]*\}|(?:[^\s\"',;)\]}\\]|\\(?![nrt\"']))+"
    # rc10 (review 9, B2): an UNQUOTED value keeps going through `; , ) ] } ' " \`` when more value characters follow
    # with no space (`DB_PASSWORD=Xy7;Qz9vN2pLk9Rt4WmB`). Trailing punctuation still ends it (`password: hunter2},`).
    # The hold and the mask read this one group, so the span the mask replaces is the span the hold decided on.
    # rc11 (review 10, S): the part after the punctuation must hold a letter or digit -- `token=None):` is `None`,
    # not `None):`.
    # rc12 (generated value fuzz): between the punctuation and the next letter or digit, ANY punctuation may follow
    # (`4]@)x-51]FM0...` used to stop at `4`, because `)` could not follow `@`).
    r"(?:[,;)\]}'\"`](?:[^\s\\]|\\(?![nrt\"']))*?[A-Za-z0-9]"
    r"(?:[^\s\"',;)\]}\\`]|\\(?![nrt\"']))*)*"
    # rc12 (generated value fuzz): an unquoted value that STARTS with `, ; ) ] }` (`DB_PASSWORD=}n;tE~4]OY...`) -- only
    # when six or more further non-space characters follow, so `f(password=)` and `{password: x},` are unchanged.
    r"|[,;)\]}](?=[^\s]{6,})(?:[^\s\\]|\\(?![nrt\"']))+)")
# A command-line flag: `mysql --password X`, `--token=X`, `--api-key "X"`. Never a short flag (-p is too
# ambiguous to read as a credential).
CLIFLAG = re.compile(
    r"(?i)(?<![\w\-])--(?!no-)(?P<key>(?:[a-z0-9]+-)*(?:password|passwd|passphrase|pass|token|secret"
    r"|api-?key|access-key|secret-key|auth-token))(?:=|[ \t]+)"
    r"(?P<val>\"[^\"\r\n]*\"|'[^'\r\n]*'"
    # rc12 (generated matrix): a quoted value cut off before its closing quote (a truncated file read)
    r"|\"[^\"\r\n]{6,}(?=[ \t]*(?:\r|\n|\\[nr]|\Z))|'[^'\r\n]{6,}(?=[ \t]*(?:\r|\n|\\[nr]|\Z))"
    r"|[^\s\"']+)")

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


# `auth` alone is a credential key only when its value is a base64 user:password blob (Docker config.json's
# "auth"); `auth: true`, `auth: basic`, `auth: jwt` are settings (rc7, review 6).
_AUTH_BLOB = re.compile(r"^[A-Za-z0-9+/]{12,}={0,2}$")


def words_are_auth(key: str) -> bool:
    return _key_words(key) == ["auth"]


def _key_is_credential(key: str) -> bool:
    words = _key_words(key)
    if words == ["auth"]:
        return True           # decided by the value's shape in _literal_is_credential (rc7)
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
_KV_TEMPLATE = re.compile(r"^(?:\$\{\{[^}]*\}\}|\$\{[^}]*\}|\{\{[^}]*\}\}|\{[A-Za-z_][\w.\-]*\}|<[^<>\s][^<>]*>"
                          r"|%[A-Za-z_]\w*%|\$(?:env:)?[A-Z_][A-Z0-9_]*|\$env:[A-Za-z_]\w*"
                          r"|\$\d+|:[a-z_]\w*|@[a-z_]\w*)$")      # rc6: SQL placeholders $1, :name, @name
# A value that is MASKED or a stand-in: ********, xxxxxx, <redacted>, changeme, the words people type as a
# placeholder (password=password, token=example), and the schema words of a form or a config reference
# (Password: required, secrets: inherit).
_KV_MASKED = re.compile(r"(?i)^(?:[*x•….\-_#]+|\[?redacted\]?|<redacted>|changeme|change-me|placeholder"
                        r"|none|null|nil|true|false|undefined|password|passwd|pass|secret|token|example|dummy"
                        r"|sample|notasecret|not-a-secret|required|optional|string|str|text|hidden|yes|no|ok"
                        r"|n/a|na|tbd|todo|inherit|empty|blank|unset|auto|default|any|bool|boolean|int|integer"
                        r"|number|object"
                        # rc7 (review 6): the stand-ins people paste from a README
                        r"|replace[-_ ]?me|replace[-_ ]with[-_ ].+|fill[-_ ]?me[-_ ]?in|insert[-_ ].+|enter[-_ ].+"
                        r"|put[-_ ].+[-_ ]here|.+[-_ ]here|x{3,}|\?{3,}"
                        r"|(?:your|my)[-_]?(?:own[-_]?)?(?:password|passwd|pass|secret|token|api[-_]?key|key"
                        r"|pw|pwd)(?:[-_]?here)?|your[-_ ].+)$")
# Code: a call, a subscript, or an attribute of a well-known configuration namespace.
_KV_CALL = re.compile(r"^[A-Za-z_][\w.:]*\s*[(\[]")       # rc6: Rust/C++ paths (env::var(...))
_KV_NAMESPACE = re.compile(r"(?i)^(?:self|this|cls|os|env|environ|process|config|cfg|conf|settings|secrets"
                           r"|ctx|context|args|opts|options|params|request|req|vault|app|creds|credentials"
                           r"|st|props|state|data)\.[A-Za-z_]")
# rc6 (review 5, S1): a value that is CODE, not a literal -- a member access on a lower-case identifier
# (response.token, data.accessToken, import.meta.env.VITE_API_KEY, process.env.TOKEN, r.Header), an
# expression keyword (await getToken(), new Token(), yield x), a shell substitution ($(openssl rand -hex 16),
# `cmd`), or a value followed on the line by a call, subscript, attribute or concatenation
# ('Bearer ' + t, getToken (), x[0]). A literal password with a dot whose first part is capitalised or
# carries a digit (Summer2024.Pass, hunter2.x) is still a literal.
_KV_MEMBER = re.compile(r"^[a-z_$][A-Za-z_$]*(?:\.[A-Za-z_$][\w$]*)+$")
_KV_KEYWORDS = frozenset({"await", "new", "yield", "typeof", "async", "lambda", "function", "fn", "func", "not",
                          "await!", "go", "defer", "return", "import", "require", "readonly", "static",
                          "try", "try!", "try?"})   # rc13 (review A, FP): Swift/Kotlin `let token = try await ...`
# rc13 (review A, FP): a constant on a CapitalisedType (`BuildConfig.MAPS_API_KEY`, `Constants.API_KEY`), and a PHP
# variable read through a subscript or an arrow (`$_POST['password']`, `$cfg->token`), are code, not literals.
_KV_TYPE_CONST = re.compile(r"^[A-Z][A-Za-z0-9]*(?:\.[A-Za-z_]\w*)*\.[A-Z][A-Z0-9]*_[A-Z0-9_]+$")
_KV_PHP_VAR = re.compile(r"^\$[A-Za-z_]\w*(?:\[|->)")
# rc13 (review A, detection B2): a QUOTED literal followed by a SPACE and a bracketed remark (`"..." (expires 2027)`,
# `"..." [prod]`) is a literal with a remark, not a call or a subscript.
_KV_REMARK_AFTER = re.compile(r"^[ \t]+[(\[]")
_KV_EXPR_AFTER = re.compile(r"^\s*(?:\(|\[|\.[A-Za-z_$]|\+|\?\.|\?\?)")
# A bare identifier with an underscore (access_token, API_KEY) is a variable or constant reference.
# Known miss, documented: an UNQUOTED literal password that is shaped like one (my_pass_1) passes.
_KV_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*$")
# After a `key: value` with an unquoted value, what may follow on the same line for the value to be the
# WHOLE value (YAML, a header, a JSON-ish object) rather than the first word of prose ("password: my dog").
_KV_LINE_END = re.compile(r"^[ \t]*(?:$|\r|[,;}\])\"'`]|#|//|\\[nrt])")   # rc7: a closing quote; rc8: an escape
# rc10 (review 9, B1): a line ends at LF, CRLF, a bare CR, or their escapes (`\n`, `\r`, `\r\n`). Before rc10 the rest
# of a CRLF line was "\r", which is not `$`, so every unquoted `key: value` in a Windows-saved file (compose, k8s,
# nested YAML, INI `password:`, an HTTP header) was read as prose and not held.
_REST_CUT = re.compile(r"\r\n?|\n|\\[nr]")
# rc8 (review 7, S5): a TYPE ANNOTATION is not a value -- `password: SecretStr`, `apiKey: ApiKey;`,
# `access_token: AccessToken`, `private_key: bytes`, `token: jwt`. Read only after `:` with no quotes: a
# CamelCase name of two or more words without digits, or a primitive type word. Known miss, documented: an
# unquoted password that IS a CamelCase pair of words after a colon (`password: CorrectHorse`).
_KV_TYPE_CAMEL = re.compile(r"^[A-Z][a-z]+(?:[A-Z][a-z]+)+$")
_KV_TYPE_WORDS = frozenset({"str", "string", "bytes", "bytearray", "jwt", "uuid", "int", "integer", "float",
                            "bool", "boolean", "number", "any", "unknown", "object", "buffer", "uint8array",
                            "char", "varchar", "text", "binary", "blob", "secretstr", "secretbytes", "hashed",
                            "optional", "mapped", "none", "void", "never", "date", "datetime", "url", "uri"})


# rc7 (review 6): a method called on a string LITERAL keeps it a literal: "s3cr3t".encode(), 'pw'.strip().
_KV_LITERAL_METHOD = re.compile(r"^\.(?:encode|decode|strip|rstrip|lstrip|trim|trimEnd|trimStart|getBytes"
                                r"|toCharArray|ToCharArray|as_bytes|to_string|toString|to_owned|into|bytes|chars)\(")
_KV_STR_PREFIX = re.compile(r"^(?:[bBrRuUfF]{1,2}|@)(?=[\"'])")
# Provider documentation keys (AWS's example key id and secret end in EXAMPLE / EXAMPLEKEY) name nobody (rc7).
_DOC_EXAMPLE = re.compile(r"EXAMPLE")

_KV_PREFIXED_MASK = re.compile(r"^(?:[A-Za-z0-9]{1,8}[-_]){1,3}(?:[xX*\u2022.]{4,}|\.{3}|\u2026)$")

# ---- rc11 (review 10) -----------------------------------------------------------------------------------
# B3: an UNTERMINATED quoted value -- the KEYVALUE pattern's value group also takes an opening quote with no closing
# quote before the end of the line. Such a value is a literal of at least this many characters.
_UNTERMINATED_MIN = 6
# The same unterminated quoted value, for the SQL, PHP define and XML shapes below.
_UNTERM_Q = (r"(?:'(?:[^'\\\r\n]|\\[^nr\r\n])*|\"(?:[^\"\\\r\n]|\\[^nr\r\n])*)(?=\r|\n|\\[nr]|\Z)")
_CLOSED_LITERAL = re.compile(r"\"(?:[^\"\\\r\n]|\\[^nr\r\n])*\"|'(?:[^'\\\r\n]|\\[^nr\r\n])*'|\\\"[^\"\r\n]*?\\\"",
                             re.S)


def is_unterminated(raw: str) -> bool:
    """True when a value group opens a quote (`"`, `'`, or JSON-escaped `\\"`) that it never closes."""
    if not raw or not (raw[0] in "\"'" or raw.startswith(("\\\"", "\\'"))):
        return False
    return _CLOSED_LITERAL.fullmatch(raw) is None


# S (false positives): an unquoted value that is CODE, not a literal.
#   a generic call or type            writable<string | null>(null), new Map<string, Token>()
#   a variable in an argument list    f(token=tok), def __init__(self, token=None)  (None is a masked word)
#   a variable in a dict literal      json={'username': user, 'password': pw}
_KV_GENERIC = re.compile(r"^[A-Za-z_$][\w$.]*<[A-Za-z_]")
# A VARIABLE name, as code spells one: lower-case words with underscores (`pw`, `user_token`) or camelCase
# (`authToken`), no digits. `f(password=s3cr3tPw)` keeps holding -- a digit or a mixed-case run reads as a literal.
_KV_IDENT = re.compile(r"^(?:[a-z_$][a-z_$]*|[a-z]+(?:[A-Z][a-z]+)+)$")


# rc12 (generated value fuzz): a generated password such as `d(R"jGLwe...%SW?` or `Gq[T(<?_a;T8f/O...` was read as a
# CALL or a SUBSCRIPT and not held. A value is read as code only when it could be code: its brackets and quotes are
# balanced and it carries none of the characters an expression of that shape never has.
_NOT_CODE_CHARS = re.compile(r"[!@#%^&*~|{}]")      # not `?` `;` (`.await?;`, `a?.b`) or `\` (an escaped view)
# rc18 (agy, rc17 claim A): what may follow the closing bracket of a call or subscript, as a DECISION MATRIX (README, Known
# misses). After a closer at depth 0 the rest of the value is code only if it is a chain of
#   end or whitespace            f(x)   f(x) tail            `(` `[`  a chained call or subscript, unless its contents hold a
#                                                            credential-shaped run of 6+ characters (short contents: known miss);
#                                                            it must CLOSE in the value, and what follows ITS closer is decided by these same rows (rc19)
#   `.` + a member name          f(x).strip()  f(x).json     the name must be WORDS (snake_case, camelCase, PascalCase of
#                                                            at most 4 words, or UPPER_SNAKE): no digit, no random-case run -- so a
#                                                            tail like `Qz9vN2pLk9Rt4WmB` is the credential
#   `,` `;` `:` + end/whitespace   f(a), f(b)   f(x);   a[0]:   (a glued `,` `;` `:` is part of the value)
#   `?` + end, whitespace, `;` or `.`   f(x)?;   f(x)?.y   (Rust's try operator, `?.`)
# anything else (`_ $ - = + ~ / @ < > ! " ' \\ `, a digit or letter, a `.` with no member name) is the credential.
_CODE_MEMBER = re.compile(r"(?:[a-z_$][a-z_$]*|[a-z]+(?:[A-Z][a-z]+){1,3}|(?:[A-Z][a-z]+){1,4}|[A-Z]+(?:_[A-Z]+)+)")   # _KV_IDENT's shapes + PascalCase
_WORD_RUN = re.compile(r"[A-Za-z0-9_$]*")
_WORD_RUN_ALL = re.compile(r"[A-Za-z0-9_$]+")


def _closer_tail_is_code(s: str, j: int, tail: str | None = None) -> bool:
    """True when `s[j:]`, what follows a closing bracket at depth 0, is something real code puts there. `tail` is `s` with
    the rest of its line (the value group stops before a closer that nothing alphanumeric follows, so `f(x)(y)` is read as
    `f(x)(y`): a chained bracket the value leaves open is read to its closer there."""
    n = len(s)
    ext = tail if tail is not None and tail.startswith(s) else s
    while True:
        if j >= n or s[j].isspace():
            return True
        c = s[j]
        if c in "([":
            # a chained call or subscript (known miss for `)(x)`); rc19 (agy rc18 F1): it must CLOSE inside the value, its
            # contents may not hold a credential-shaped run (6+ word characters that are not a member name or a number),
            # and what follows its own closer is decided by this same function (the loop), so `)(>)Qz9v...` is the credential
            stack, k = [], j
            while k < len(ext):
                ch = ext[k]
                if ch in "([":
                    stack.append(")" if ch == "(" else "]")
                elif ch in ")]":
                    if not stack or stack.pop() != ch:
                        return False      # a closer of the other kind: not a balanced chain
                    if not stack:
                        break
                k += 1
            if stack:
                return False              # an UNCLOSED chained bracket (`Winter(2026)(x`) is a credential
            if any(len(r) >= 6 and not r.isdigit() and not _CODE_MEMBER.fullmatch(r)
                   for r in _WORD_RUN_ALL.findall(ext[j + 1:k])):
                return False
            if k + 1 >= n:
                return True               # the chain closes at the end of the value or past it (only punctuation follows: known miss A)
            j = k + 1
            continue
        if c == "?":                  # Rust's `?`, `?.` (Kotlin, TS, C#): the try or optional operator, then the end, a `;` or a member
            j += 1
            if j < n and not s[j].isspace() and s[j] not in ".;":
                return False
            continue
        if c in ",;:":
            return j + 1 >= n or s[j + 1].isspace()
        if c != ".":
            return False
        run = _WORD_RUN.match(s, j + 1).group()
        if not run or not _CODE_MEMBER.fullmatch(run):
            return False
        j += 1 + len(run)


def _could_be_code(val: str, tail: str | None = None) -> bool:
    """`val` is what the pattern read; `tail` (when given) is the value with the rest of its line, which is where a
    call or subscript closes (`useToken()` is read as `useToken(`). In `val` a closer with no opener is not code. In
    the tail the scan stops at the first closer that belongs to an enclosing expression (`f(password=getpass.getpass
    ('x'))`, a JSON string's `"}`); an opener left open, or a quote the value opened and its line never closes, is not
    code (`os.environ["PW` is read from `os.environ["PW"]`, whose line closes it)."""
    if _NOT_CODE_CHARS.search(val):
        return False
    opened = [q for q in "\"'" if val.count(q) % 2]
    if opened and tail is None:
        return False
    close = {")": "(", "]": "[", ">": "<"}
    tail_cut = re.split(r"\s(?:#|//)", tail, 1)[0] if tail is not None else None
    for s, strict in ((val, True), (tail_cut, False)):
        if s is None:
            continue
        depth = {"(": 0, "[": 0, "<": 0}
        end = len(s)
        for i, ch in enumerate(s):
            if ch in depth:
                depth[ch] += 1
            elif ch in close:
                if depth[close[ch]] == 0:
                    if strict and ch != ">":
                        return False      # `4]@)x` -- a closer the value never opened
                    end = i
                    break                 # the tail ran into its enclosing expression
                depth[close[ch]] -= 1
                if strict and ch != ">" and not any(depth.values()) and not _closer_tail_is_code(s, i + 1, tail_cut):
                    return False      # rc17/rc18 (agy): `Winter(2026)_Qz9v...`, `Winter(2026).Qz9v...` -- see _closer_tail_is_code:
                                      # after a closer code ends, spaces, chains a member name or a bracket; the rest is the credential
                if not strict and not any(depth.values()):
                    end = i + 1
                    break                 # rc13 (review A, FP): the call or subscript is complete here; what
                                          # follows (a JSON wrapper's `"}`) belongs to the enclosing text
            elif not strict and ch in ";}" and not any(depth.values()) and not any(s[:i].count(q) % 2 for q in "\"'"):
                end = i
                break                     # the statement ends (`...expect("x");`, a JSON string's `"}`)
        if not strict and (depth["("] or depth["["] or depth["<"]):
            return False          # an opener never closed on its line: not a call
        if not strict and any(s[:end].count(q) % 2 for q in opened):
            return False          # a quote the value opened is never closed on its line
    return True


def _kv_is_code_reference(m: re.Match, val: str, rest: str) -> bool:
    if _KV_GENERIC.match(val) and _could_be_code(val, val + rest):
        return True
    if not _KV_IDENT.match(val):
        return False
    after = rest.lstrip()[:1]
    if after not in ("", ",", ")", "}"):
        return False
    s = m.string
    line_start = max(s.rfind("\n", 0, m.start()), s.rfind("\r", 0, m.start())) + 1
    prefix = s[line_start:m.start("key")]
    key_end = m.end("key")
    key_quoted = s[key_end:key_end + 1] in ("\"", "'") or s.startswith(("\\\"", "\\'"), key_end)
    if key_quoted:
        before = prefix.rstrip().rstrip("\"'\\").rstrip()
        if before[-1:] in ("{", ",", "("):
            return True       # {'username': user, 'password': pw}
    if after in (",", ")") and prefix.count("(") > prefix.count(")"):
        return True           # f(token=tok)
    return False


def _literal_is_credential(key: str, val: str, quoted, tail: str | None = None) -> bool:
    if len(val) < 2 or val.startswith("__BIFROST_") or (val.startswith("=") and not quoted):
        return False          # rc12: a QUOTED value may start with `=`; unquoted `password == x` is a comparison
    if _KV_TEMPLATE.match(val) or _KV_MASKED.match(val) or _KV_PREFIXED_MASK.match(val):
        return False          # sk-xxxxxxxx: a provider prefix over a masked run is a placeholder (rc6)
    if _DOC_EXAMPLE.search(val):
        return False          # AWS's documented example keys (rc7)
    if val == key or (re.fullmatch(r"[A-Z][A-Z0-9_]*", val.rsplit("/", 1)[-1])
                      and val.rsplit("/", 1)[-1].lower() == key.lstrip("_").lower()):
        return False          # SET_TOKEN = 'SET_TOKEN', 'auth/SET_TOKEN': a constant named after itself (rc9, S7)
    if words_are_auth(key) and not _AUTH_BLOB.match(val):
        return False          # `auth:` is a credential only as a base64 blob (Docker config.json, rc7)
    if quoted != "'" and val.startswith(("$(", "`")):
        return False          # "$(cat /run/secrets/x)": a shell substitution, also inside double quotes (rc6)
    words = _key_words(key)
    if words and words[-1] == "pwd" and re.match(r"^(?:[/~]|[A-Za-z]:[\\/])", val):
        return False          # `pwd: /var/www` -- a shell's working directory, not a password
    if val.isdigit() and len(val) < 6 and not (words and words[-1] in (
            "password", "passwd", "passphrase", "pwd", "pass") or (words and words[-1].endswith("password"))):
        return False          # token=42 is a count; password=1234 is a PIN
    if not quoted:
        if _KV_TYPE_CONST.match(val) or _KV_PHP_VAR.match(val):
            return False      # rc13: BuildConfig.MAPS_API_KEY, $_POST['password']
        if val.startswith(("$(", "`")) or val.lower() in _KV_KEYWORDS or _KV_MEMBER.match(val):
            return False      # code: await x, $(cmd), response.token, import.meta.env.X (rc6, review 5)
        if ((_KV_CALL.match(val) or _KV_NAMESPACE.match(val)) and _could_be_code(val, tail)) or _KV_IDENTIFIER.match(val):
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
    if raw.startswith('\\"') and raw.endswith('\\"') and len(raw) >= 4:
        raw = raw[1:-2] + '"'   # JSON-escaped, pasted inside another string: {\"password\": \"...\"} (rc6)
    prefix = _KV_STR_PREFIX.match(raw)
    if prefix:
        if "f" in prefix.group(0).lower() and "{" in raw:
            return False      # an f-string with a substitution is code (rc7)
        raw = raw[prefix.end():]      # b'...', r"...", @"..." -- still a literal (rc7, review 6)
    if is_unterminated(raw):
        # rc11 (review 10, B3): a quoted value cut off before its closing quote (a truncated file). It is a literal;
        # it must be long enough to be one -- `token = "` alone, or `'s` in prose, is not.
        opener = raw[1] if raw.startswith("\\") else raw[0]
        val = (raw[2:] if raw.startswith("\\") else raw[1:]).strip()
        if m.group("sep") == ":" and re.search(r"\s", val):
            return False      # `secret: 'cause I said so` -- after `:` an apostrophe and words are prose
        return len(val) >= _UNTERMINATED_MIN and _literal_is_credential(key, val, opener)
    quoted = raw[:1] if (raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2) else ""
    val = (raw[1:-1] if quoted else raw).strip()
    rest = _REST_CUT.split(m.string[m.end():], 1)[0]
    if not quoted and _kv_is_code_reference(m, val, rest):
        return False          # rc11 (review 10, S): f(token=tok), {'password': pw}, writable<string | null>(null)
    if not quoted and m.group("sep") == ":":
        if not _KV_LINE_END.match(rest):
            return False
        if _KV_TYPE_CAMEL.match(val) or val.lower() in _KV_TYPE_WORDS:
            return False      # a type annotation (rc8, review 7, S5)
    if _KV_EXPR_AFTER.match(rest) and not (quoted and (_KV_LITERAL_METHOD.match(rest) or _KV_REMARK_AFTER.match(rest))):
        return False          # 'Bearer ' + t, getToken (), x[0], a.b -- an expression, not a literal (rc6)
    return _literal_is_credential(key, val, quoted, tail=val + rest)


def cliflag_is_credential(m: re.Match) -> bool:
    raw = m.group("val")
    quoted = raw[:1] if (raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2) else ""
    val = (raw[1:-1] if quoted else raw).strip()
    if not quoted and raw[:1] in "\"'":         # rc12: unterminated -- a cut-off quoted value
        quoted, val = raw[:1], raw[1:].strip()
    if val.startswith("-"):
        return False          # the next flag, not a value
    return _literal_is_credential(m.group("key"), val, quoted)


# A passphrase is several words by design ("correct horse battery staple"), so for a key ending in
# `passphrase` the value is the whole rest of the line -- the mask takes all of it. rc7: never across a line.
PASSPHRASE = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?P<key>[A-Za-z0-9_.\-]*?passphrase)"
                        r"[\"']?[ \t]*(?:=>|:=|[:=])[ \t]*(?P<val>[^\r\n]*[^\s\r\n])")


def passphrase_is_credential(m: re.Match) -> bool:
    raw = m.group("val").strip().rstrip(",;")
    quoted = raw[:1] if (raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2) else ""
    val = (raw[1:-1] if quoted else raw).strip()
    return _literal_is_credential(m.group("key"), val, True)


# ---- rc7 (review 6): credentials in the config formats people paste -----------------------------------
def _unquote(raw: str) -> tuple[str, str]:
    raw = raw.strip()
    quoted = raw[:1] if (raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2) else ""
    return (raw[1:-1] if quoted else raw).strip(), quoted


# rc8 (review 7, S4): an AWS secret access key behind a LABEL with spaces, as the console and the IAM
# download show it: `Secret access key: <40 chars>`.
AWSLABEL = re.compile(r"(?i)(?<![A-Za-z0-9])secret[ _\-]?access[ _\-]?key[\"']?[ \t]*(?:=>|:=|[:=])[ \t]*[\"']?"
                      r"(?P<val>[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])|[A-Za-z0-9/+]{16,39}" + _CUT + r")")


def awslabel_is_credential(m: re.Match) -> bool:
    return _literal_is_credential("secret_access_key", m.group("val"), '"')


# rc10 (review 9): an Azure connection string's key -- `AccountKey=<base64>` (storage), `SharedAccessKey=<base64>`
# (Service Bus / Event Hubs). The key names are not credential words on their own (`account` + `key`).
AZUREKEY = re.compile(r"(?i)(?<![A-Za-z0-9])(?:AccountKey|SharedAccessKey)[ \t]*=[ \t]*"
                      r"(?P<val>[A-Za-z0-9+/]{20,}={0,2})(?![A-Za-z0-9+/=])")


def azurekey_is_credential(m: re.Match) -> bool:
    return _literal_is_credential("account_key", m.group("val"), '"')


# A URL query parameter: ...?api_key=VALUE&..., &token=VALUE (with or without a scheme in front).
QUERYKEY = re.compile(r"[?&](?P<key>_*[A-Za-z][A-Za-z0-9_.\-]*)=(?P<val>[^&#\s\"'<>]+)")


def querykey_is_credential(m: re.Match) -> bool:
    return _key_is_credential(m.group("key")) and _literal_is_credential(m.group("key"), m.group("val"), '"')


# A Dockerfile `ENV KEY value` (the space form; `ENV KEY=value` is a KEYVALUE).
DOCKERENV = re.compile(r"(?im)(?:^|" + _ESC_BEFORE + r")[ \t]*ENV[ \t]+(?P<key>[A-Za-z_][A-Za-z0-9_]*)[ \t]+"
                       r"(?P<val>[^\s=\\](?:[^\r\n\\]|\\(?![nrt]))*?)[ \t]*(?=\r?$|\r|" + _ESC_AHEAD + r")")  # rc10: CRLF


def dockerenv_is_credential(m: re.Match) -> bool:
    val, quoted = _unquote(m.group("val"))
    return _key_is_credential(m.group("key")) and " " not in val and _literal_is_credential(
        m.group("key"), val, quoted or '"')


# curl -u user:password / --user user:password
CURLUSER = re.compile(r"(?<![\w\-])(?:-u|--user)[ \t]+[\"']?[^\s:\"']+:(?P<val>[^\s\"']+)")


def curluser_is_credential(m: re.Match) -> bool:
    return _literal_is_credential("password", m.group("val"), '"')


# .netrc: `machine HOST login USER password PW`, on one line or several. Only when `machine` is present.
# rc10 (review 9, B1): also after an escaped line break (`...\r\npassword PW`), and the value stops at one.
NETRC = re.compile(r"(?i)(?:" + _ESC_BEFORE + r"|(?<![\w\-]))password[ \t]+(?P<val>(?:[^\s\\]|\\(?![nrt]))+)")


def netrc_is_credential(m: re.Match) -> bool:
    if not re.search(r"(?i)(?<![\w\-])machine[ \t]+\S+", m.string[:m.start()]):
        return False
    return _literal_is_credential("password", m.group("val"), '"')


# XML: <password>VALUE</password>, <db:apiKey>VALUE</db:apiKey> (Maven settings.xml, app configs).
# rc10 (review 9): the value may sit on its own line between the tags (`<password>\r\n  VALUE\r\n</password>`).
_XML_NL = r"[ \t]*(?:\r?\n|\r|\\r\\n|\\n)?[ \t]*"
XMLCRED = re.compile(r"<(?P<tag>(?:[A-Za-z][\w.\-]*:)?(?P<key>[A-Za-z_][\w.\-]*))>" + _XML_NL +
                     r"(?P<val>[^<\s][^<\r\n]*?[^<\s\\]|[^<\s\\]{2})" + _XML_NL + r"</(?P=tag)>")
# rc11 (review 10, B3): an element cut off before its closing tag (a truncated settings.xml): `<password>VALUE` to the
# end of the line with no `</password>`.
XMLOPEN = re.compile(r"<(?P<tag>(?:[A-Za-z][\w.\-]*:)?(?P<key>[A-Za-z_][\w.\-]*))>[ \t]*"
                     r"(?P<val>[^<\s\\](?:[^<\r\n\\]|\\[^nr\r\n])*?)[ \t]*"
                     r"(?=(?:</[\w.:\-]*)?(?:\r|\n|\\[nr]|\Z))")


def xmlcred_is_credential(m: re.Match) -> bool:
    val = m.group("val").strip()
    return _key_is_credential(m.group("key")) and not words_are_auth(m.group("key")) and \
        _literal_is_credential(m.group("key"), val, '"')


def xmlopen_is_credential(m: re.Match) -> bool:
    return len(m.group("val").strip()) >= _UNTERMINATED_MIN and xmlcred_is_credential(m)


# PHP define('DB_PASSWORD', '...')
PHPDEFINE = re.compile(r"(?i)(?:" + _ESC_BEFORE + r"|(?<![A-Za-z0-9_]))define\s*\(\s*\\?[\"'](?P<key>[A-Za-z0-9_]+)"
                       r"\\?[\"']\s*,\s*(?P<val>'[^'\r\n]*'|\\\"[^\"\r\n]*?\\\"|\"[^\"\r\n]*\"|" + _UNTERM_Q + r")")


def _unterminated_literal(raw: str):
    """(val, opener) for an unterminated quoted value of at least _UNTERMINATED_MIN characters, else None."""
    if not is_unterminated(raw):
        return None
    val = raw[1:].strip()
    return (val, raw[0]) if len(val) >= _UNTERMINATED_MIN else ("", raw[0])


def phpdefine_is_credential(m: re.Match) -> bool:
    raw = m.group("val")
    unt = _unterminated_literal(raw)
    if unt is not None:       # rc11 (review 10, B3): define('DB_PASSWORD', 'cut-off...
        return bool(unt[0]) and _key_is_credential(m.group("key")) and \
            _literal_is_credential(m.group("key"), unt[0], unt[1])
    if raw.startswith('\\"') and raw.endswith('\\"') and len(raw) >= 4:
        raw = raw[1:-2] + '"'     # JSON-escaped quotes (rc8)
    val, quoted = _unquote(raw)
    return _key_is_credential(m.group("key")) and _literal_is_credential(m.group("key"), val, quoted)


# SQL: CREATE/ALTER USER ... IDENTIFIED BY '...' / WITH [ENCRYPTED] PASSWORD '...'
SQLPASS = re.compile(r"(?i)\b(?:identified\s+(?:with\s+\S+\s+)?by|with\s+(?:encrypted\s+)?password|password\s*=)"
                     r"\s+(?P<val>'[^'\r\n]*'|\"[^\"\r\n]*\"|" + _UNTERM_Q + r")")


def sqlpass_is_credential(m: re.Match) -> bool:
    unt = _unterminated_literal(m.group("val"))
    if unt is not None:       # rc11 (review 10, B3): ... PASSWORD 'cut-off...
        return bool(unt[0]) and _literal_is_credential("password", unt[0], unt[1])
    val, quoted = _unquote(m.group("val"))
    return _literal_is_credential("password", val, quoted)


# rc9 (review 8, S2): the Postgres / MySQL role forms. `CREATE ROLE app WITH LOGIN PASSWORD '...'`, `CREATE USER x
# WITH SUPERUSER PASSWORD '...'`, `ALTER USER x PASSWORD '...'`, `ALTER ROLE x ENCRYPTED PASSWORD '...'` -- the
# PASSWORD keyword anywhere in a CREATE/ALTER ROLE|USER|LOGIN statement (also inside `psql -c "..."`) -- and MySQL's
# `SET PASSWORD [FOR user] = '...'` (optionally `PASSWORD('...')`). The value must be a quoted literal: `PASSWORD
# NULL`, `PASSWORD $1` and psql's `:'pw'` are not credentials.
SQLROLE = re.compile(r"(?i)\b(?:create|alter)\s+(?:role|user|login)\s[^;\r\n]*?\b(?:(?:un)?encrypted\s+)?password"
                     r"\s*=?\s*(?P<val>'[^'\r\n]*'|\"[^\"\r\n]*\"|" + _UNTERM_Q + r")")
SETPASS = re.compile(r"(?i)\bset\s+password\b[^=;\r\n]*=\s*(?:password\s*\(\s*)?(?P<val>'[^'\r\n]*'|\"[^\"\r\n]*\""
                     r"|" + _UNTERM_Q + r")")


# ---- provider placeholders --------------------------------------------------------------------------
_SECRET_PREFIX = re.compile(r"^(?:sk-(?:ant-(?:api\d+-)?|proj-|svcacct-|admin-|None-|or-v1-)?|github_pat_"
                            r"|gh[pousr]_|glpat-|AIza|hf_|(?:sk|rk)_(?:live|test)_|xox[abprs]-|AKIA|ASIA|npm_|ya29\.|SG\.)")


def secret_is_credential(m: re.Match) -> bool:
    """rc7 (review 6): a provider prefix over a run of x / X / * / 0 (sk-xxxxxxxx..., ghp_XXXX...) and the
    providers' own documentation keys (AWS's example ids end in EXAMPLE) are placeholders, not credentials."""
    tok = m.group(0)
    body = _SECRET_PREFIX.sub("", tok)
    if body and set(body.lower()) <= set("x*0._-"):
        return False
    return not _DOC_EXAMPLE.search(tok)


# ---- bare hex -------------------------------------------------------------------------------------
# rc6 (review 5, S1): a hex run of 32+ characters is a credential only when a CREDENTIAL WORD sits before it
# on the same line (api key, token, secret, password, auth, bearer, signature, hmac, private key...). A bare
# digest -- a sha256sum line, `Digest: ...`, a docker image id, a git SHA, an MD5, a dash-less UUID -- names
# nothing and passes. Before rc6 any bare run of 41+ hex held, which made the default mode refuse ordinary
# checksums. Shared by the hold (privacy_filter) and the mask (egress_guard), which keeps it LAST.
# rc7 (review 6, B3): the mask decides every shape against the ORIGINAL text, so this context is never
# read from text an earlier substitution has already changed.
HEXSECRET = re.compile(r"(?<![A-Za-z0-9_\-])[A-Fa-f0-9]{32,}(?![A-Za-z0-9_\-])")
_HEX_CONTEXT = re.compile(r"(?i)(?:api[\s_.\-]?key|access[\s_.\-]?key|secret|token|passw(?:or)?d|passphrase"
                          r"|\bpwd\b|credential|bearer|authorization|\bauth\b|signature|\bhmac\b"
                          r"|private[\s_.\-]?key|\bapikey\b|\bkey\b)")
_HEX_DIGEST_LABEL = re.compile(r"(?i)(?:sha\d*|md5|digest|checksum|hash|blake2[bs]?|crc32)\s*[:=@]?\s*$")


def hex_is_credential(m: re.Match) -> bool:
    s = m.string
    line_start = max(s.rfind("\n", 0, m.start()), s.rfind("\r", 0, m.start())) + 1   # rc10: CR too
    before = s[max(line_start, m.start() - 64):m.start()]
    if _HEX_DIGEST_LABEL.search(before):
        return False          # sha256:..., md5 ..., checksum=...
    return _HEX_CONTEXT.search(before) is not None


def _dburl_is_credential(m: re.Match) -> bool:
    pw = m.group("pw")
    return not (pw.startswith("__BIFROST_") or _KV_TEMPLATE.match(pw) or _KV_MASKED.match(pw))


# ---- rc12 (generated matrix): credentials CUT OFF by a truncation -----------------------------------------------
# The generated matrix (tests/test_rc12_generated_matrix.py) runs every claimed example cut off in the middle of its
# value and before a `[... truncated ...]` marker. Three shapes need their full length to match and missed the cut:
#   * a bare `Bearer` token shorter than 16 characters because the rest was cut;
#   * a connection URL cut before `@host` -- `postgresql://app:QBdB...` -- whose "port" is not a number, so it cannot
#     be `host:port`; and one whose password contains `@` cut before the real host (the mask took only up to the
#     first `@` and the rest went out);
# (A JWT cut inside its payload is NOT read: two segments with no signature are the documented JWT negative, and the
# cut token is not usable without its signature. It is a pinned known miss of the generated matrix.)
# Each only at a cut (the text ends there, or the next line is the truncation marker), and only with a body that reads
# as key material, so a sentence that ends in a URL or the word "bearer" is not one.
BEARERCUT = re.compile(r"(?i)\bbearer\s+(?!__BIFROST_)(?P<body>(?:[A-Za-z0-9._~+/=:\-]|\\/|%[0-9A-Fa-f]{2}){8,})"
                       + _CUT)


def bearercut_is_credential(m: re.Match) -> bool:
    body = m.group("body")
    return bool(re.search(r"\d", body) or (re.search(r"[a-z]", body) and re.search(r"[A-Z]", body)))


DBURLCUT = re.compile(r"(?i)\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@\"'<>]*:(?P<pw>[^\s/\"'<>]{4,})" + _CUT)


def dburlcut_is_credential(m: re.Match) -> bool:
    pw = m.group("pw")
    if pw.isdigit():
        return False          # `scheme://host:5432` -- a port
    return not (pw.startswith("__BIFROST_") or _KV_TEMPLATE.match(pw) or _KV_MASKED.match(pw))


# ---- rc7 (review 6, B2): JSON object PAIRS -------------------------------------------------------------
# A walker that reads a dict's key and value as two separate strings never sees `"password": "..."` as an
# assignment. Every walker (the hold, the image leak check, the published-source mask and leak check) asks
# these instead, for every str key with a str value -- and, under a credential-named key whose value is a
# JSON-schema object, for its default / example / examples / const literals.
SCHEMA_LITERAL_KEYS = frozenset({"default", "example", "examples", "const"})


def pair_is_credential(key, value) -> bool:
    """True if the dict entry key -> value is a credential: a credential-named key with a LITERAL string
    value (a JSON string is a literal, so the code rules that apply to unquoted text do not apply)."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)    # rc9 (review 8, S3): {"password": 84729163} -- a number is a literal too (never a bool)
    if not isinstance(key, str) or not isinstance(value, str):
        return False
    if key.strip().lower() in ("authorization", "proxy-authorization"):
        a = _AUTH_VALUE.match(value.strip())       # rc8 (review 7, B3): {"Authorization": "Basic ..."}
        return bool(a) and not a.group("cred").startswith("__BIFROST_") and not (
            set(a.group("cred").lower()) <= set("x*0._-"))
    k = key.lstrip("_")
    return bool(k) and _key_is_credential(k) and _literal_is_credential(k, value.strip(), '"')


def pair_text(key, value) -> str | None:
    """A line the KEYVALUE shape reads as this pair -- for walkers that scan text -- or None when the pair is
    not a credential. The line names the key only: `KEY="..."` with quotes and line breaks removed."""
    if not pair_is_credential(key, value):
        return None
    if isinstance(value, int):
        value = str(value)
    if key.strip().lower() in ("authorization", "proxy-authorization"):
        return "Authorization: " + re.sub(r"[\"\r\n\\]", " ", value.strip())   # AUTHHEADER reads it (rc8)
    skey = re.sub(r"[^A-Za-z0-9_.\-]", "_", key).lstrip("_.-") or "password"
    sval = re.sub(r"[\"\r\n\\]", " ", value.strip())
    return '%s="%s"' % (skey, sval)


def json_container(s):
    """rc8 (review 7, B2): the decoded value when the string `s` holds a JSON object or array (an OpenAI tool
    call's `arguments` is always one), else None. The walkers read the decoded structure too, so a pair or a
    line inside it is seen the way it was written, not through its escapes."""
    return json_container_layers(s)[0]


def json_container_layers(s):
    """(value, layers): json_container's value, and how many JSON STRING literals wrapped it (0 for plain JSON
    text). rc11 (review 10, B4): JSON encoded twice -- a JSON string literal whose text is itself JSON -- is decoded
    too, up to VIEW_DEPTH wraps; a mask re-encodes the same number of times."""
    import json
    for layers in range(VIEW_DEPTH + 1):
        if not isinstance(s, str):
            return None, 0
        st = s.strip()
        if len(st) < 2:
            return None, 0
        if st[0] == '"' and st[-1] == '"':
            try:
                s = json.loads(st)
            except Exception:  # noqa: BLE001
                return None, 0
            continue
        if st[0] not in "{[" or st[-1] not in "}]":
            return None, 0
        try:
            v = json.loads(st)
        except Exception:  # noqa: BLE001
            return None, 0
        return (v, layers) if isinstance(v, (dict, list)) else (None, 0)
    return None, 0


def credential_key(key) -> bool:
    """A credential-NAMED key (the value decides whether the pair is a credential)."""
    return isinstance(key, str) and bool(key.lstrip("_")) and _key_is_credential(key.lstrip("_"))


# ---- rc9 (review 8, S1): JSON string escapes in text that is not ONE JSON value ----------------------------
# A JSONL log, or a log line with a prefix (`time=... msg={...}`), is not decoded by json_container, so its
# escapes hid what they spell: `\/` (PHP's json_encode) turned `postgres://` into `postgres:\/\/`, and Go's
# encoding/json writes `&` and `=` as `\u0026` and `\u003d`, so a query parameter or a URL key no longer read as one.
# Every walker scans an UNESCAPED VIEW of such text as well (`\/` -> `/`, `\uXXXX` -> the character, except a
# quote, a backslash or a control character), and the mask maps a view match back onto the original text.
# rc11 (review 10, B2/B4): the view decodes EVERY string escape -- `\"`, `\'`, `\\`, `\n`, `\r`, `\t`, `\/` and
# `\uXXXX` -- and is taken again over its own result, up to VIEW_DEPTH levels, so a prefixed literal written inside
# JSON (`@\"...\"`, `r\"...\"`) and JSON encoded twice (a JSON string holding JSON text) are read as written. Each
# level maps back onto the original text.
_JSON_ESC = re.compile(r"\\(?:u([0-9A-Fa-f]{4})|([\"'\\/nrt]))")
_ESC_CHARS = {"n": "\n", "r": "\r", "t": "\t"}
VIEW_DEPTH = 3


def _unescape_once(text):
    out, starts, ends, pos = [], [], [], 0
    for m in _JSON_ESC.finditer(text):
        a, b = m.start(), m.end()
        if m.group(1):
            ch = chr(int(m.group(1), 16))
            if not (ch.isprintable() or ch in "\n\r\t"):
                continue
        else:
            ch = _ESC_CHARS.get(m.group(2), m.group(2))
        out.append(text[pos:a])
        starts.extend(range(pos, a))
        ends.extend(range(pos + 1, a + 1))
        out.append(ch)
        starts.append(a)
        ends.append(b)
        pos = b
    if pos == 0:
        return None
    out.append(text[pos:])
    starts.extend(range(pos, len(text)))
    ends.extend(range(pos + 1, len(text) + 1))
    return "".join(out), starts, ends


def unescaped_views(text):
    """Every unescaped view of `text`, shallowest first: a list of (view, starts, ends). view[i] came from
    text[starts[i]:ends[i]], so a view span (a, b) is the original span (starts[a], ends[b - 1]). Empty when
    `text` carries no string escape."""
    if not isinstance(text, str) or "\\" not in text:
        return []
    views = []
    cur, cstarts, cends = text, None, None
    for _ in range(VIEW_DEPTH):
        v = _unescape_once(cur)
        if v is None:
            break
        vtext, vs, ve = v
        if cstarts is not None:
            vs = [cstarts[i] for i in vs]
            ve = [cends[i - 1] for i in ve]
        views.append((vtext, vs, ve))
        if "\\" not in vtext:
            break
        cur, cstarts, cends = vtext, vs, ve
    return views


def unescaped_view(text):
    """The first (shallowest) unescaped view, or None (rc9's interface; the walkers read every level)."""
    views = unescaped_views(text)
    return views[0] if views else None


# ---- rc12: ONE canonical normalisation -------------------------------------------------------------------------------
# Ten reviews found the same claimed formats again and again in new CONTEXTS: nested and escaped JSON, CRLF and bare
# CR, escaped line breaks, double encoding. Each context used to be taught to every shape separately. From rc12 every
# walker (the hold, the image's leak check, the mask) reads a string through canonical_views() and nothing else: the
# text as written, plus every view of it that a context can hide a credential behind --
#   * line endings normalised: CRLF and a bare CR become LF;
#   * every string escape decoded (`\"`, `\'`, `\\`, `\n`, `\r`, `\t`, `\/`, `\uXXXX`), level after level, up to
#     VIEW_DEPTH (a JSON string holding JSON text, a log line holding a JSON payload), each level also with its line
#     endings normalised.
# Each view carries a map back to the original, so a match in any view masks the original text. A string that is
# itself a JSON object or array is ALSO parsed and walked as structure (json_container), by the same walkers.
_CR = re.compile(r"\r\n?")


def _eol_normalised(text):
    """(text with CRLF / CR -> LF, starts, ends) mapping each character back into `text`, or None when no CR."""
    if not isinstance(text, str) or "\r" not in text:
        return None
    out, starts, ends, pos = [], [], [], 0
    for m in _CR.finditer(text):
        a, b = m.start(), m.end()
        out.append(text[pos:a])
        starts.extend(range(pos, a))
        ends.extend(range(pos + 1, a + 1))
        out.append("\n")
        starts.append(a)
        ends.append(b)
        pos = b
    out.append(text[pos:])
    starts.extend(range(pos, len(text)))
    ends.extend(range(pos + 1, len(text) + 1))
    return "".join(out), starts, ends


# rc13 (review A, detection B1/B3): LINE DECORATIONS. Tool output wraps every line in something -- a docker build
# step (`Step 4/9 : `, BuildKit `#5 [3/6] `), a diff marker (`+`, `-`), `cat -n` or Read-tool numbering (`  12\t`,
# `  12→`), a blockquote (`> `) -- and often leaves trailing blanks. A shape anchored to the start or the end of a
# line (Dockerfile `ENV`, a PEM body line) missed all of them. One more view: each line with its decoration and its
# trailing blanks removed, mapped back like every other view.
# rc16 (agy review of rc15, #4): a diff marker is stripped even when the CONTENT starts with `+` or `-` (a base64 body
# line may start with `+`: `-+Zq9...`, `++Zq9...`; a removed PEM boundary is `------BEGIN`). It is left alone only
# where it is not a marker: a file header (`--- a/x`, `+++ b/x`, `---`) and a PEM boundary (`-----BEGIN`).
_DECOR = re.compile(r"(?m)^(?:[ \t]*\d+(?:\t|→)|>+[ \t]?|Step \d+/\d+ : |#\d+ \[[^\]\r\n]*\] |#\d+ "
                    r"|[+\-](?!(?:--|\+\+)(?:[ \t]|$)|-{4}(?:BEGIN|END)\b))")
_TRAIL = re.compile(r"[ \t]+(?=\n|\Z)")
# rc13 (review A, detection, non-blocking): HTML character references (`&quot;`, `&#34;`, `&#x27;`, `&amp;` ...).
_HTML_REF = re.compile(r"&(?:quot|apos|amp|lt|gt|#(?:[0-9]{1,6}|[xX][0-9A-Fa-f]{1,6}));")
_HTML_NAMED = {"quot": '"', "apos": "'", "amp": "&", "lt": "<", "gt": ">"}


def _mapped(text, edits):
    """Apply non-overlapping, sorted (a, b, replacement) edits to text, keeping the map back. None when no edit."""
    if not edits:
        return None
    out, starts, ends, pos = [], [], [], 0
    for a, b, rep in edits:
        if a < pos:
            continue
        out.append(text[pos:a])
        starts.extend(range(pos, a))
        ends.extend(range(pos + 1, a + 1))
        out.append(rep)
        starts.extend([a] * len(rep))
        ends.extend([b] * len(rep))
        pos = b
    out.append(text[pos:])
    starts.extend(range(pos, len(text)))
    ends.extend(range(pos + 1, len(text) + 1))
    return "".join(out), starts, ends


def _decor_stripped(text):
    """(text with each line's decoration and trailing blanks removed, starts, ends), or None when nothing changes.
    Expects LF line endings (it is applied to each LF view)."""
    if not isinstance(text, str):
        return None
    edits = []
    for m in _DECOR.finditer(text):
        if m.end() > m.start():
            # a second decoration right after the first (`  12→+ENV`, `> 3\t...`): strip it too
            e = m.end()
            m2 = _DECOR.match(text, e)
            if m2 and m2.end() > e and text.rfind("\n", 0, e) == text.rfind("\n", 0, m.start()):
                e = m2.end()
            edits.append((m.start(), e, ""))
    edits.extend((m.start(), m.end(), "") for m in _TRAIL.finditer(text))
    edits.sort()
    return _mapped(text, edits)


def _html_decoded(text):
    if not isinstance(text, str) or "&" not in text:
        return None
    edits = []
    for m in _HTML_REF.finditer(text):
        body = m.group(0)[1:-1]
        if body.startswith("#"):
            try:
                ch = chr(int(body[2:], 16) if body[1:2] in "xX" else int(body[1:]))
            except (ValueError, OverflowError):
                continue
            if not (ch.isprintable() or ch in "\n\t"):
                continue
        else:
            ch = _HTML_NAMED[body]
        edits.append((m.start(), m.end(), ch))
    return _mapped(text, edits)


# rc13 (review A, detection, non-blocking): percent-encoding (`%3D`, `%22`, `%0A` ...), as a form body or a URL
# carries a whole pasted file. Decoded only when the text holds at least two `%XX` escapes.
_PCT = re.compile(r"%([0-9A-Fa-f]{2})")


def _pct_decoded(text):
    if not isinstance(text, str) or text.count("%") < 2:
        return None
    edits = []
    for m in _PCT.finditer(text):
        ch = chr(int(m.group(1), 16))
        if ch.isprintable() or ch in "\n\r\t":
            edits.append((m.start(), m.end(), ch))
    if len(edits) < 2:
        return None
    return _mapped(text, edits)


def _compose(base, view):
    """A view of a view, mapped back to the base's original: base = (text, starts, ends) or None for identity."""
    vt, vs, ve = view
    if base is None:
        return view
    _, bs, be = base
    return vt, [bs[i] for i in vs], [be[j - 1] for j in ve]


def canonical_views(text):
    """Every view of `text` a walker must read besides the text itself (rc12): its line-ending-normalised form, and each
    unescaped level (unescaped_views) with and without normalised line endings. rc13 adds, for the text and each of
    those views, its line-decoration-stripped form (_decor_stripped) and its HTML-decoded form. A list of
    (view, starts, ends); view[i] came from text[starts[i]:ends[i]]. Empty when no view differs from the text."""
    if not isinstance(text, str):
        return []
    views = []
    eol = _eol_normalised(text)
    if eol is not None:
        views.append(eol)
    for vtext, vs, ve in unescaped_views(text):
        views.append((vtext, vs, ve))
        n = _eol_normalised(vtext)
        if n is not None:
            nt, ns, ne = n
            views.append((nt, [vs[i] for i in ns], [ve[j - 1] for j in ne]))
    # rc13: decorations and HTML references, over the text and every view above (LF-normalised ones carry the map)
    bases = [None] + list(views)
    for base in bases:
        btext = text if base is None else base[0]
        if base is None and eol is not None:
            continue          # the CR text's decorations are read through its LF view
        for dec in (_html_decoded, _pct_decoded):
            h = dec(btext)
            if h is not None:
                hv = _compose(base, h)
                views.append(hv)
                n = _eol_normalised(h[0])          # a decoded `%0D%0A` is a CRLF
                if n is not None:
                    hv = _compose(hv, n)
                    views.append(hv)
                d2 = _decor_stripped(hv[0])
                if d2 is not None:
                    views.append(_compose(hv, d2))
        d = _decor_stripped(btext)
        if d is not None:
            views.append(_compose(base, d))
    return views


# Order matters for the MASK: the most specific shapes claim their text first (rc7: every shape is decided
# against the original text, and a later shape never claims text an earlier one already claimed).
CREDENTIAL_SHAPES: list[tuple[str, re.Pattern, str | None, object]] = [
    ("PEM", PEM, None, None),
    ("PEM", B64PEM, None, b64pem_is_credential),          # rc8: base64 PEM private key
    ("SECRET", SECRET, None, secret_is_credential),
    ("SECRET", CUTSECRET, None, cutsecret_is_credential),  # rc11: a token cut off by a truncation
    ("SECRET", SLACKHOOK, None, None),                    # rc8: Slack webhook URL
    ("AUTHHEADER", AUTHHEADER, "cred", None),
    ("BEARER", BEARERCUT, "body", bearercut_is_credential),  # rc12: a Bearer token cut off by a truncation
    ("BEARER", BEARER, None, bearer_is_credential),   # rc9: prose `Bearer token/credential` is not one
    ("DBURL", DBURLCUT, "pw", dburlcut_is_credential),  # rc12: before DBURL -- a cut URL's whole authority
    ("DBURL", DBURL, "pw", _dburl_is_credential),
    ("JWT", JWT, None, None),
    ("KEYVALUE", PASSPHRASE, "val", passphrase_is_credential),
    ("KEYVALUE", AWSLABEL, "val", awslabel_is_credential),  # rc8: `Secret access key: ...`
    ("KEYVALUE", AZUREKEY, "val", azurekey_is_credential),  # rc10: Azure AccountKey= / SharedAccessKey=
    ("KEYVALUE", QUERYKEY, "val", querykey_is_credential),
    ("KEYVALUE", KEYVALUE, "val", keyvalue_is_credential),
    ("KEYVALUE", CLIFLAG, "val", cliflag_is_credential),
    ("KEYVALUE", DOCKERENV, "val", dockerenv_is_credential),
    ("KEYVALUE", CURLUSER, "val", curluser_is_credential),
    ("KEYVALUE", NETRC, "val", netrc_is_credential),
    ("KEYVALUE", XMLCRED, "val", xmlcred_is_credential),
    ("KEYVALUE", XMLOPEN, "val", xmlopen_is_credential),  # rc11: <password>value cut off before </password>
    ("KEYVALUE", PHPDEFINE, "val", phpdefine_is_credential),
    ("KEYVALUE", SQLPASS, "val", sqlpass_is_credential),
    ("KEYVALUE", SQLROLE, "val", sqlpass_is_credential),  # rc9: CREATE/ALTER ROLE|USER ... PASSWORD '...'
    ("KEYVALUE", SETPASS, "val", sqlpass_is_credential),  # rc9: MySQL SET PASSWORD ... = '...'
]

CREDENTIAL_KINDS = frozenset(k for k, _, _, _ in CREDENTIAL_SHAPES)


def qualifying_matches(rx: re.Pattern, pred, text: str):
    """Every match of `rx` in `text` that `pred` accepts (all of them when pred is None).

    rc7 (review 6): a REJECTED match must not swallow a credential inside its value. `http: password=X`
    matched as the pair (`http`, `password=X`); `http` is not a credential word, so the pair was rejected --
    and finditer had already consumed `password=X`. On a rejection the search resumes at the start of the
    rejected match's value group (`val`) when the pattern has one, so the inner pair is still read."""
    if pred is None:
        yield from rx.finditer(text)
        return
    has_val = "val" in rx.groupindex
    pos = 0
    n = len(text)
    while pos <= n:
        m = rx.search(text, pos)
        if m is None:
            return
        if pred(m):
            yield m
            pos = m.end() if m.end() > m.start() else m.start() + 1
        else:
            nxt = m.start("val") if has_val and m.start("val") >= 0 else m.end()
            pos = max(nxt, m.start() + 1)
