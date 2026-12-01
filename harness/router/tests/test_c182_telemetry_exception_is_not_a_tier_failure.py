# SPDX-License-Identifier: Apache-2.0
"""C182 (2026-11-24): an exception while RECORDING a non-streaming reply is not a tier failure.

Found by the C181 suite: a strict test double for emit_completion_telemetry_fire_and_forget raised
TypeError inside the INTERACTIVE dispatch `try`, and the router escalated -- it re-ran the same request
on every remaining tier and answered "All tiers exhausted", although the first tier had replied.

No model or network calls: the same recorders as test_tier_declaration_record.py.
"""

import json
import logging

import pytest

import main  # noqa: E402

OK_BODY = {
    "id": "t", "object": "chat.completion",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
}


@pytest.fixture
def rig(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    import classifier

    monkeypatch.setattr(classifier, "NPU_ROUTING_ENABLED", "off")
    monkeypatch.setattr(main, "NPU_ROUTING_ENABLED", "off", raising=False)
    monkeypatch.delenv("BIFROST_ROUTING_CACHE_SERVE", raising=False)
    monkeypatch.setattr(main.settings, "bifrost_api_key_inference", "", raising=False)

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(main, "_shadow_record", _noop)
    monkeypatch.setattr(main, "_embed_shadow", _noop)
    monkeypatch.setattr(main, "write_routing_decision", _noop)
    _cb = main.egress_guard.CLOUD_BREAKER
    monkeypatch.setattr(_cb, "allow_cloud", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(_cb, "record_failure", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_cb, "record_success", lambda *a, **k: None, raising=False)

    st = {"emitted": [], "dispatched": [], "fail_tiers": set(), "fail_all": False, "emit_raises": None}

    def _emit(request_id, tokens_out, total_latency_ms, inference_event=None, task_set=None,
              reply_key=None, reply_chars=None):
        if st["emit_raises"] is not None:
            raise st["emit_raises"]
        st["emitted"].append(inference_event)

    def _write(ev):
        return _noop()

    monkeypatch.setattr(main, "emit_completion_telemetry_fire_and_forget", _emit)
    monkeypatch.setattr(main, "_write_event", _write)

    async def _dispatch(tier, messages, stream, temperature, max_tokens,
                        caller_thinking=False, tools=None, tool_choice=None):
        st["dispatched"].append(tier.value)
        if st["fail_all"] or tier.value in st["fail_tiers"]:
            raise RuntimeError("backend down (test double)")
        if stream:
            async def _gen():
                yield "data: " + json.dumps({"choices": [{"delta": {"content": "ok"}}]}) + "\n\n"
                yield "data: " + json.dumps({"choices": [{"delta": {}}],
                                             "usage": OK_BODY["usage"]}) + "\n\n"
                yield "data: [DONE]\n\n"
            return _gen()
        return json.loads(json.dumps(OK_BODY))

    monkeypatch.setattr(main, "dispatch_to_tier", _dispatch)
    client = testclient.TestClient(main.app, raise_server_exceptions=True)

    def post(stream=False):
        body = {"model": "", "messages": [{"role": "user", "content": "hello there"}], "stream": stream}
        r = client.post("/v1/chat/completions", json=body, headers={"X-Bifrost-Enrichment": "off"})
        if stream:
            _ = r.text
        return r

    st["post"] = post
    return st


def _content(r):
    return r.json()["choices"][0]["message"]["content"]


def test_e1_emit_raises_reply_still_delivered_once(rig, caplog):
    rig["emit_raises"] = TypeError("unexpected keyword argument 'reply_key' (test double)")
    with caplog.at_level(logging.WARNING):
        r = rig["post"]()
    assert r.status_code == 200, r.text[:300]
    assert _content(r) == "ok"
    assert len(rig["dispatched"]) == 1, "re-dispatched after a successful reply: %s" % rig["dispatched"]
    assert "All tiers" not in r.text
    assert any("completion telemetry failed (TypeError)" in m for m in caplog.messages)


def test_e2_usage_split_raises_reply_still_delivered(rig, monkeypatch):
    def _boom(result):
        raise ValueError("usage_split failed (test double)")
    monkeypatch.setattr(main, "usage_split", _boom)
    r = rig["post"]()
    assert r.status_code == 200, r.text[:300]
    assert len(rig["dispatched"]) == 1, rig["dispatched"]


def test_e3_warning_names_the_type_not_the_message(rig, caplog):
    rig["emit_raises"] = ValueError("SECRET-PROMPT-MARKER in a field value")
    with caplog.at_level(logging.WARNING):
        rig["post"]()
    warn = [m for m in caplog.messages if "completion telemetry failed" in m]
    assert warn and all("SECRET-PROMPT-MARKER" not in m for m in warn)


def test_c1_control_backend_failure_still_escalates(rig):
    first = []

    def _probe():
        rig["post"]()
        first.append(rig["dispatched"][0])
    _probe()
    rig["dispatched"].clear()
    rig["fail_tiers"] = {first[0]}
    r = rig["post"]()
    assert r.status_code == 200, r.text[:300]
    assert len(rig["dispatched"]) >= 2 and rig["dispatched"][0] == first[0]
    assert len(rig["emitted"]) == 2  # the probe, then the escalated success


def test_c2_control_all_backends_down_is_still_exhausted(rig):
    rig["fail_all"] = True
    r = rig["post"]()
    assert r.status_code != 200
    assert "backend down" in r.text


def test_c3_control_streaming_emit_raise_was_already_guarded(rig):
    rig["emit_raises"] = TypeError("stream double")
    r = rig["post"](stream=True)
    assert r.status_code == 200
    assert len(rig["dispatched"]) == 1


def test_c4_source_guard_wraps_exactly_the_nonstream_emit():
    import pathlib
    src = (pathlib.Path(main.__file__)).read_text(encoding="utf-8")
    assert src.count("except Exception as _tel_exc:") == 1
    i = src.index("_v100_tokens_out = _extract_tokens_out(result)")
    j = src.index("except Exception as _tel_exc:")
    k = src.rindex("try:", 0, i)
    assert k < i < j
    assert src[i:j].count("emit_completion_telemetry_fire_and_forget(") == 1
