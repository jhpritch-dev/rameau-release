# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc4 (review 3) fixes in the IMAGE (services/router), run in a subprocess like the other image
tests so the image's `config`/`backends` never mix with the published source's modules.

NIT  The native /api/chat stream closes properly (finish chunk + [DONE]) when ollama's stream ends
     without a `done` line. CONTROL: a stream that does end with `done` is unchanged.
B2   The image's filter holds a pasted credential assignment (DB_PASSWORD=...) through the real handler:
     503 EGRESS_HOLD_NO_LOCAL_TIER in a cloud-only band, and no backend is called.
"""
from test_v11_image_ports import PRELUDE, RIG, _run  # noqa: F401  (PRELUDE is used by _run)

_STREAM = r'''
import httpx
import backends.ollama as bo
from config import Tier, TIER_BACKENDS
LINES = %s
def handler(request):
    return httpx.Response(200, content=("\n".join(LINES) + "\n").encode())
_real = httpx.AsyncClient
class _C(_real):
    def __init__(self, *a, **k):
        k["transport"] = httpx.MockTransport(handler)
        super().__init__(*a, **k)
bo.httpx.AsyncClient = _C
tier = next(t for t, b in TIER_BACKENDS.items() if b.get("type") == "ollama")
async def go():
    gen = await bo.ollama_chat_completion([{"role": "user", "content": "hi"}], tier, stream=True, think=False)
    return [c async for c in gen]
chunks = asyncio.run(go())
finishes = [json.loads(c[6:])["choices"][0]["finish_reason"] for c in chunks
            if c.startswith("data: {")]
print(json.dumps({"last": chunks[-1].strip(), "finishes": [f for f in finishes if f],
                  "contents": "".join(json.loads(c[6:])["choices"][0]["delta"].get("content", "")
                                      for c in chunks if c.startswith("data: {"))}))
'''


def test_native_stream_without_done_still_finishes():
    lines = [
        '{"message": {"role": "assistant", "content": "hel"}, "done": false}',
        '{"message": {"role": "assistant", "content": "lo"}, "done": false}',
    ]
    out = _run(_STREAM % repr(lines))
    assert out["contents"] == "hello"
    assert out["finishes"] == ["stop"]
    assert out["last"] == "data: [DONE]"


def test_native_stream_with_done_is_unchanged():
    lines = [
        '{"message": {"role": "assistant", "content": "hi"}, "done": false}',
        '{"message": {"role": "assistant", "content": ""}, "done": true, "done_reason": "length",'
        ' "prompt_eval_count": 3, "eval_count": 2}',
    ]
    out = _run(_STREAM % repr(lines))
    assert out["finishes"] == ["length"] and out["last"] == "data: [DONE]"


def test_image_holds_a_pasted_credential_assignment_and_a_loose_directive():
    out = _run(RIG + r'''
res = {}
paste = "\n".join(["please fix my config:", "APP=orders", "DB_PASSWORD=" + "Sup3r" + "S3cretPw!", "PORT=8080"])
res["paste"] = post(paste, "MODERATE", "CLOUD_ONLY")
res["clean"] = post(CLEAN, "MODERATE", "CLOUD_ONLY")
res["loose"] = post(CLEAN, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Egress": "Local, cloud"})
res["cloud"] = post(CLEAN, "MODERATE", "CLOUD_ONLY", headers={"X-Bifrost-Egress": "cloud"})
print(json.dumps({k: [v[0], v[1], (v[2].get("error") or {}).get("code")] for k, v in res.items()}))
''')
    assert out["paste"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER"]
    assert out["loose"] == [503, [], "EGRESS_HOLD_NO_LOCAL_TIER"]     # any value but `cloud` holds
    assert out["clean"][0] == 200 and out["clean"][1] == ["3-fast"]   # CONTROL
    assert out["cloud"][0] == 200 and out["cloud"][1] == ["3-fast"]   # CONTROL: `cloud` is no directive
