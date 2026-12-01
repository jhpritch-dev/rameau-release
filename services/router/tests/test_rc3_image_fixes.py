# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc3 (review 2) fixes in the IMAGE (services/router), run in a subprocess like the other image
tests so the image's `config`/`backends` never mix with the published source's modules.

SF5  The native /api/chat path: list-form OpenAI content is translated to ollama's string+images
     form (it was forwarded untranslated, which /api/chat rejects), and ollama's done_reason maps to
     an OpenAI finish_reason of "length" or "stop" only (raw values like "load" leaked through).
NIT  The image arbiter no longer allows the retired 3-Gemini tier in any mode.
"""
import json

from test_v11_image_ports import PRELUDE, _run  # noqa: F401  (PRELUDE is used by _run)


def test_native_path_translates_content_parts_and_maps_done_reason():
    out = _run(r'''
import httpx
import backends.ollama as bo
from config import Tier, TIER_BACKENDS
sent = []
def handler(request):
    body = json.loads(request.content)
    sent.append(body)
    return httpx.Response(200, json={"message": {"role": "assistant", "content": "ok"},
                                     "done": True, "done_reason": "load"})
_real = httpx.AsyncClient
class _C(_real):
    def __init__(self, *a, **k):
        k["transport"] = httpx.MockTransport(handler)
        super().__init__(*a, **k)
bo.httpx.AsyncClient = _C
tier = next(t for t, b in TIER_BACKENDS.items() if b.get("type") == "ollama")
msgs = [{"role": "user", "content": [
    {"type": "text", "text": "describe"},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
    {"type": "image_url", "image_url": {"url": "https://img.invalid/x.png"}},
    {"type": "text", "text": "this image"}]},
    {"role": "assistant", "content": "plain string stays"}]
res = asyncio.run(bo.ollama_chat_completion(msgs, tier, stream=False, think=False))
print(json.dumps({"sent": sent[0]["messages"], "fr": res["choices"][0]["finish_reason"],
                  "map": [bo._finish_reason(x) for x in ("stop", "length", "load", "unload", None)]}))
''')
    first, second = out["sent"]
    assert first["content"] == "describe\nthis image" and first["images"] == ["QUJD"], first
    assert second == {"role": "assistant", "content": "plain string stays"}
    assert out["fr"] == "stop"                                      # "load" is not passed through raw
    assert out["map"] == ["stop", "length", "stop", "stop", "stop"]


def test_image_arbiter_no_longer_allows_3_gemini():
    out = _run(r'''
import arbiter
allowed = set().union(*arbiter.MODE_TIER_POLICY.values())
print(json.dumps({"gemini": sorted(t for t in allowed if "gemini" in t.lower()),
                  "claude": "3-Claude" in allowed}))
''')
    assert out == {"gemini": [], "claude": True}
