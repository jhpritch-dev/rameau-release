import json
import pytest
import main
import privacy_filter as pf
from config import ComplexityBand, OperatingMode, Tier
from test_c169_egress_hold import rig, OK_BODY, _env  # noqa: F401

PRIVATE = "Read C:\\Users\\someone\\notes.txt and summarize the design"
TOOLS = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object", "properties": {}}}}]


def test_print_real_capabilities(monkeypatch):
    monkeypatch.setattr(main.settings, "current_mode", OperatingMode.WORKSHOP, raising=False)
    for band in ComplexityBand:
        c = main.get_cascade(band)
        print("BAND", band.value, [(t.value, main._tier_tool_capability(t)) for t in c])


def test_tool_reroute_reintroduces_cloud_for_held_request(rig, monkeypatch):
    """Probe: held (private) request with tools whose first local tier is KNOWN tool-incapable."""
    band = ComplexityBand.FRONTIER
    casc = main.get_cascade(band)
    local = [t for t in casc if not t.value.startswith("3-")]
    cloud = [t for t in casc if t.value.startswith("3-")]
    print("cascade", [t.value for t in casc])
    assert local and cloud
    first_local = local[0]

    def cap(t):
        if t == first_local:
            return False
        if t.value.startswith("3-"):
            return True
        return None
    monkeypatch.setattr(main, "_tier_tool_capability", cap)

    async def _dispatch(tier, messages, stream, temperature, max_tokens, caller_thinking=False,
                        tools=None, tool_choice=None, **kw):
        rig["dispatched"].append(tier.value)
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=True)
    r = client.post("/v1/chat/completions",
                    headers={"X-Bifrost-Enrichment": "off", "User-Agent": "python-httpx/0.27",
                             "X-Complexity-Hint": "FRONTIER"},
                    json={"model": "", "messages": [{"role": "user", "content": PRIVATE}],
                          "stream": False, "tools": TOOLS})
    print("status", r.status_code, "dispatched", rig["dispatched"],
          "hold", rig["rd"][-1].egress_hold if rig["rd"] else None)


@pytest.mark.parametrize("msgs", [
    [{"role": "assistant", "tool_calls": [{"function": {"name": "x", "arguments": {"p": "/home/bob/x"}}}]}],  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    [{"role": "user", "content": [{"type": "tool_result", "content": [{"type": "text", "text": "at 10.0.0.5"}]}]}],  # rameau-scan: allow
    [{"role": "user", "content": {"text": "password = hunter2hunter2"}}],
    [{"role": "user", "content": "my key is sk-ant-" + "a" * 10}],
    [{"role": "user", "content": "IP 192.168.001.010 or 10.0.0.5:8080 or ::ffff:192.168.1.1 or fd00::1"}],  # rameau-scan: allow
    [{"role": "user", "content": "contact me: john (at) example (dot) com"}],
])
def test_filter_edge_inputs(msgs):
    print("KINDS", json.dumps(msgs)[:80], "->", pf.private_kinds(msgs))
