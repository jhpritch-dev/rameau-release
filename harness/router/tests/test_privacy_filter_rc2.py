# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc2 review fixes to the privacy filter's HOLD decision.

SF1  The five everyday code shapes the review measured as holds no longer hold, and for EACH
     kind touched a positive control proves real material of that kind still does -- a pattern
     loosened until it matches nothing would pass the false-positive half alone.
SF4  Shapes the scanner used to skip silently (non-dict message, dict content, dict tool-call
     arguments, nested tool_result) are now either scanned or held as SCAN_ERROR -- fail closed.
Both copies (harness/router and the image's services/router) must stay byte-identical.
"""
import pathlib

import pytest

import privacy_filter as pf

ROOT = pathlib.Path(__file__).resolve().parents[3]
HEX64 = "e3" * 32           # shape of a sha256 digest / a 64-hex key: indistinguishable bare
HEX48 = "a1" * 24


def kinds(text):
    return pf.private_kinds([{"role": "user", "content": text}])


# ---- SF1: the review's five false positives ------------------------------------------------------
@pytest.mark.parametrize("text", [
    "client(api_key=None),",
    "password=None);",
    "token = useToken()",
    'password=os.environ["PW"]',
    "key = self.api_key  # and secret: cfg.secret_value",
    "api_key: ${OPENAI_API_KEY}",
    "token: <your-token-here>",
    "git clone git@github.com:org/repo.git",
    "pip install pkg==10.2.3.4",  # rameau-scan: allow -- test fixture: a version string, not an address
    "requires lib>=10.0.1.2 and tool v10.1.2.3",  # rameau-scan: allow -- test fixture: version strings, not addresses
    "image@sha256:" + HEX64,
    "--hash=sha256:" + HEX64,
])
def test_everyday_code_does_not_hold(text):
    assert kinds(text) == [], (text, kinds(text))


# ---- SF1: positive controls, one or more per kind touched -----------------------------------------
@pytest.mark.parametrize("text,kind", [
    ("password = hunter2hunter2", "KEYVALUE"),
    ('token = "s3cr3tvalue"', "KEYVALUE"),
    ("api_key: " + "abcdef" + "123456", "KEYVALUE"),
    ("secret='" + "Tr0ub4dor" + "&3'", "KEYVALUE"),
    ("mail me at alice@zq7-fixture-mail.net", "EMAIL"),   # rc3: an RFC 2606 example domain no longer holds
    ("from git@zq7-fixture-mail.net about the bug", "EMAIL"),   # git@ that is NOT an scp remote
    ("the box at 192.168.7.20 is down", "PRIVIP"),             # rameau-scan: allow -- test fixture: the filter must detect this shape
    ("ssh 10.0.0.5", "PRIVIP"),                                # rameau-scan: allow -- test fixture: the filter must detect this shape
    ("peer 100.101.2.3 is up", "CGNAT"),                       # rameau-scan: allow -- test fixture: the filter must detect this shape
    ("the key is " + HEX64, "HEXSECRET"),                      # a bare 64-hex still holds
    ("key " + HEX48 + " end", "HEXSECRET"),
])
def test_real_material_still_holds(text, kind):
    assert kind in kinds(text), (text, kinds(text))


# ---- SF4: every readable shape is scanned ---------------------------------------------------------
def test_dict_content_is_scanned():
    assert pf.private_kinds([{"role": "user", "content": {"text": "at 10.0.0.5"}}]) == ["PRIVIP"]  # rameau-scan: allow -- test fixture: the filter must detect this shape


def test_dict_tool_call_arguments_are_scanned():
    msgs = [{"role": "assistant", "tool_calls": [{"function": {"name": "read",
                                                               "arguments": {"p": "/home/bob/x"}}}]}]  # rameau-scan: allow user-home-path -- test fixture: the filter must detect this shape
    assert pf.private_kinds(msgs) == ["NIXPATH"]


def test_nested_tool_result_content_is_scanned():
    msgs = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                          "content": [{"type": "text", "text": "C:\\Users\\bob\\a.txt"}]}]}]
    assert pf.private_kinds(msgs) == ["WINPATH"]


def test_name_and_other_string_fields_are_scanned():
    assert pf.private_kinds([{"role": "tool", "name": "x", "tool_call_id": "c", "content": "ok",
                              "extra": ["deep", {"deeper": "mail bob@zq7-fixture-mail.net"}]}]) == ["EMAIL"]


# ---- SF4: what cannot be read is HELD, not skipped -------------------------------------------------
@pytest.mark.parametrize("messages", [
    ["a bare string message"],
    [{"role": "user", "content": "fine"}, 42],
    [{"role": "user", "content": object()}],
    "not a list",
])
def test_unreadable_shapes_hold(messages):
    assert pf.private_kinds(messages) == ["SCAN_ERROR"]


def test_unreadable_shape_holds_through_egress_decision():
    assert pf.egress_decision(["x"], "ua:python-httpx", None) == "privacy:SCAN_ERROR"


def test_clean_ordinary_messages_still_pass():
    msgs = [{"role": "system", "content": "you are helpful"},
            {"role": "user", "content": [{"type": "text", "text": "What is 17 times 23?"}]},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function",
             "function": {"name": "calc", "arguments": "{\"a\": 17, \"b\": 23}"}}]}]
    assert pf.private_kinds(msgs) == []


# ---- the two copies ---------------------------------------------------------------------------------
def test_harness_and_image_copies_are_identical():
    a = (ROOT / "harness" / "router" / "privacy_filter.py").read_bytes()
    b = (ROOT / "services" / "router" / "privacy_filter.py").read_bytes()
    assert a == b
