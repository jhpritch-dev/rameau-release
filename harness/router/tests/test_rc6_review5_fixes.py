# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc6): the fifth review's findings, each with a test that can fail.

B1  the mask and the leak check skipped values nested past depth 32, so under every documented override
    (X-Bifrost-Egress: cloud on a direct cloud address, an exempt source, the filter off) a credential
    nested ~30 levels deep reached a cloud tier                         -> test_depth_*
S1  credential VALUES were read too widely: code (await getToken(), response.token, ${{ secrets.X }},
    $(cmd), 'Bearer ' + t) and bare digests held, and with the leak check on by default that was a 503
                                                                        -> FALSE_POSITIVE_CORPUS (gate: 0 holds,
                                                                           0 mask changes), TRUE_POSITIVE rows
S2  an empty or partly empty X-Bifrost-Egress value read as "no directive" -> test_header_empty_*
NIT provider formats ya29. / npm_ / sk-or-v1-                            -> PROVIDER rows

Every secret-shaped value is ASSEMBLED at runtime: no key-shaped literal sits in this file.
"""
import hashlib
import json
import pathlib

import pytest

import egress_guard
import egress_shapes
import main
import privacy_filter as pf
from test_rc3_egress_matrix import OK_BODY, matrix_rig  # noqa: F401  (fixture)
from test_rc4_review3_fixes import _env_paste, _fake
from test_rc5_review4_fixes import HOLDS as RC5_HOLDS

ROOT = pathlib.Path(__file__).resolve().parents[3]
REAL_DISPATCH = main.dispatch_to_tier
SK = "sk-" + "ant-" + "api03-" + _fake(30, "rc6sk")
PW = "Zq7" + _fake(7, "rc6pw")
DOTTED = "Sum" + "mer2024" + "." + "Pass"
HEX64 = hashlib.sha256(b"rc6 digest fixture").hexdigest()
HEX40 = hashlib.sha1(b"rc6 commit fixture").hexdigest()
HEX32 = hashlib.md5(b"rc6 md5 fixture").hexdigest()


def _kinds(text):
    return pf.private_kinds([{"role": "user", "content": text}])


def _masked(text):
    return egress_guard.sanitize_outbound(text, kinds=egress_guard._SECRET_KINDS)[0]


def _nest(depth, leaf):
    v = leaf
    for _ in range(depth):
        v = {"a": v}
    return v


def _nest_list(depth, leaf):
    v = leaf
    for _ in range(depth):
        v = [v]
    return v


def test_shared_modules_are_byte_identical_in_both_trees():
    for name in ("privacy_filter.py", "egress_shapes.py"):
        a = (ROOT / "harness" / "router" / name).read_bytes()
        b = (ROOT / "services" / "router" / name).read_bytes()
        assert a == b, name


# ---------------------------------------------------------------------------------------------------
# B1 -- depth: the walkers fail closed
# ---------------------------------------------------------------------------------------------------
def _tool_args_msgs(depth):
    return [{"role": "user", "content": "Design a distributed consensus protocol"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
             "function": {"name": "lookup", "arguments": _nest(depth, {"k": SK})}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            {"role": "user", "content": "continue"}]


def _gate(messages, tools=None):
    """('refused', kinds) or ('sent', payload_json)."""
    try:
        m2, t2, _n, _rep = egress_guard.gate_cloud_payload(messages, tools)
    except egress_guard.EgressLeakRefused as e:
        return "refused", e.kinds
    return "sent", json.dumps([m2, t2])


SHAPES = {
    "tool-args": lambda d: (_tool_args_msgs(d), None),
    "content-lists": lambda d: ([{"role": "user", "content": _nest_list(d, SK)}], None),
    "tools-schema": lambda d: ([{"role": "user", "content": "hi"}],
                               [{"type": "function", "function": {"name": "f", "parameters": _nest(d, {"d": SK})}}]),
}


@pytest.mark.parametrize("depth", list(range(28, 41)))
@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.parametrize("enforce", ["1", "0"])
def test_depth_never_sends_the_secret(shape, depth, enforce, monkeypatch):
    """Past the walk limit the payload is REFUSED (SCAN_ERROR) -- with the leak check on or off; below it the
    secret is masked. Never sent in the clear (before rc6: sent at depth >= 29 for tool args)."""
    monkeypatch.setenv("BIFROST_EGRESS_LEAK_ENFORCE", enforce)
    msgs, tools = SHAPES[shape](depth)
    verdict, detail = _gate(msgs, tools)
    if verdict == "refused":
        assert detail == ["SCAN_ERROR"], detail
    else:
        assert SK not in detail


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_depth_control_shallow_is_masked_and_sent(shape):
    msgs, tools = SHAPES[shape](3)
    verdict, detail = _gate(msgs, tools)
    assert verdict == "sent" and SK not in detail and "__BIFROST_SECRET_" in detail


def test_depth_deep_payload_is_refused_not_masked():
    assert _gate(*SHAPES["tool-args"](40)) == ("refused", ["SCAN_ERROR"])


@pytest.fixture
def depth_rig(matrix_rig, monkeypatch):
    """The real dispatch_to_tier; cloud backends record what they would have sent; local tiers fail."""
    sent = []

    async def _cloud(messages=None, *a, **kw):
        sent.append(json.dumps({"messages": messages, "tools": kw.get("tools")}, default=str))
        return json.loads(json.dumps(OK_BODY))

    async def _ollama(*a, **kw):
        raise RuntimeError("local down (rc6 depth rig)")

    monkeypatch.setattr(main, "dispatch_to_tier", REAL_DISPATCH)
    monkeypatch.setattr(main, "openai_compat_chat_completion", _cloud)
    monkeypatch.setattr(main, "anthropic_chat_completion", _cloud)
    monkeypatch.setattr(main, "ollama_chat_completion", _ollama)
    from fastapi.testclient import TestClient
    return TestClient(main.app, raise_server_exceptions=False), sent


OVERRIDES = [
    ("override+cloud", {"X-Tier-Override": "3-synthesis", "X-Bifrost-Egress": "cloud"}, {}),
    ("exempt-source", {"X-Bifrost-Source": "trusted"}, {"BIFROST_PRIVACY_EXEMPT_SOURCES": "trusted"}),
    ("filter-off", {}, {"BIFROST_PRIVACY_FILTER": "off"}),
]
BASE_H = {"X-Bifrost-Enrichment": "off", "X-Complexity-Hint": "COMPLEX"}


@pytest.mark.parametrize("depth", [3, 29, 33, 35, 40])
@pytest.mark.parametrize("name,headers,env", OVERRIDES)
def test_depth_chat_under_each_override(depth_rig, monkeypatch, name, headers, env, depth):
    c, sent = depth_rig
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    r = c.post("/v1/chat/completions", headers={**BASE_H, **headers},
               json={"model": "", "messages": _tool_args_msgs(depth), "stream": False})
    assert not [s for s in sent if SK in s], (name, depth, r.status_code)
    if depth == 3:      # CONTROL: the rig does send (masked) -- so the test can fail
        assert sent and r.status_code == 200, (name, r.status_code)
    else:               # held as unreadable: no cloud send at all; local tiers (down in this rig) or 503
        assert not sent and r.status_code in (502, 503), (name, depth, r.status_code, len(sent))


@pytest.mark.parametrize("depth", [3, 30, 35, 40])
def test_depth_messages_endpoint_tool_schema(depth_rig, monkeypatch, depth):
    c, sent = depth_rig
    monkeypatch.setenv("BIFROST_PRIVACY_FILTER", "off")
    body = {"model": "bifrost-auto", "max_tokens": 32, "stream": False,
            "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}],
            "tools": [{"name": "f", "description": "d", "input_schema": _nest(depth, {"description": SK})}]}
    r = c.post("/v1/messages", headers=BASE_H, json=body)
    assert not [s for s in sent if SK in s], (depth, r.status_code)
    if depth == 3:
        assert sent, r.status_code


# ---------------------------------------------------------------------------------------------------
# S1 -- false-positive budget: ordinary developer text, 0 holds and 0 mask changes
# ---------------------------------------------------------------------------------------------------
FALSE_POSITIVE_CORPUS = [
    # JavaScript / TypeScript
    "const token = await getToken();",
    "let token = await fetchToken(url)",
    "const password = await bcrypt.hash(pw, 10)",
    "const { token } = useAuth();",
    "token = 'Bearer ' + t",
    "headers.Authorization = `Bearer ${token}`",
    "apiKey: import.meta.env.VITE_API_KEY",
    "const apiKey = process.env.OPENAI_API_KEY;",
    "token: process.env.TOKEN",
    "accessToken = data.accessToken",
    "const secret = config.get('jwt.secret')",
    "if (!token) throw new Error('missing token')",
    "export const tokenizer = new Tokenizer();",
    "password: z.string().min(8)",
    "const [password, setPassword] = useState('')",
    "secret: new SecretValue(props.secretArn)",
    "token = localStorage.getItem('token')",
    "this.token = token ?? null;",
    "res.cookie('token', token, { httpOnly: true })",
    "const sessionToken = req.session.token",
    # Python
    "token = response.token",
    "password = hash_password(raw)",
    "password = input('pw: ')",
    "token = None",
    "token = new_token",
    "secret = secrets.token_hex(32)",
    "token = tokenizer.encode(text)",
    "token = next(tokens)",
    "api_key = os.environ['OPENAI_API_KEY']",
    "api_key=st.secrets['x']",
    "password = getpass.getpass()",
    "token = request.headers.get('Authorization')",
    "return {'token': token}",
    "self.api_key = api_key",
    "client = OpenAI(api_key=settings.OPENAI_API_KEY)",
    "max_tokens = 4096",
    "token_type = 'bearer'",
    "password_policy = PasswordPolicy(min_length=12)",
    "if user.check_password(password): login(user)",
    "secret_name = f'{env}-db-credentials'",
    "access_token = create_access_token(identity=user.id)",
    "token = jwt.encode(payload, key, algorithm='HS256')",
    "for token in doc: print(token.text)",
    # Go / Rust / Java
    'token := r.Header.Get("X")',
    "password, err := reader.ReadString('\\n')",
    "secret := os.Getenv(\"APP_SECRET\")",
    'let token = env::var("TOKEN").expect("TOKEN unset");',
    "String password = System.getenv(\"DB_PASSWORD\");",
    "private final String apiKey = properties.getApiKey();",
    # shell
    "PASSWORD=$(openssl rand -hex 16)",
    "TOKEN=`cat /run/secrets/token`",
    "export GITHUB_TOKEN=$GH_TOKEN",
    "kubectl config set-credentials admin --token=$TOKEN",
    "aws configure set aws_secret_access_key $KEY",
    "read -s -p 'Password: ' password",
    "echo \"token is ${TOKEN:0:4}...\"",
    "docker login -u ci --password-stdin < token.txt",
    "git log --oneline -5",
    "sha256sum dist/*.tar.gz",
    # YAML / CI
    "password: ${{ secrets.DB_PASSWORD }}",
    "      GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
    "      token: ${{ secrets.NPM_TOKEN }}",
    "      api-key: ${{ secrets.API_KEY }}",
    "    secrets: inherit",
    "password: !Ref DbPassword",
    '"password": "{{ .Values.pw }}"',
    "password: {{ db_password }}",
    "  password: ${DB_PASSWORD}",
    "  password: ${ DB_PASSWORD }",
    "token: <your-token>",
    "api_key: changeme",
    "secretKeyRef:\n  name: db-secret\n  key: password",
    "valueFrom:\n  secretKeyRef:\n    name: api\n    key: token",
    "kind: Secret\ntype: Opaque",
    # Dockerfile / compose / k8s
    "ARG NPM_TOKEN",
    "RUN --mount=type=secret,id=npmrc npm ci",
    "ENV PASSWORD_FILE=/run/secrets/db_password",
    "environment:\n  - POSTGRES_PASSWORD_FILE=/run/secrets/pg",
    "FROM python:3.11-slim",
    "image: nginx:1.27",
    # SQL
    "SELECT id, password_hash FROM users WHERE email = ?",
    "ALTER TABLE users ADD COLUMN reset_token TEXT;",
    "UPDATE tokens SET revoked = true WHERE token = $1",
    "CREATE INDEX idx_token ON sessions(token);",
    # logs / hashes / git
    HEX64 + "  ubuntu-24.04.iso",
    "Digest: sha256:" + HEX64,
    "Digest: " + HEX64,
    "docker image id " + HEX64,
    "commit " + HEX40,
    "Merge: " + HEX40[:7] + " " + HEX40[7:14],
    "md5 " + HEX32 + " archive.zip",
    "checksum=" + HEX64,
    "uuid 550e8400e29b41d4a716446655440000 found",
    "request_id=" + HEX32 + " status=200",
    "2026-12-01T10:00:00Z INFO token refreshed for client=web",
    "WARN invalid token: signature has expired",
    "ERROR: password authentication failed for user \"app\"",
    "pip install torch==2.1.0+cu118",
    "npm install jsonwebtoken@9.0.2",
    # prose and docs
    "Token: abc is not valid -- why?",
    "the password is required",
    "password: my dog ate it",
    "Reset your password from the settings page.",
    "Rotate the API key every 90 days.",
    "Never commit a secret to git.",
    "How do I refresh an OAuth access token?",
    "password=password",
    "password=pass",
    "token=42",
    "nextPageToken handling in the paginator",
    # the reviewer's filter probe (review 5): a double-quoted shell substitution and a prefixed placeholder
    'AUTH_TOKEN="$(cat /run/secrets/token)"',
    "AUTH_TOKEN=\"`cat /run/secrets/token`\"",
    "api_key: sk-xxxxxxxx",
    "OPENAI_API_KEY=sk-proj-****",
]


def test_false_positive_corpus_size():
    assert len(FALSE_POSITIVE_CORPUS) >= 100, len(FALSE_POSITIVE_CORPUS)


@pytest.mark.parametrize("text", FALSE_POSITIVE_CORPUS)
def test_false_positive_corpus_does_not_hold(text):
    assert _kinds(text) == [], (text, _kinds(text))


@pytest.mark.parametrize("text", FALSE_POSITIVE_CORPUS)
def test_false_positive_corpus_is_not_masked(text):
    assert _masked(text) == text


@pytest.mark.parametrize("text", FALSE_POSITIVE_CORPUS)
def test_false_positive_corpus_passes_the_leak_check(text):
    assert pf.credential_kinds([{"role": "user", "content": text}]) == []


# ---------------------------------------------------------------------------------------------------
# S1 -- true positives still hold and are fully masked
# ---------------------------------------------------------------------------------------------------
PROVIDER = [
    ("ya29." + _fake(40, "ya29"), "SECRET"),
    ("npm_" + _fake(36, "npm6"), "SECRET"),
    ("sk-or-v1-" + _fake(64, "orv1", "0123456789abcdef"), "SECRET"),
]
TRUE_POSITIVES = [
    ("password=" + PW, PW),
    ('password: "' + PW + '"', PW),
    ("DB_PASSWORD=" + PW, PW),
    ("export DB_PASSWORD=" + PW + " && ./run.sh", PW),
    ('{"password": "' + PW + '"}', PW),
    ('{\\"password\\": \\"' + PW + '\\"}', PW),            # JSON escaped inside a string
    ("password=" + DOTTED, DOTTED),                       # a literal with a dot (Summer2024.Pass shape)
    ("clientSecret: '" + PW + "'", PW),
    ("const apiKey = '" + PW + "';", PW),
    ("token = '" + PW + "'", PW),
    ("Authorization: Bearer " + _fake(32, "rc6b"), None),
    ("api key " + HEX32, HEX32),
    ("signing secret: " + HEX64, HEX64),
    ("x-api-key " + HEX64, HEX64),
    ("the key is " + HEX64, HEX64),
    ("GITHUB_TOKEN=" + HEX40, HEX40),
    ("AUTH_TOKEN='$(" + PW + "'", "$(" + PW),          # single quotes: the shell does not substitute
    ("api_key: sk-" + PW, "sk-" + PW),                  # a prefix over a real value is not a placeholder
] + [(t, None) for t, _k in PROVIDER]


@pytest.mark.parametrize("text,value", TRUE_POSITIVES)
def test_true_positives_hold(text, value):
    assert set(_kinds(text)) & set(egress_guard._SECRET_KINDS), (text, _kinds(text))


@pytest.mark.parametrize("text,value", TRUE_POSITIVES)
def test_true_positives_are_fully_masked(text, value):
    out = _masked(text)
    assert out != text
    if value:
        assert value not in out, out


@pytest.mark.parametrize("text,kind", PROVIDER)
def test_provider_formats_rc6(text, kind):
    assert kind in _kinds(text)


@pytest.mark.parametrize("text,kind", RC5_HOLDS)
def test_rc5_rows_still_hold(text, kind):
    assert kind in _kinds(text), (text, _kinds(text))


def test_env_paste_still_held_and_masked():
    text, values = _env_paste()
    assert _kinds(text)
    out = _masked(text)
    assert not [v for v in values if v in out]


def test_true_positive_rate_report():
    """Prints both rates for the record; asserts the budget (100% TP, 0 FP)."""
    tp = sum(1 for t, _v in TRUE_POSITIVES if _kinds(t))
    fp = sum(1 for t in FALSE_POSITIVE_CORPUS if _kinds(t))
    print("\nRC6 RATES: true positives held %d/%d; false positives held %d/%d"
          % (tp, len(TRUE_POSITIVES), fp, len(FALSE_POSITIVE_CORPUS)))
    assert tp == len(TRUE_POSITIVES) and fp == 0


# ---------------------------------------------------------------------------------------------------
# S2 -- an explicitly present but empty / partly empty directive fails closed
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value,expect", [
    ("", "local"), (" ", "local"), (",", "local"), ("cloud,", "local"), ("cloud, ", "local"),
    (",cloud", "local"), ("cloud,cloud", "cloud"), ("cloud", "cloud"), (None, None),
])
def test_header_empty_values_directive(value, expect):
    assert pf.directive(value) == expect


class _H:
    def __init__(self, *vals):
        self._v = list(vals)

    def getlist(self, name):
        return list(self._v) if name.lower() == "x-bifrost-egress" else []

    def get(self, name, default=None):
        vals = self.getlist(name)
        return vals[0] if vals else default


@pytest.mark.parametrize("vals,expect", [
    (("cloud", ""), "local"), (("", "cloud"), "local"), (("",), "local"), (("cloud", "cloud"), "cloud"),
])
def test_header_empty_field_among_several(vals, expect):
    assert pf.directive(pf.egress_header(_H(*vals))) == expect


def test_header_empty_forwarded_as_local():
    assert pf.forward_headers(_H("cloud", "")) == {"X-Bifrost-Egress": "local"}
    assert pf.forward_headers(_H("cloud")) == {"X-Bifrost-Egress": "cloud"}


@pytest.mark.parametrize("hdrs", [
    [("X-Bifrost-Egress", "cloud"), ("X-Bifrost-Egress", "")],
    [("X-Bifrost-Egress", "")],
    [("X-Bifrost-Egress", ",")],
    [("X-Bifrost-Egress", "cloud,")],
])
def test_header_empty_on_the_cascade_never_reaches_cloud(depth_rig, hdrs):
    c, sent = depth_rig
    r = c.post("/v1/chat/completions", headers=list(BASE_H.items()) + hdrs,
               json={"model": "", "stream": False,
                     "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}]})
    assert not sent and r.status_code in (502, 503), (hdrs, r.status_code)


def test_header_control_no_header_reaches_cloud(depth_rig):
    c, sent = depth_rig
    r = c.post("/v1/chat/completions", headers=BASE_H,
               json={"model": "", "stream": False,
                     "messages": [{"role": "user", "content": "Design a distributed consensus protocol"}]})
    assert sent and r.status_code == 200
