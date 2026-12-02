# Reviewer probes (local only, not part of the PR).
import json

import pytest

import main
from test_rc3_egress_matrix import matrix_rig, _is_cloud  # noqa: F401
from test_c169_egress_hold import CLEAN, PRIVATE, _env  # noqa: F401


class _Resp:
    def __init__(self, r):
        self._r = r
        self.status_code = r.status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("status %s" % self.status_code)

    def json(self):
        return self._r.json()


def _loopback(client):
    class _C:
        async def post(self, url, json=None, timeout=None, headers=None):
            # the a2a code posts to http://127.0.0.1:<port>/v1/chat/completions; replay it in-process,
            # with exactly the headers the router code passes (none)
            return _Resp(client.post("/v1/chat/completions", json=json, headers=headers or {}))
    return _C()


@pytest.mark.parametrize("held", ["directed_local", "private"])
def test_probe_a2a_hold(matrix_rig, held):
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    main.app.state.http_client = _loopback(client)
    matrix_rig["called"].clear()
    content = CLEAN if held == "directed_local" else PRIVATE
    hdr = {"X-Bifrost-Egress": "local"} if held == "directed_local" else {}
    body = {"jsonrpc": "2.0", "id": 1, "method": "message/send",
            "params": {"message": {"parts": [{"kind": "text", "text": content}]}}}
    r = client.post("/a2a/v1/", json=body, headers=hdr)
    leaked = [c for c in matrix_rig["called"] if _is_cloud(c)]
    print("A2A", held, r.status_code, matrix_rig["called"])
    assert leaked == [], ("a2a leaked", held, matrix_rig["called"])


def test_probe_kb_enrichment_private_chunk_reaches_cloud(matrix_rig, monkeypatch):
    """An unheld (clean) request: KB enrichment injects a private chunk AFTER the hold decision."""
    seen = {}

    async def _kb(question, project=None, **kw):
        return [{"source": "ops-notes.md", "text": "the db host is 10.20.30.40, password=Hunter2Hunter2"}]  # rameau-scan: allow

    monkeypatch.setattr(main, "_query_kb_async", _kb)
    monkeypatch.setattr(main.settings, "search_enrichment_enabled", True, raising=False)
    real = main.dispatch_to_tier

    async def _spy(tier, messages, *a, **k):
        if _is_cloud(tier.value):
            seen.setdefault("cloud_msgs", json.dumps(messages))
        return await real(tier, messages, *a, **k)
    monkeypatch.setattr(main, "dispatch_to_tier", _spy)
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.post("/v1/chat/completions",
                    headers={"X-Bifrost-Project": "ops", "X-Complexity-Hint": "COMPLEX",
                             "User-Agent": "python-httpx/0.27"},
                    json={"model": "", "messages": [{"role": "user", "content": CLEAN}], "stream": False})
    print("KB", r.status_code, matrix_rig["called"])
    msgs = seen.get("cloud_msgs", "")
    assert "10.20.30.40" not in msgs, "private KB chunk was sent to a cloud tier"  # rameau-scan: allow


def test_probe_searxng_receives_held_private_prompt(matrix_rig, monkeypatch):
    seen = []

    async def _sx(query, max_results=3, category=None, *a, **k):
        seen.append(query)
        return []
    monkeypatch.setattr(main, "_searxng_search", _sx)
    monkeypatch.setattr(main.settings, "search_enrichment_enabled", True, raising=False)

    async def _kb(*a, **k):
        return []
    monkeypatch.setattr(main, "_query_kb_async", _kb)
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    prompt = "search the web for the error in C:\\Users\\alice\\acme-merger\\plan.txt"
    r = client.post("/v1/chat/completions",
                    headers={"X-Web-Search": "true", "User-Agent": "python-httpx/0.27"},
                    json={"model": "", "messages": [{"role": "user", "content": prompt}], "stream": False})
    print("SEARX", r.status_code, seen, matrix_rig["called"])
    assert not any("alice" in q for q in seen), ("held prompt sent to web search", seen)


def test_probe_alias_cloud_with_egress_cloud_header(matrix_rig):
    r = matrix_rig["post"]("INTERACTIVE", "alias_cloud", False, PRIVATE, {"X-Bifrost-Egress": "cloud"})
    print("ALIAS+cloud hdr", r.status_code, matrix_rig["called"])
    # documented only for X-Tier-Override; record what an alias does
    assert not any(_is_cloud(c) for c in matrix_rig["called"]), matrix_rig["called"]


@pytest.mark.parametrize("stream", [True, False])
def test_probe_streaming_held(matrix_rig, stream):
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.post("/v1/chat/completions",
                    headers={"X-Complexity-Hint": "COMPLEX", "X-Bifrost-Enrichment": "off"},
                    json={"model": "", "messages": [{"role": "user", "content": PRIVATE}], "stream": stream})
    print("STREAM", stream, r.status_code, matrix_rig["called"])
    assert not any(_is_cloud(c) for c in matrix_rig["called"])


def test_probe_messages_system_field_private(matrix_rig):
    """/v1/messages: private material only in the top-level `system` field."""
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    body = {"model": "bifrost-auto", "max_tokens": 64, "stream": False,
            "system": "Context: the server is at 10.0.0.5, user alice, path /home/alice/repo",  # rameau-scan: allow user-home-path rfc1918-literal -- reviewer fixture: a synthetic home path the filter is probed with
            "messages": [{"role": "user", "content": CLEAN}]}
    r = client.post("/v1/messages", headers={"X-Complexity-Hint": "COMPLEX", "X-Bifrost-Enrichment": "off",
                                             "User-Agent": "python-httpx/0.27"}, json=body)
    print("MSG system", r.status_code, matrix_rig["called"])
    assert not any(_is_cloud(c) for c in matrix_rig["called"])


def test_probe_chat_hold_on_non_dict_content_part(matrix_rig):
    from fastapi.testclient import TestClient
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.post("/v1/chat/completions", headers={"X-Complexity-Hint": "COMPLEX", "X-Bifrost-Enrichment": "off"},
                    json={"model": "", "messages": [{"role": "user", "content": CLEAN},
                                                    {"role": "user", "name": "alice@northwind-labs.io",
                                                     "content": CLEAN}], "stream": False})
    print("NAME field", r.status_code, matrix_rig["called"])
    assert not any(_is_cloud(c) for c in matrix_rig["called"])
