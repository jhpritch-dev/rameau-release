# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc17): the two defects the narrow agy review of rc16 (e5eac1e) confirmed were only half fixed.

#3  rc16 read only an alphanumeric character glued after a closing bracket as part of the credential.
    `DB_PASSWORD=Winter(2026)_Qz9v...` (and `$`, `-`) was still read as code and left unmasked.
#6  `transport_guard._remember` overwrote `_resolved[name]` on each lookup, so a v4 lookup followed by a v6 lookup of a
    dual-stack name lost the v4 link and the deny list let the v4 address through on the denied port.

Each test of a defect fails on e5eac1e and passes on the fix; each has controls that pass on both.
"""
import os
import subprocess
import sys
import textwrap

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://rc17.invalid"

import egress_guard as eg
import privacy_filter as pf
import transport_guard as tg

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)


# ---------------------------------------------------------------------------------------------------------------
# #3 -- any word character glued after a closing bracket is the credential, not code
# ---------------------------------------------------------------------------------------------------------------
def _secret_line(value):
    return "DB_" + "PASS" + "WORD=" + value


def _kinds(text):
    return pf.credential_kinds([{"role": "user", "content": text}])


@pytest.mark.parametrize("value", [
    "Winter(2026)_Qz9vN2pLk9Rt4WmB",         # agy's input: an underscore glued to the closer
    "Winter(2026)$Qz9vN2pLk9Rt4WmB",
    "Winter(2026)-Qz9vN2pLk9Rt4WmB",
    "Summer[2027]_Rk4tYm8Zp2LcXw9",
    "Winter(2026)=Qz9vN2pLk9Rt4WmB",
    "Winter(2026)+Qz9vN2pLk9Rt4WmB",
])
def test_3_a_non_alphanumeric_glue_after_a_closer_is_held_and_masked(value):
    text = _secret_line(value)
    assert _kinds(text), "credential_kinds must not be empty"
    out = eg.sanitize_outbound(text, kinds=eg._SECRET_KINDS)[0]
    tail = value[max(value.rfind(")"), value.rfind("]")) + 1:]
    assert value not in out and tail not in out


@pytest.mark.parametrize("value", [
    "Winter(2026)Qz9vN2pLk9Rt4WmB",           # control: rc16's alphanumeric glue stays held
    "Pa(ss)w0rdZq7vN2pLk9",
    "Qz9vN2pLk9Rt4WmB",
])
def test_3_control_alphanumeric_glue_and_plain_values_stay_held(value):
    assert _kinds(_secret_line(value)), value


@pytest.mark.parametrize("value", [
    "getPassword()", "useToken(x)", "os.environ[\"PW\"]", "load(secret_file)",     # rc16's controls
    "getPassword().strip()", "cfg.get(key).value", "fetch(a), fetch(b)", "lookup(x);", "f(g(x))", "arr[0]:",
    "getPassword() # from the vault", "response.json()['access_token']", "make(x)(y)", "rows(db)[0]",
])
def test_3_control_a_call_followed_by_end_space_or_code_punctuation_is_code(value):
    assert not _kinds(_secret_line(value)), value


def test_3_known_miss_pinned_nothing_after_the_closer_is_still_read_as_code():
    """README / release notes: a bracketed unquoted value with NOTHING after the closing bracket reads as a call."""
    assert not _kinds(_secret_line("Winter(2026)"))


# ---------------------------------------------------------------------------------------------------------------
# #6 -- a name's addresses accumulate across lookups (union), bounded per name
# ---------------------------------------------------------------------------------------------------------------
V4 = "198.51.100.77"          # TEST-NET-2, never routed
V6 = "2001:db8::77"           # documentation prefix


def _info(*ips):
    return [(2 if ":" not in ip else 10, 1, 6, "", (ip, 0)) for ip in ips]


@pytest.fixture
def guard():
    saved = (tg._active_probe, tg._allow_provider, tg._deny_provider, dict(tg._resolved), set(tg._allowed_ips))
    tg.set_active_probe(lambda: True)
    tg.set_allow_provider(lambda: ["http://dockerhost.fleet.invalid:11434"])
    tg.set_deny_provider(lambda: ["http://dockerhost.fleet.invalid:80"])
    tg._resolved.clear()
    yield
    (tg._active_probe, tg._allow_provider, tg._deny_provider) = saved[:3]
    tg._resolved.clear()
    tg._resolved.update(saved[3])
    tg._allowed_ips.clear()
    tg._allowed_ips.update(saved[4])


@pytest.mark.outbound_exempt("rc17: asks the guard to judge planted names (no connection is made)")
def test_6_a_v4_lookup_then_a_v6_lookup_keeps_both_links(guard):
    name = "dockerhost.fleet.invalid"
    tg._remember(name, _info(V4))
    assert tg.denied(V4, 80)                                  # control: after the first lookup alone, passes on both
    tg._remember(name, _info(V6))
    assert tg.denied(V6, 80)                                  # control: the newest family, passes on both
    assert tg.denied(V4, 80)                                  # FAILS on e5eac1e: the second lookup overwrote the v4 link
    assert set(tg._resolved[name]) == {V4, V6}
    assert not tg.denied(V4, 11434) and not tg.denied(V6, 11434)    # control: the allowed port on both addresses
    assert not tg.denied("198.51.100.78", 80)                        # control: another address
    tg._allowed_ips.add(V4)                                          # what getaddrinfo does for an allowed name
    with pytest.raises(tg.OfflineNoOutbound):
        tg.check(V4, 80, "test")


def test_6_the_same_address_resolved_twice_is_one_entry(guard):
    tg._remember("a.fleet.invalid", _info(V4))
    tg._remember("a.fleet.invalid", _info(V4))
    assert tuple(tg._resolved["a.fleet.invalid"]) == (V4,)        # control: passes on both


def test_6_a_name_keeps_at_most_64_addresses_the_most_recent(guard):
    assert tg._RESOLVED_ADDR_MAX == 64
    addrs = ["198.51.100.%d" % i for i in range(1, 71)] + ["2001:db8::%x" % i for i in range(1, 6)]
    for a in addrs:                                            # one lookup per address
        tg._remember("big.fleet.invalid", _info(a))
    held = set(tg._resolved["big.fleet.invalid"])
    assert len(held) == 64                                     # FAILS on e5eac1e (keeps 1)
    assert set(addrs[-64:]) == held                            # the 64 most recent
    assert addrs[0] not in held and addrs[-1] in held
    # a single lookup that returns more than 64 keeps the last 64 of what it returned
    tg._remember("wide.fleet.invalid", _info(*["198.51.100.%d" % i for i in range(1, 101)]))
    assert len(tg._resolved["wide.fleet.invalid"]) == 64


def test_6_a_re_seen_address_is_refreshed_not_dropped_first(guard):
    n = "refresh.fleet.invalid"
    first = "198.51.100.1"
    tg._remember(n, _info(first))
    for i in range(2, 65):                                     # 63 more: the set holds 64
        tg._remember(n, _info("198.51.100.%d" % i))
    tg._remember(n, _info(first))                              # re-seen: now the most recent
    tg._remember(n, _info("198.51.100.200"))                   # one more: the oldest must go, not `first`
    held = set(tg._resolved[n])
    assert first in held and "198.51.100.2" not in held and len(held) == 64


def test_6_control_eviction_across_names_still_recency_ordered(guard, monkeypatch):
    monkeypatch.setattr(tg, "_RESOLVED_MAX", 4)               # rc16's rule, unchanged; passes on both
    for i in range(4):
        tg._remember("n%d.fleet.invalid" % i, _info("198.51.100.%d" % (10 + i)))
    tg._remember("n0.fleet.invalid", _info("198.51.100.10"))
    tg._remember("n4.fleet.invalid", _info("198.51.100.14"))
    assert "n0.fleet.invalid" in tg._resolved and "n1.fleet.invalid" not in tg._resolved and len(tg._resolved) == 4


_PROBE = textwrap.dedent('''
    import os, sys, socket
    sys.path.insert(0, sys.argv[1])
    for k in list(os.environ):
        if k.startswith("RAMEAU_") and k.endswith("_URL"):
            os.environ[k] = "http://probe.invalid"
    os.environ.pop("BIFROST_TRANSPORT_GUARD_RECORD", None)
    os.environ["BIFROST_TRANSPORT_GUARD_FORCE"] = "1"
    REACHED = []
    V4, V6 = "198.51.100.77", "2001:db8::77"
    def fake_gai(host, port, family=0, *a, **k):
        if family == socket.AF_INET6:
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (V6, 0, 0, 0))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (V4, 0))]
    def fake_connect(self, address):
        REACHED.append(address)
        raise ConnectionError("fenced")
    socket.getaddrinfo = fake_gai
    socket.socket.connect = fake_connect
    import transport_guard as tg
    tg.set_allow_provider(lambda: ["http://dockerhost.fleet.invalid:11434"])
    tg.set_deny_provider(lambda: ["http://dockerhost.fleet.invalid:80"])
    tg.install()
    def attempt(label, fn):
        n = len(REACHED)
        try:
            fn()
        except Exception:
            pass
        print("%s reached=%s" % (label, len(REACHED) > n))
    socket.getaddrinfo("dockerhost.fleet.invalid", 11434, socket.AF_INET)
    socket.getaddrinfo("dockerhost.fleet.invalid", 11434, socket.AF_INET6)
    attempt("v4_80", lambda: socket.create_connection((V4, 80)))
    attempt("v6_80", lambda: socket.create_connection((V6, 80)))
    attempt("v4_allowed_port", lambda: socket.create_connection((V4, 11434)))
''')


@pytest.mark.outbound_exempt("rc17: a subprocess with a fenced socket and a fake resolver; nothing leaves it")
def test_6_end_to_end_v4_then_v6_lookup_behind_a_socket_fence(tmp_path):
    script = tmp_path / "probe6b.py"
    script.write_text(_PROBE, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("BIFROST_TRANSPORT_GUARD")}
    r = subprocess.run([sys.executable, "-I", "-B", str(script), ROUTER], capture_output=True, text=True,
                       timeout=60, env=env)
    got = dict(line.split(" reached=") for line in r.stdout.splitlines() if " reached=" in line)
    assert got == {"v4_80": "False",                  # reached the fence on e5eac1e (agy's probe)
                   "v6_80": "False",
                   "v4_allowed_port": "True"}, (got, r.stderr[-500:])      # CONTROL: the configured service stays reachable


# ---------------------------------------------------------------------------------------------------------------
# #6 (Opus review of rc17) -- a deny-listed name is never capped and never evicted
# ---------------------------------------------------------------------------------------------------------------
DENY = "dockerhost.fleet.invalid"


def test_6_a_deny_listed_name_keeps_its_first_address_past_the_per_name_cap(guard):
    tg._remember(DENY, _info(V4))
    for i in range(1, 71):
        tg._remember(DENY, _info("2001:db8::%x" % (0x100 + i)))
    held = set(tg._resolved[DENY])
    assert V4 in held and len(held) == 71                      # FAILS on the capped rc17 tree
    assert tg.denied(V4, 80)


def test_6_a_deny_listed_name_survives_more_than_the_table_of_other_names(guard):
    tg._remember(DENY, _info(V4))
    for i in range(1030):
        tg._remember("other%d.fleet.invalid" % i, _info("203.0.113.%d" % (i % 250 + 1)))
    assert DENY in tg._resolved                                # FAILS on the oldest-first eviction
    assert tg.denied(V4, 80)
    assert len(tg._resolved) <= tg._RESOLVED_MAX + 1


def test_6_control_a_non_deny_name_still_caps_and_evicts(guard, monkeypatch):
    monkeypatch.setattr(tg, "_RESOLVED_MAX", 4)                # passes on both
    for i in range(6):
        tg._remember("n%d.fleet.invalid" % i, _info("198.51.100.%d" % (10 + i)))
    assert "n0.fleet.invalid" not in tg._resolved and "n5.fleet.invalid" in tg._resolved
    assert len(tg._resolved) == 4
    for i in range(70):
        tg._remember("n5.fleet.invalid", _info("203.0.113.%d" % (i + 1)))
    assert len(tg._resolved["n5.fleet.invalid"]) == 64


def test_6_control_a_failing_deny_provider_protects_nothing_extra(guard, monkeypatch):
    def broken():
        raise RuntimeError("provider down")
    tg.set_deny_provider(broken)
    for i in range(70):
        tg._remember(DENY, _info("198.51.100.%d" % (i + 1)))
    assert len(tg._resolved[DENY]) == 64                       # treated as not deny-listed: capped as before


# ---------------------------------------------------------------------------------------------------------------
# #3 (Opus review of rc17) -- the documented known misses of the closer rule, pinned so docs and code cannot drift
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["Winter(2026)(x)", "Pw(1)[ab]"])
def test_3_known_miss_pinned_a_closer_followed_by_an_opener_is_read_as_code(value):
    """README / release notes "Known misses": `)(` and `)[` read as a chained call or subscript, so such a value stays unmasked."""
    assert not _kinds(_secret_line(value))
