# SPDX-License-Identifier: Apache-2.0
"""v1.2: the ai-review scrubber covers env-var keys, JSON keys, bare `token`, values holding
# ; , punctuation, short values, Basic auth headers and upper-case internal host names, and a
value is only kept as code when it really is code or a whole placeholder.

The scrubber is loaded from the script source (its _SCRUB table and _scrub function) so the
tests run it directly. Inputs are assembled at run time: this file holds no literal of a
credential, a real host or a private address. Each defect case has a CONTROL that must pass
through unchanged.
"""
import pathlib
import re

import pytest

SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[1] / ".github" / "scripts" / "ai_review.py"
_SRC = SCRIPT_PATH.read_text(encoding="utf-8")
_ns = {"re": re}
exec(compile(_SRC[_SRC.index("_ASSIGNED = ") if "_ASSIGNED = " in _SRC else _SRC.index("_SCRUB = ["):
                  _SRC.index("_SCRUB_ON =")], "ai_review_scrub", "exec"), _ns)
scrub = _ns["_scrub"]


def _clean(line):
    return scrub("+" + line + "\n")[0]


# Secret-shaped values, built from parts.
V1 = "Zq81k" + "Lm29v" + "Xr04"
V2 = "S3cret" + "Value" + "99"
V3 = "Ab" + "#cd" + "efgh12"
V4 = "Abc" + ";def" + "ghij9"
V5 = "Pw" + "12" + "!"
V6 = "Win" + "ter(" + "2026)"
V7 = "example" + "Pass" + "9zQ4k"
V8 = "x" + "Y,z" + "9Qw"
B64 = "dXNlcjpw" + "YXNzd29y" + "ZDEyMw=="


def _k(*parts):
    return "".join(parts)


DEFECTS = [
    ("env DB_PASSWORD", _k("DB_", "PASSWORD", "=", V1), V1),
    ("env SERVICE_API_KEY", _k("SERVICE_", "API_KEY", "=", V1), V1),
    ("env AZURE_CLIENT_SECRET", _k("AZURE_CLIENT_", "SECRET", ': "', V1, '"'), V1),
    ("json password", _k('{"pass', 'word": "', V2, '"}'), V2),
    ("json api_key", _k('{"api', '_key": "', V2, '"}'), V2),
    ("bare token", _k("tok", "en", ' = "', V1, '"'), V1),
    ("hash in value", _k("pass", "word", ' = "', V3, '"'), "cdefgh12"),
    ("semicolon in value", _k("pass", "word", '="', V4, '"'), "defghij9"),
    ("comma in quoted value", _k("pass", "word", ' = "', V8, '"'), "Y,z9Qw"),
    ("short value", _k("pass", "word", ' = "', V5, '"'), V5),
    ("call-looking value", _k("pass", "word", ' = "', V6, '"'), V6),
    ("example-prefixed value", _k("api_", "key", ' = "', V7, '"'), V7),
    ("single quoted", _k("sec", "ret", " = '", V1, "'"), V1),
    ("basic auth header", "Authorization: Basic " + B64, B64),
    ("basic auth header json", _k('"Authoriz', 'ation": "Basic ', B64, '"'), B64),
]


@pytest.mark.parametrize("name,line,secret", DEFECTS, ids=[d[0] for d in DEFECTS])
def test_credential_shape_is_redacted(name, line, secret):
    out = _clean(line)
    assert secret not in out, "still present: " + name
    assert "<REDACTED:" in out


def test_quoted_value_is_replaced_whole_and_quotes_survive():
    out = _clean(_k("pass", "word", ' = "', V3, '"'))
    assert out.strip() == '+' + _k("pass", "word", ' = "<REDACTED:assigned-secret>"')


@pytest.mark.parametrize("host", ["Box1." + "Lo" + "cal", "BOX2." + "LO" + "CAL", "nas." + "Home" + ".Arpa"])
def test_internal_host_is_redacted_whatever_the_case(host):
    out = _clean("curl http://%s:8080/x" % host)
    assert host not in out
    assert "<REDACTED:internal-host>" in out


# ---- controls: these pass through unchanged -----------------------------------------------------

CONTROLS = [
    "password_field = form.password",
    "token = get_token()",
    "token = os.environ[NAME]",
    "api_key = settings.api_key",
    "password = " + "<your-" + "password>",
    "token = ${" + "TOKEN}",
    "api_key = " + "change" + "me",
    "secret = " + "exam" + "ple",
    "max_tokens = 4096",
    "token_count = 12",
    "if password == other:",
    "from settings" + ".local import X",
    "value = compute(a, b)  # plain code",
    "name = 'Alice'",
]


@pytest.mark.parametrize("line", CONTROLS)
def test_control_legitimate_code_is_not_redacted(line):
    assert _clean(line).strip() == "+" + line


def test_control_whole_placeholder_still_kept_but_lookalike_is_not():
    assert "<REDACTED" not in _clean("api_key = " + "<" + "key>")
    assert "<REDACTED" in _clean(_k("api_", "key", " = ", V7))
