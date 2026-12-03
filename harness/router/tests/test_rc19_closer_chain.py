# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc19): what follows a CHAINED bracket, and the end cells named as a known-miss class.

The narrow agy review of rc18 (c1ee998) confirmed two findings:

  F1  `_closer_tail_is_code` returned "code" on a chained `(` / `[` without deciding what follows that bracket's own
      closer, and an UNCLOSED chained bracket read as code. `DB_PASSWORD=Winter(2026)(>)Qz9vN2pLk9Rt4WmB` (and `[>]`,
      `(<)...>`, `(a<b)...>`, `Winter(2026)(x`) went out. rc19: a chained bracket must CLOSE in the value, and what
      follows its closer is decided by the same rows, in a loop to the end.
  F2  the README sentence "A, B and C are the only cells left as code" was contradicted by its own table: the end cells
      `?` `?;` `?.` `;` `:` `,` `.` were code with no class naming them, and `?.summer` (masked at 6489d8b) became code.
      rc19 decides `?.` + member exactly like `.` + member (code, known miss C) -- the Rust and optional-chaining controls
      of test_rc18 (`?.value`) stay code -- and names the end cells in known miss A.
  F3  the README had no row for a `?` glued to a credential (held and masked since rc18).

Every CREDENTIAL cell must be held and masked; every CODE cell must not. The inputs are synthetic.
"""
import os
import string

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://rc19.invalid"

import egress_guard as eg
import privacy_filter as pf

T = "Qz9vN2pLk9Rt4WmB"                       # a credential-shaped tail: long, mixed case plus digits
CLOSERS = ["Winter(2026)", "Summer[2027]"]


def _line(value):
    return "DB_" + "PASS" + "WORD=" + value


def _kinds(value):
    return pf.credential_kinds([{"role": "user", "content": _line(value)}])


def _masked(value, secret):
    out = eg.sanitize_outbound(_line(value), kinds=eg._SECRET_KINDS)[0]
    return secret not in out


def _assert_credential(value, secret=T):
    assert _kinds(value), "held: credential_kinds is empty for %r" % (value,)
    assert _masked(value, secret), "masked: %r still carries its tail" % (value,)


def _assert_code(value):
    assert not _kinds(value), "read as a credential, want code: %r" % (value,)


# ---- F1: agy's five inputs (FAIL on c1ee998) ---------------------------------------------------------------------
@pytest.mark.parametrize("value", [
    "Winter(2026)(>)" + T,
    "Winter(2026)[>]" + T,
    "Winter(2026)(<)" + T + ">",
    "Winter(2026)(a<b)" + T + ">",
])
def test_f1_agys_inputs_are_held_and_masked(value):
    _assert_credential(value)


def test_f1_an_unclosed_chained_bracket_is_a_credential():
    assert _kinds("Winter(2026)(x")


# ---- F1: bracket variants ------------------------------------------------------------------------------------------
# a chained bracket (any mix of `(` and `[`, depth 1 to 3) followed by something that is not code: the credential
CHAINS = ["(x)", "[x]", "(>)", "[>]", "(<)", "[<]", "(a<b)", "[a<b]", "(x)(y)", "[x][y]", "(x)[y]", "[x](y)",
          "(x)(y)(z)", "[x][y][z]", "(x)[y](z)", "[x](y)[z]", "(>)(>)", "[>](>)[>]", "(f(x))", "[a[0]]"]
AFTER_CHAIN_CREDENTIAL = ["." + T, "," + T, ";" + T, ":" + T, "_" + T, "?" + T, "?." + T, "-" + T, "=" + T, T,
                          ".5", ".\"x\"", ".sha256(x)", "?;" + T]


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("chain", CHAINS)
@pytest.mark.parametrize("after", AFTER_CHAIN_CREDENTIAL)
def test_what_follows_a_chained_closer_is_decided_like_a_first_closer(closer, chain, after):
    value = closer + chain + after
    assert _kinds(value), value
    if T in after:
        assert _masked(value, T), value


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("chain", [c for c in CHAINS if "<" not in c and ">" not in c] + ["(a, b)"])
@pytest.mark.parametrize("after", ["", " ", " tail", ".strip()", ".json", ".a.b.c", ", x", "; x", ": x", "?", "?;", "?.value",
                                   ".await?;", "(y)", "[0]", ".get(k)[0].value"])
def test_a_closed_chain_that_continues_as_code_is_code(closer, chain, after):
    _assert_code(closer + chain + after)


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("unclosed", ["(x", "[x", "(x)(y", "(x)[y", "[x](y", "(x)(y(z)", "(x(", "(x)(y)(z", "(x]", "[x)",
                                      "(x)(y]", "(%s" % T])
def test_an_unclosed_or_mismatched_chained_bracket_is_a_credential(closer, unclosed):
    assert _kinds(closer + unclosed), unclosed


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("chain", ["(%s)" % T, "[%s]" % T, "(x)(%s)" % T, "[x][%s]" % T, "(x)[y](%s)" % T, "(summer1)", "(x)(summer1)"])
def test_the_six_character_run_check_on_the_contents_is_kept(closer, chain):
    assert _kinds(closer + chain), chain


# ---- F2: `?.` follows exactly the `.` rule ------------------------------------------------------------------------
@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("tail", ["?.1", "?.2026", "?.\"x\"", "?.sha256(x)", "?.qzVnPlKrTwMb", "?.." + "x", "?.(x)", "?.[x]",
                                  "?." + T, "?.abc123"])
def test_question_dot_then_anything_but_a_member_name_is_the_credential(closer, tail):
    assert _kinds(closer + tail), tail


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("tail", ["?.value", ".value", "?.strip()", "?.a.b.c", "?.json?;", "?.ToString()", "?.MAX_VALUE", "?.getBytes()"])
def test_question_dot_member_is_code_like_dot_member(closer, tail):
    _assert_code(closer + tail)


# ---- F3: a `?` glued to a credential is held and masked ------------------------------------------------------------
@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("tail", ["?" + T, "?;" + T, "?." + T, "??" + T, "?abc", "?5", "?x" + T, "?;;" + T, "?,x", "?:x"])
def test_f3_a_question_mark_glued_to_a_credential_is_held_and_masked(closer, tail):
    value = closer + tail
    assert _kinds(value), value
    if T in tail:
        assert _masked(value, T), value


# ---- known misses, pinned (README, Known misses) ------------------------------------------------------------------
END_PUNCT = ["", ".", ",", ";", ":", "?", "?;", "?.", "?,", "?:", ".,", ".;", ";;", ",,", "..", "!", "?!", "_", "-", "~", "'", "\"",
             "(", "[", ")", "]", "}", "{", "<", ">", "=", "+", "/", "\\", "@", "#", "$", "%", "^", "&", "*", "|", "`"]


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("end", END_PUNCT)
def test_known_miss_a_a_password_that_ends_at_its_bracket_then_punctuation_only(closer, end):
    assert not _kinds(closer + end), repr(closer + end)


@pytest.mark.parametrize("closer", CLOSERS)
@pytest.mark.parametrize("ch", string.punctuation)
def test_known_miss_a_covers_every_ascii_punctuation_character_after_the_closer(closer, ch):
    assert not _kinds(closer + ch), repr(closer + ch)


@pytest.mark.parametrize("value", ["Winter(2026)(x)", "Pw(1)[ab]", "Winter(2026)(x)(y)", "Winter(2026)[x](y)", "Winter(2026)(x)!",
                                   "Winter(2026)(x)?;", "Winter(2026)(x),", "Winter(2026)(x) tail"])
def test_known_miss_b_a_closed_chained_bracket_with_short_contents(value):
    assert not _kinds(value), value


@pytest.mark.parametrize("value", ["Winter(2026).summer", "Winter(2026).Summer", "Winter(2026).getValue", "Winter(2026).strip()",
                                   "Winter(2026)?.summer", "Winter(2026)?.Summer", "Winter(2026)?.fooBar", "Winter(2026)?.value"])
def test_known_miss_c_a_member_name_after_dot_or_question_dot(value):
    assert not _kinds(value), value


# ---- controls: real code stays code (pass on c1ee998 and on this tree) -----------------------------------------------
@pytest.mark.parametrize("value", [
    "response.json()['access_token']", "getPassword().strip()", "f(x).strip()", "foo(a), bar", "lookup(x);", "cfg.get(key).value",
    "fetch(a), fetch(b)", "f(g(x))", "arr[0]:", "make(x)(y)", "rows(db)[0]", "os.environ[\"PW\"].strip()",
    "getPassword() # from the vault", "load(secret_file)", "useToken(x)", "getPassword()",
    "vault.read('kv/app').await?;", "std::env::var(\"API_KEY\").expect(\"API_KEY not set\");", "vault.read(k).await?;",
    "make(a)(b, c)", "rows(db)[idx](y)", "cfg.get(a)[0].value",
])
def test_control_code_stays_code(value):
    _assert_code(value)
