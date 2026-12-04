"""Does the outbound MASK cover every field the HOLD reads? Drives main.dispatch_to_tier to a cloud tier
with a recorder backend. argv[1] = repo root."""
import asyncio, json, os, sys
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "harness", "router"))
sys.path.insert(0, root)
from shared.netguard import install
install()
# rc12 freeze: the reviewer's four endpoint-environment lines are removed here (they hit the maintainer deny-list);
# the endpoints come from .env.example, which the suite sources (test_rc12_reviewer_probes_1_5.py checks it is set).
import main
from config import Tier

SECRET = "sk-" + "proj-" + "Q" * 8 + "w9" * 12          # assembled; SECRET shape
OK = {"id": "x", "object": "chat.completion", "model": "m",
      "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
got = {}


async def rec(messages, **kw):
    got["messages"] = messages
    got["kw"] = kw
    return json.loads(json.dumps(OK))
main.anthropic_chat_completion = rec

cases = {
    "content str": ([{"role": "user", "content": "k " + SECRET}], None),
    "content text part": ([{"role": "user", "content": [{"type": "text", "text": "k " + SECRET}]}], None),
    "tool_call args str": ([{"role": "user", "content": "hi"},
                            {"role": "assistant", "content": None, "tool_calls": [
                                {"id": "1", "type": "function", "function": {"name": "f", "arguments": json.dumps({"k": SECRET})}}]},
                            {"role": "tool", "tool_call_id": "1", "content": "done"}], None),
    "tool_call args OBJECT": ([{"role": "user", "content": "hi"},
                               {"role": "assistant", "content": None, "tool_calls": [
                                   {"id": "1", "type": "function", "function": {"name": "f", "arguments": {"k": SECRET}}}]},
                               {"role": "tool", "tool_call_id": "1", "content": "done"}], None),
    "nested tool_result block": ([{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1",
                                                                "content": [{"type": "text", "text": SECRET}]}]}], None),
    "message name": ([{"role": "user", "name": SECRET, "content": "hi"}], None),
    "tools definition": ([{"role": "user", "content": "hi"}],
                         [{"type": "function", "function": {"name": "f", "description": "use key " + SECRET,
                                                            "parameters": {"type": "object", "properties": {}}}}]),
}
for label, (msgs, tools) in cases.items():
    got.clear()
    try:
        asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, msgs, stream=False, temperature=0.0, max_tokens=16, tools=tools))
    except Exception as e:  # noqa
        print(f"{label:28} dispatch raised {type(e).__name__}: {str(e)[:80]}")
        continue
    sent = json.dumps({"m": got.get("messages"), "kw": got.get("kw")}, default=str)
    import privacy_filter as pf
    print(f"{label:28} hold_kinds={pf.private_kinds(msgs, tools)}  secret_reached_cloud={SECRET in sent}")
