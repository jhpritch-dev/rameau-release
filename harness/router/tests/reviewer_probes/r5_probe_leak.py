import sys, os, json
sys.path.insert(0, sys.argv[1])
os.environ.pop("BIFROST_EGRESS_LEAK_ENFORCE", None)
import egress_guard as eg
import privacy_filter as pf

SK = "sk-ant-" + "api03-" + "Zq9" * 10

def nest(depth, leaf):
    v = leaf
    for _ in range(depth):
        v = {"a": v}
    return v

def nest_list(depth, leaf):
    v = leaf
    for _ in range(depth):
        v = [v]
    return v

def run(name, messages, tools=None):
    try:
        m2, t2, n, rep = eg.gate_cloud_payload(messages, tools)
        sent = json.dumps([m2, t2])
        res = "SENT, secret %s in payload" % ("STILL" if SK in sent else "not")
    except eg.EgressLeakRefused as e:
        res = "REFUSED " + ",".join(e.kinds)
    except Exception as e:
        res = "EXC " + type(e).__name__ + ": " + str(e)[:80]
    hold = pf.private_kinds(messages, tools)
    print(f"{name:55s} leakcheck: {res:40s} hold-filter: {hold}")

for d in (5, 28, 29, 30, 31, 32, 33, 40):
    run(f"tool_call args object nested depth {d}",
        [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
          "function": {"name": "f", "arguments": nest(d, {"k": SK})}}]}])
for d in (30, 33, 40):
    run(f"content nested lists depth {d}", [{"role": "user", "content": nest_list(d, SK)}])
for d in (30, 33, 40):
    run(f"tools schema nested depth {d}", [{"role": "user", "content": "hi"}],
        tools=[{"type": "function", "function": {"name": "f", "parameters": nest(d, {"description": SK})}}])
run("credential as dict key", [{"role": "user", "content": [{"type": "text", "text": "x", SK: 1}]}])
run("tuple content", [{"role": "user", "content": ("use", SK)}])
run("bytes content", [{"role": "user", "content": SK.encode()}])
class S(str): pass
run("str subclass", [{"role": "user", "content": S(SK)}])
run("int key with secret value", [{"role": "user", "content": {1: SK}}])
run("non-dict message", ["use " + SK])
run("secret in role field", [{"role": "user " + SK, "content": "hi"}])
run("secret split over two strings", [{"role": "user", "content": [{"type": "text", "text": "sk-ant-api03-"}, {"type": "text", "text": "Zq9" * 10}]}])
run("zero-width inside password=", [{"role": "user", "content": "pass\u200bword=Hunter2Zq9xx"}])
run("fullwidth equals", [{"role": "user", "content": "password\uff1dHunter2Zq9xx"}])
run("NBSP after key", [{"role": "user", "content": "password\u00a0=\u00a0Hunter2Zq9xx"}])
run("newline after =", [{"role": "user", "content": "password=\nHunter2Zq9xx"}])
run("password with space in quotes", [{"role": "user", "content": 'password="correct horse"'}])
run("aws secret 40 base64", [{"role": "user", "content": "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"}])
run("aws secret glued unlabeled", [{"role": "user", "content": "here: wJalrXUtnFEMI/K7MDENG/bPxRfiCYzq9KEY12"}])
run("json escaped quote", [{"role": "user", "content": '{\\"password\\": \\"Hunter2Zq9xx\\"}'}])
run("yaml password unquoted then comment", [{"role": "user", "content": "password: Hunter2Zq9xx # prod"}])
run("password: value then prose", [{"role": "user", "content": "password: Hunter2Zq9xx and it fails"}])
run("ENV with export", [{"role": "user", "content": "export DB_PASSWORD=Hunter2Zq9xx"}])
run("url-encoded dburl pw", [{"role": "user", "content": "postgres://u:Hun%2Fter2@db.example.com/x"}])  # rameau-scan: allow
run("key=value with semicolon", [{"role": "user", "content": "Password=Hunter2Zq9xx;Server=x"}])
run("conn string Pwd=", [{"role": "user", "content": "Server=x;User Id=sa;Pwd=Hunter2Zq9xx;"}])
run("identifier-shaped literal", [{"role": "user", "content": "DB_PASSWORD=my_pass_1"}])
run("sk-ant short", [{"role": "user", "content": "sk-ant-" + "a" * 19}])
run("anthropic admin key", [{"role": "user", "content": "sk-ant-admin01-" + "Zq9" * 10}])
run("google oauth ya29", [{"role": "user", "content": "ya29." + "a0AfH6SMB" * 5}])
run("npm token", [{"role": "user", "content": "npm_" + "Zq9a" * 9}])
run("groq/ openrouter sk-or", [{"role": "user", "content": "sk-or-v1-" + "ab12" * 16}])
run("gh token in url", [{"role": "user", "content": "https://x-access-token:" + "ghs_" + "Zq9a" * 9 + "@github.com/o/r"}])
os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "  OFF "
run("ENFORCE='  OFF ' (documented override)", [{"role": "user", "content": SK}])
os.environ["BIFROST_EGRESS_LEAK_ENFORCE"] = "disabled"
run("ENFORCE='disabled'", [{"role": "user", "content": SK}])
