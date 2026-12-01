# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc3: the second independent review's findings, one test group per finding.

SF4  The privacy filter, table-driven in BOTH directions over every row of the reviewer's table:
     each row states what it must do, so a pattern loosened until it matches nothing fails the
     "holds" rows and one tightened until it matches everything fails the "passes" rows.
SF1  AUTOPILOT legs: every cloud leg of a held graph is refused, the paid branch included.
SF3  bifrost-gemini: not advertised, a 400 when named, X-Tier-Override: 3-gemini a 400 tier_retired.
NIT  tool definitions are scanned; GET / reports the app version; test telemetry stays out of the
     checkout; the in-process network guard refuses local services beyond the ollama ports.
"""
import asyncio
import json
import os
import pathlib
import socket

import pytest

import main
import privacy_filter as pf
import subtask_graph as sg
from test_c169_egress_hold import CLEAN, PRIVATE, rig, _env  # noqa: F401  (fixtures)

ROOT = pathlib.Path(__file__).resolve().parents[3]


def kinds(text):
    return pf.private_kinds([{"role": "user", "content": text}])


# ---- SF4: the reviewer's table, every row with its decided outcome ------------------------------
REVIEW2_TABLE = [
    # (text, expected kinds, why)
    ("pwd: /var/www", [], "a shell's working directory, not a password"),
    ("password: ********", [], "masked"),
    ("token=123456", ["KEYVALUE"], "a literal value: could be a real one-time token -- still holds"),
    ("contact user@example.com", [], "RFC 2606 example domain"),
    ("/home/user/.bashrc", [], "placeholder user"),  # rameau-scan: allow user-home-path -- test fixture: a placeholder path that must NOT hold
    ("numpy 10.1.2.3", ["PRIVIP"], "indistinguishable from an address without ==; documented"),  # rameau-scan: allow -- test fixture: a version string that still reads as an address
    ("docker bridge 172.17.0.2", ["PRIVIP"], "a container address IS a private address; documented"),  # rameau-scan: allow -- test fixture: the filter must detect this shape
    ("cluster service 10.96.0.1", ["PRIVIP"], "a cluster address IS a private address; documented"),  # rameau-scan: allow -- test fixture: the filter must detect this shape
    ("password=" + "Summer2024" + ".Pass", ["KEYVALUE"], "a dotted literal is not attribute access"),
    ("password=$" + "ecretPassw0rd!", ["KEYVALUE"], "a $-led literal is not an env reference"),
    ("password=<your-password>", [], "template"),
    ("password={db_password}", [], "template"),
    ("password={{ vault_pw }}", [], "template"),
    ('password="${X}"', [], "quoted template"),
    ("password=$DB_PASSWORD", [], "environment reference"),
    ("c:\\users\\bob\\notes.txt", ["WINPATH"], "lower-case Windows user path"),
    ("\\\\fileserver\\finance\\q3.xlsx", ["UNCPATH"], "UNC path names a host and a share"),
    ("fd12:3456:789a::1 is the host", ["PRIVIP6"], "IPv6 unique-local address"),
]


@pytest.mark.parametrize("text,expected,why", REVIEW2_TABLE, ids=[r[0][:28] for r in REVIEW2_TABLE])
def test_review2_table_row(text, expected, why):
    assert kinds(text) == expected, (text, why, kinds(text))


@pytest.mark.parametrize("text,kind", [
    ("mail me at alice@zq7-fixture-mail.net", "EMAIL"),
    ("ops@corp.example.co", "EMAIL"),                 # .example.co is NOT the reserved name
    ("/home/alice/notes", "NIXPATH"),                 # rameau-scan: allow user-home-path -- test fixture: the filter must detect this shape
    ("C:\\Users\\alice\\x.py", "WINPATH"),
    ('{"password": "hunter2hunter2"}', "KEYVALUE"),   # a quoted (JSON) key now counts
    ("password = hunter2hunter2", "KEYVALUE"),
    ("secret: s3cr3t.value", "KEYVALUE"),
])
def test_positive_controls_next_to_each_exemption(text, kind):
    """Each exemption above sits next to real material of the same kind that still holds."""
    assert kind in kinds(text), (text, kinds(text))


@pytest.mark.parametrize("text", [
    "write to ops@mail.example", "see admin@localhost", "bob@host.test", "x@y.invalid",
    "C:\\Users\\Public\\Documents", "/Users/username/project", "token: xxxxxxxx",  # rameau-scan: allow user-home-path -- test fixture: a placeholder path that must NOT hold
    "password: [REDACTED]", "token = access_token", "key = cfg.secret_value",
])
def test_documentation_stand_ins_do_not_hold(text):
    assert kinds(text) == [], (text, kinds(text))


def test_tool_definitions_are_scanned():
    tools = [{"type": "function", "function": {"name": "read", "description": "reads /home/alice/db"}}]  # rameau-scan: allow user-home-path -- test fixture: the filter must detect this shape
    assert pf.private_kinds([{"role": "user", "content": "hi"}], tools) == ["NIXPATH"]
    assert pf.egress_decision([{"role": "user", "content": "hi"}], "ua:x", None, tools=tools) == "privacy:NIXPATH"
    assert pf.private_kinds([{"role": "user", "content": "hi"}]) == []          # control: messages alone are clean


def test_harness_and_image_filters_are_identical():
    a = (ROOT / "harness" / "router" / "privacy_filter.py").read_bytes()
    b = (ROOT / "services" / "router" / "privacy_filter.py").read_bytes()
    assert a == b


# ---- SF1: AUTOPILOT legs --------------------------------------------------------------------------
def _recording_cloud(monkeypatch):
    calls = []

    async def _cloud(*a, **k):
        calls.append(k.get("provider") or "anthropic")
        return {"choices": [{"message": {"content": "ok"}}], "usage": {}}
    import backends.openai_compat as oc
    monkeypatch.setattr(oc, "openai_compat_chat_completion", _cloud)
    monkeypatch.setattr(sg, "anthropic_chat_completion", _cloud)
    import free_tier_budget

    def _none():
        raise RuntimeError("no budget in tests")
    monkeypatch.setattr(free_tier_budget, "get_budget", _none)
    import airgap
    monkeypatch.setattr(airgap, "air_gapped", lambda: False)
    return calls


@pytest.mark.parametrize("tier", ["3-synthesis", "3-claude"])
def test_a_held_graph_refuses_every_cloud_leg_free_and_paid(monkeypatch, tier):
    calls = _recording_cloud(monkeypatch)
    monkeypatch.setattr(sg, "_ALLOW_PAID_CLOUD_LEGS", True)      # open the paid branch: only the hold can refuse
    leg = [{"role": "user", "content": "Subtask 1: outline the module layout."}]
    asyncio.run(sg._call_tier(tier, leg, graph_id="g-control"))
    assert calls, "control: an unheld graph's leg reaches the cloud recorder"
    calls.clear()
    sg.hold_graph_local("g-held", "directed:local")
    try:
        out = asyncio.run(sg._call_tier(tier, leg, graph_id="g-held"))
    finally:
        sg.release_graph_hold("g-held")
    assert calls == [] and out == ("", "", 0, 0.0, {})


def test_paid_leg_with_private_text_is_refused_even_when_paid_legs_are_allowed(monkeypatch):
    calls = _recording_cloud(monkeypatch)
    monkeypatch.setattr(sg, "_ALLOW_PAID_CLOUD_LEGS", True)
    asyncio.run(sg._call_tier("3-claude", [{"role": "user", "content": PRIVATE}]))
    assert calls == []


def test_run_autopilot_holds_the_graph_for_the_whole_run_and_releases_it(monkeypatch):
    import autopilot_graph
    seen = {}
    real = autopilot_graph.run_autopilot

    def inner(prompt, graph_id=None, egress_hold=None, **kw):
        if egress_hold:
            return real(prompt, graph_id=graph_id, egress_hold=egress_hold, **kw)
        seen["during"] = sg.graph_hold(graph_id)
        return {"status": "COMPLETE"}
    monkeypatch.setattr(autopilot_graph, "run_autopilot", inner)
    autopilot_graph.run_autopilot("plan it", graph_id="g1", egress_hold="directed:local")
    assert seen["during"] == "directed:local" and sg.graph_hold("g1") is None


def test_autopilot_submit_records_the_hold(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    monkeypatch.setattr(main.settings, "bifrost_api_key_autopilot", "", raising=False)
    started = []
    monkeypatch.setattr(main, "_autopilot_job_runner", lambda *a: started.append(a))

    class _T:
        def __init__(self, target, args, daemon):
            self.args = args

        def start(self):
            started.append(self.args)
    monkeypatch.setattr(main.threading, "Thread", _T)
    c = testclient.TestClient(main.app)
    r = c.post("/autopilot/submit", headers={"X-Bifrost-Egress": "local"},
               json={"messages": [{"role": "user", "content": CLEAN}]})
    gid = r.json()["graph_id"]
    assert started[-1][-1] == "directed:local" and main._AUTOPILOT_JOBS[gid]["egress_hold"] == "directed"
    r = c.post("/autopilot/submit", json={"messages": [{"role": "user", "content": CLEAN}]})
    assert started[-1][-1] is None                                        # control: clean, no header


# ---- SF3: bifrost-gemini fully retired -------------------------------------------------------------
def test_bifrost_gemini_is_not_advertised_and_is_a_400(rig):
    testclient = pytest.importorskip("fastapi.testclient")
    c = testclient.TestClient(main.app)
    ids = {m["id"] for m in c.get("/v1/models").json()["data"]}
    assert "bifrost-gemini" not in ids and "bifrost-groq" in ids         # control: its neighbour stays
    assert "bifrost-gemini" not in main._ADVERTISED_MODEL_IDS
    import capability_registry
    assert capability_registry.get_alias("bifrost-gemini") is None
    r = c.post("/v1/chat/completions", json={"model": "bifrost-gemini",
                                             "messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 400 and rig["dispatched"] == []


def test_x_tier_override_3_gemini_is_tier_retired(rig):
    r = rig["post"](CLEAN, headers={"X-Tier-Override": "3-gemini"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "tier_retired"
    assert "in v1.1" in r.json()["error"]["message"] and rig["dispatched"] == []


# ---- NITs -----------------------------------------------------------------------------------------
def test_root_reports_the_app_version():
    testclient = pytest.importorskip("fastapi.testclient")
    body = testclient.TestClient(main.app).get("/").json()
    assert body["version"] == main.app.version == "1.1.0"


def test_test_telemetry_is_written_outside_the_checkout():
    td = pathlib.Path(os.environ["BIFROST_TELEMETRY_DIR"]).resolve()
    assert ROOT.resolve() not in td.parents and td != ROOT.resolve()


@pytest.mark.parametrize("addr", [("127.0.0.1", 8091), ("127.0.0.1", 8003), ("localhost", 5678),
                                  ("::ffff:127.0.0.1", 11434), ("192.168.7.20", 443)])  # rameau-scan: allow -- test fixture: the guard must refuse this shape
def test_in_process_guard_refuses_local_services(addr):
    with pytest.raises(ConnectionRefusedError, match="netguard"):
        socket.getaddrinfo(*addr)


def test_in_process_guard_allows_a_high_port_this_process_listens_on():
    """v1.1.0 (rc5): the ephemeral range is open only to a socket listening in THIS process (asyncio's
    self-pipe, an in-process test server). A high port nobody here listens on is refused."""
    srv = socket.socket()
    try:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        assert socket.getaddrinfo("127.0.0.1", port)                    # control: our own listener
        cli = socket.socket()
        try:
            cli.connect(("127.0.0.1", port))
        finally:
            cli.close()
    finally:
        srv.close()


@pytest.mark.parametrize("port", [32768, 50123, 65000])
def test_in_process_guard_refuses_a_high_port_another_process_runs(port):
    from shared import netguard
    if port in netguard._LISTENING:
        pytest.skip("this process happens to listen on %d" % port)
    with pytest.raises(ConnectionRefusedError, match="netguard"):
        socket.getaddrinfo("127.0.0.1", port)


def test_asyncio_still_runs_under_the_guard():
    """CONTROL: the Windows proactor's self-pipe is a loopback socketpair on an ephemeral port."""
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(asyncio.sleep(0, result=7)) == 7
    finally:
        loop.close()
