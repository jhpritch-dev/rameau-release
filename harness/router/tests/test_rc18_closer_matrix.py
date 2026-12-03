# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc18): the whole CLASS of "what follows a closing bracket", decided cell by cell.

The narrow agy review of rc17 (6489d8b) confirmed `DB_PASSWORD=Winter(2026).Qz9vN2pLk9Rt4WmB` (and the `,` `;` `:`
variants) was read as code: `_CODE_AFTER_CLOSER` let `. , ; : ( [` after a closing bracket read as code whatever
followed. rc16 had fixed the alphanumeric glue and rc17 the `_ $ - = +` glue; each pass found one more character of the
same family. rc18 decides every cell of the matrix (README, Known misses) and this file pins it:

  after a closer `)` / `]` (`}` never reads as code: `_NOT_CODE_CHARS`)
    end or whitespace         CODE         the value ends at the bracket (known miss: a password that ends there)
    `(` `[`                   CODE         a chained call or subscript, unless its contents hold a credential-shaped run
    `.` + a member name       CODE         snake_case, camelCase or PascalCase of at most 4 words (known miss: a
                                           password whose tail is such a word)
    `,` `;` `:`               CODE only at the end or before whitespace; glued to anything it is the credential
    `?`                       CODE before the end, whitespace, `;` or `.` (Rust's `?`, `?.`); glued to anything else it is the credential
    every other printable character, or a `.` with no member name    CREDENTIAL

Every CREDENTIAL cell must be held and masked, every CODE cell must not. The inputs are synthetic.
"""
import os
import string

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://rc18.invalid"

import egress_guard as eg
import privacy_filter as pf

T = "Qz9vN2pLk9Rt4WmB"                       # a credential-shaped tail: long, mixed case plus digits
CLOSERS = ["Winter(2026)", "Summer[2027]"]    # the two closers a call or a subscript ends with


def _line(value):
    return "DB_" + "PASS" + "WORD=" + value


def _kinds(value):
    return pf.credential_kinds([{"role": "user", "content": _line(value)}])


def _masked(value, suffix):
    out = eg.sanitize_outbound(_line(value), kinds=eg._SECRET_KINDS)[0]
    return suffix not in out


def _assert_credential(value, suffix):
    assert _kinds(value), "held: credential_kinds is empty for %r" % (value,)
    assert _masked(value, suffix), "masked: %r still carries its tail" % (value,)


def _assert_code(value):
    assert not _kinds(value), "read as a credential, want code: %r" % (value,)


# ---- the matrix ---------------------------------------------------------------------------------------------
# (suffix after the closer, decision). `T` is the credential-shaped tail; `x` stands for a short code tail.
CREDENTIAL_SUFFIXES = (
    # a printable character glued to a credential-shaped tail: every one of the 94
    [c + T for c in string.printable[:94] if c not in "(["]
    # the four agy named, spelled out
    + [".Qz9vN2pLk9Rt4WmB", ",Qz9vN2pLk9Rt4WmB", ";Qz9vN2pLk9Rt4WmB", ":Qz9vN2pLk9Rt4WmB"]
    # a `.` `,` `;` `:` followed by ANY other character and the tail: no second character reads as code
    + [p + c + T for p in ".,;:?" for c in string.printable[:94] if c != " "]
    # tail shapes after `.`
    + [".sha256(x)", ".2026", ".5", ".\"x\"", ".'x'", ".abc123", ".qzVnPlKrTwMb", ".QzvNpLkRtWmB", "..x", ".strip().%s" % T,
       ".strip()?%s" % T, ".strip()?.%s" % T, "?;%s" % T, ".strip()%s" % T, ".strip()_%s" % T, ".strip().5", ".(%s)" % T, ".[x]"]
    # tail shapes after `, ; :` glued to something
    + ["%s%s" % (p, tail) for p in ",;:" for tail in ("strip", "summer", "a.b.c", "\"x\"", "'x'", "5", "2026", "x.json",
                                                        "strip()", "Summer")]
    # a chained bracket whose contents are credential-shaped
    + ["(%s)" % T, "[%s]" % T, "(%s" % T, "['%s']" % T, "(\"%s\")" % T, "(summer1)", "(x)(%s)" % T]
)

CODE_SUFFIXES = (
    # the value ends at the closer, or whitespace follows it
    ["", " ", " tail", "  x", "\t"]
    # a member name after `.`, alone or chained, with or without a call
    + [".strip()", ".json", ".value", ".a.b.c", ".strip().json", ".ToString()", ".getBytes()", ".toUpperCase()",
       ".encodeToString(x)", ".get(key).value", ".split(',')[0]", ".items()"]
    # `, ; :` before whitespace or at the end
    + [", x", "; x", ": x", ", fetch(b)", ",", ";", ":"]
    # Rust's `?` and `?.`, a constant name, a call chained after a constant argument
    + ["?", "?;", "? ", "?.value", ".await?", ".await?;", ".expect(\"API_KEY not set\")", ".MAX_VALUE", ".get(API_KEY)",
       ".unwrap().strip()?;"]
    # a chained call or subscript with short or word-like contents
    + ["(x)", "(y)", "[0]", "[ab]", "(db)[0]", "(x)(y)", "[0][1]", "(a, b)", "(30000)", "['access_token']", "(key=None)"]
)


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("suffix", CREDENTIAL_SUFFIXES)
def test_every_credential_cell_is_held_and_masked(closer, suffix):
    _assert_credential(closer + suffix, suffix)


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("suffix", CODE_SUFFIXES)
def test_every_code_cell_is_not_a_credential(closer, suffix):
    # `Winter(2026)` alone is a known miss, pinned below; every cell here is a value that ends or chains as code
    _assert_code(closer + suffix)


def test_a_closing_brace_is_never_code():
    for suffix in ("", ".strip()", ",", " x", "." + T, "_" + T):
        assert _kinds("Winter{2026}" + suffix), suffix


def test_the_matrix_has_no_overlap_and_is_not_vacuous():
    assert not set(CREDENTIAL_SUFFIXES) & set(CODE_SUFFIXES)
    assert len(CREDENTIAL_SUFFIXES) > 500 and len(CODE_SUFFIXES) > 30


# ---- agy's own four inputs (FAIL on 6489d8b) ------------------------------------------------------------------
@pytest.mark.parametrize("value", [
    "Winter(2026).Qz9vN2pLk9Rt4WmB",
    "Winter(2026),Qz9vN2pLk9Rt4WmB",
    "Winter(2026);Qz9vN2pLk9Rt4WmB",
    "Winter(2026):Qz9vN2pLk9Rt4WmB",
])
def test_agys_four_inputs_are_held_and_masked(value):
    _assert_credential(value, value.split(")")[-1])


# ---- controls: real code stays code (pass on 6489d8b and on this tree) ------------------------------------------
@pytest.mark.parametrize("value", [
    "response.json()['access_token']",            # test_rc10
    "getPassword().strip()", "f(x).strip()", "foo(a), bar", "lookup(x);", "cfg.get(key).value", "fetch(a), fetch(b)",
    "f(g(x))", "arr[0]:", "make(x)(y)", "rows(db)[0]", "os.environ[\"PW\"].strip()", "getPassword() # from the vault",
    "load(secret_file)", "useToken(x)", "getPassword()",
    "vault.read('kv/app').await?;", "std::env::var(\"API_KEY\").expect(\"API_KEY not set\");",       # test_rc7 / rc8 / rc9
])
def test_control_code_stays_code(value):
    _assert_code(value)


# ---- known misses, pinned (README, Known misses) ----------------------------------------------------------------
@pytest.mark.parametrize("value", [
    "Winter(2026)",                # the value ends at the closer (rc16)
    "Winter(2026).",               # ... or only a `. , ; :` terminator follows (the value group stops before it)
    "Winter(2026),",
    "Winter(2026) x",
    "Winter(2026)(x)",             # a chained call or subscript with short or word-like contents (rc17)
    "Pw(1)[ab]",
    "Winter(2026).summer",         # a letters-only member name of at most 4 words after `.` (rc18)
    "Winter(2026).Summer",
    "Winter(2026).strip()",
    "Winter(2026).getValue",
])
def test_known_miss_pinned_these_read_as_code_and_stay_unmasked(value):
    assert not _kinds(value), value
