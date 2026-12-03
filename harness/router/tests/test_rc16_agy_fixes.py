# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc16): the three defects the agy review of rc15 (a6e6ef2) confirmed.

#3  an unquoted credential whose value holds brackets and goes on after the closing bracket
    (`DB_PASSWORD=Winter(2026)<rest>`) was read as a call and left unmasked.
#4  a diff marker placed before another `+` / `-` (a removed or added line whose content starts with a base64 `+`)
    was not stripped, so a truncated PEM key body leaked.
#6  `transport_guard.denied()` was bypassed by a service-name port (`"http"`) and by an address the deny-listed
    host had resolved to. Both reached the socket at :80.

Each test fails on a6e6ef2 and passes on the fix; each has a control that passes on both.
"""
import os
import subprocess
import sys
import textwrap

import pytest

for _k in list(os.environ):
    if _k.startswith("RAMEAU_") and _k.endswith("_URL"):
        os.environ[_k] = "http://rc16.invalid"

import egress_guard as eg
import egress_shapes as es
import privacy_filter as pf
import transport_guard as tg

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)

_KEY = "PRIV" + "ATE KEY"
_BODY1 = "9vN2pLk9Rt4WmB8xYz1234567890ABCDEFGHIJKLMNOPQRST"
_BODY2 = "Qwertyuiopasdfghjklzxcvbnm1234567890ABCD"
_BODY3 = "Zx8cVb7nMa6sDf5gHj4kLq3wEr2tYu1iOp0AsDfG"


# ---------------------------------------------------------------------------------------------------------------
# #3 -- brackets inside an unquoted credential value
# ---------------------------------------------------------------------------------------------------------------
def _secret_line(value):
    return "DB_" + "PASS" + "WORD=" + value


def _kinds(text):
    return pf.credential_kinds([{"role": "user", "content": text}])


@pytest.mark.parametrize("value", ["Winter(2026)Qz9vN2pLk9Rt4WmB", "Summer[2027]Rk4tYm8Zp2LcXw9", "Pa(ss)w0rdZq7vN2pLk9"])
def test_3_bracketed_credential_with_a_tail_is_held_and_masked(value):
    text = _secret_line(value)
    assert _kinds(text), "credential_kinds must not be empty"
    out = eg.sanitize_outbound(text, kinds=eg._SECRET_KINDS)[0]
    assert value not in out and value.split(")")[-1].split("]")[-1] not in out


@pytest.mark.parametrize("value", ["getPassword()", "useToken(x)", "os.environ[\"PW\"]", "load(secret_file)"])
def test_3_control_a_call_is_still_code(value):
    assert not _kinds(_secret_line(value)), value          # passes before and after: the FP guard is unchanged


def test_3_control_plain_value_still_masked():
    value = "Qz9vN2pLk9Rt4WmB"
    assert _kinds(_secret_line(value))
    assert value not in eg.sanitize_outbound(_secret_line(value), kinds=eg._SECRET_KINDS)[0]


def test_rc16_known_miss_pinned():
    """README / release notes: a bracketed unquoted value with NOTHING after the closing bracket reads as a call."""
    assert not _kinds(_secret_line("Winter(2026)"))


# ---------------------------------------------------------------------------------------------------------------
# #4 -- a diff marker before another +/- must still be stripped
# ---------------------------------------------------------------------------------------------------------------
def _masked(text):
    return eg.sanitize_outbound(text, kinds=eg._SECRET_KINDS)[0]


def test_4_removed_lines_before_added_lines_do_not_leak_a_pem_body():
    # agy's input: a 6-dash removed header, a removed body line whose content starts with '+', another removed line
    p = "------BEGIN RSA " + _KEY + "-----\n-+" + _BODY1 + "\n-" + _BODY2
    out = _masked(p)
    assert _BODY1 not in out and _BODY2 not in out


def test_4_a_removed_then_added_run_does_not_leak():
    p = ("--- a/id_rsa\n+++ b/id_rsa\n@@ -1,4 +1,4 @@\n ----BEGIN RSA " + _KEY + "-----\n"
         "-+" + _BODY1 + "\n-" + _BODY2 + "\n++" + _BODY3 + "\n+" + _BODY2[::-1])
    p = p.replace(" ----BEGIN", " -----BEGIN")
    out = _masked(p)
    for b in (_BODY1, _BODY2, _BODY3, _BODY2[::-1]):
        assert b not in out, b


def test_4_control_ordinary_added_lines_and_plain_pem():
    hdr = "-----BEGIN RSA " + _KEY + "-----\n"
    assert _BODY1 not in _masked(hdr + "+" + _BODY1 + "\n+" + _BODY2)       # passes before and after
    assert _BODY1 not in _masked(hdr + _BODY1 + "\n" + _BODY2)


def test_4_control_file_headers_and_pem_boundaries_are_not_decoration():
    assert es._decor_stripped("--- a/x\n+++ b/x\n") is None
    assert es._decor_stripped("-----BEGIN RSA " + _KEY + "-----\n") is None
    assert es._decor_stripped("-----END RSA " + _KEY + "-----\n") is None


# ---------------------------------------------------------------------------------------------------------------
# #6 -- the deny list judges the port NUMBER and the resolved ADDRESSES, not only the strings it was given
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def guard():
    _res = getattr(tg, "_resolved", {})
    saved = (tg._active_probe, tg._allow_provider, tg._deny_provider, dict(_res), set(tg._allowed_ips))
    tg.set_active_probe(lambda: True)
    tg.set_allow_provider(lambda: ["http://dockerhost.fleet.invalid:11434"])
    tg.set_deny_provider(lambda: ["http://dockerhost.fleet.invalid:80"])
    _res.clear()
    yield
    (tg._active_probe, tg._allow_provider, tg._deny_provider) = saved[:3]
    _res.clear()
    _res.update(saved[3])
    tg._allowed_ips.clear()
    tg._allowed_ips.update(saved[4])


@pytest.mark.outbound_exempt("rc16: asks the guard to judge planted names (no connection is made)")
def test_6_denied_reads_a_service_name_port(guard):
    assert tg.denied("dockerhost.fleet.invalid", 80)                    # control: the number, passes before and after
    assert tg.denied("dockerhost.fleet.invalid", "80")                  # control: a numeric string
    assert tg.denied("dockerhost.fleet.invalid", "http")                # FAILS on a6e6ef2
    assert tg.denied("dockerhost.fleet.invalid", b"http")
    assert not tg.denied("dockerhost.fleet.invalid", "https")           # control: 443 is not denied
    assert not tg.denied("dockerhost.fleet.invalid", "no-such-service-xyz")   # unknown: judged not denied (getaddrinfo raises)
    assert not tg.denied("dockerhost.fleet.invalid", 11434)             # control: the allowed port


@pytest.mark.outbound_exempt("rc16: asks the guard to judge planted names (no connection is made)")
def test_6_check_refuses_the_service_name_port(guard):
    with pytest.raises(tg.OfflineNoOutbound):
        tg.check("dockerhost.fleet.invalid", "http", "test")


@pytest.mark.outbound_exempt("rc16: asks the guard to judge planted names (no connection is made)")
def test_6_denied_judges_the_address_a_denied_host_resolved_to(guard):
    ip = "198.51.100.77"                      # TEST-NET-2, never routed
    tg._remember("dockerhost.fleet.invalid", [(2, 1, 6, "", (ip, 11434))])
    tg._allowed_ips.add(ip)                   # what getaddrinfo does for an allowed name
    assert tg.denied(ip, 80)                  # FAILS on a6e6ef2 (no _remember; denied() compares strings)
    assert not tg.denied(ip, 11434)           # control: the allowed port on the same address
    assert not tg.denied("198.51.100.78", 80)  # control: another address
    with pytest.raises(tg.OfflineNoOutbound):
        tg.check(ip, 80, "test")
    tg.check(ip, 11434, "test")               # control: allowed, no exception


def test_6_a_re_resolved_name_survives_eviction(guard, monkeypatch):
    monkeypatch.setattr(tg, "_RESOLVED_MAX", 4)
    info = lambda ip: [(2, 1, 6, "", (ip, 80))]
    for i in range(4):
        tg._remember("n%d.fleet.invalid" % i, info("198.51.100.%d" % (10 + i)))
    tg._remember("n0.fleet.invalid", info("198.51.100.10"))        # re-resolved: now the most recent
    tg._remember("n4.fleet.invalid", info("198.51.100.14"))        # one more: something must go
    assert "n0.fleet.invalid" in tg._resolved                      # FAILS on the first-inserted-first-out table
    assert "n1.fleet.invalid" not in tg._resolved                  # the least recently resolved went
    assert len(tg._resolved) == 4


_PROBE = textwrap.dedent('''
    import os, sys, socket
    sys.path.insert(0, sys.argv[1])
    for k in list(os.environ):
        if k.startswith("RAMEAU_") and k.endswith("_URL"):
            os.environ[k] = "http://probe.invalid"
    os.environ.pop("BIFROST_TRANSPORT_GUARD_RECORD", None)
    os.environ["BIFROST_TRANSPORT_GUARD_FORCE"] = "1"
    REACHED = []
    def fake_gai(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.51.100.77", int(port) if str(port).isdigit() else 80))]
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
    attempt("allowed_port", lambda: socket.create_connection(("dockerhost.fleet.invalid", 11434)))
    attempt("num80", lambda: socket.create_connection(("dockerhost.fleet.invalid", 80)))
    attempt("svc_http", lambda: socket.create_connection(("dockerhost.fleet.invalid", "http")))
    attempt("ip80", lambda: socket.create_connection(("198.51.100.77", 80)))
    attempt("ip_allowed_port", lambda: socket.create_connection(("198.51.100.77", 11434)))
''')


@pytest.mark.outbound_exempt("rc16: a subprocess with a fenced socket and a fake resolver; nothing leaves it")
def test_6_end_to_end_behind_a_socket_fence(tmp_path):
    script = tmp_path / "probe6.py"
    script.write_text(_PROBE, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("BIFROST_TRANSPORT_GUARD")}
    r = subprocess.run([sys.executable, "-I", "-B", str(script), ROUTER], capture_output=True, text=True,
                       timeout=60, env=env)
    got = dict(line.split(" reached=") for line in r.stdout.splitlines() if " reached=" in line)
    assert got == {"allowed_port": "True",            # CONTROL: the configured service is reachable
                   "num80": "False", "svc_http": "False", "ip80": "False",   # svc_http, ip80 reached the fence on a6e6ef2
                   "ip_allowed_port": "True"}, (got, r.stderr[-500:])
