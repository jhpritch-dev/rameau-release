# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc4: the third review's findings, one test (or table) per finding, each able to fail.

B1  the A2A loopback dropped X-Bifrost-Egress            -> test_rc3_egress_matrix.py "a2a" cells, and below
B2  the filter missed the commonest credential pastes    -> the .env paste (held AND masked), the per-shape table
S1  KB enrichment was added after the hold decision      -> test_kb_chunk_with_private_material_is_held
S2  a held prompt went to web search                     -> test_held_request_gets_no_web_search
S3  AUTOPILOT tool-loop legs skipped the graph hold      -> test_cloud_leg_refusal_*, test_tool_loop_branch_*
S4  one hold response on every path                      -> test_hold_503_shape_*
NIT directive fail-closed, fixtures, finish on a cut stream, admin-key isolation (that file), cloud-tier
    definition                                           -> below

Every secret-shaped value is ASSEMBLED at runtime (see _fake): no key-shaped literal sits in this file,
so the repo's secret scanners stay meaningful.
"""
import ast
import asyncio
import hashlib
import json
import pathlib

import pytest

import egress_guard
import egress_shapes
import main
import privacy_filter as pf
import subtask_graph as sg
from config import Tier
from test_c169_egress_hold import CLEAN, OK_BODY, PRIVATE, _env  # noqa: F401  (fixture)
from test_rc3_egress_matrix import _is_cloud, matrix_rig  # noqa: F401  (fixture)

ROOT = pathlib.Path(__file__).resolve().parents[3]
_B62 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _fake(n: int, seed: str, alphabet: str = _B62) -> str:
    """n pseudo-random characters, deterministic per seed -- high-entropy-looking, never a real key."""
    out, i = [], 0
    while len(out) < n:
        for b in hashlib.sha256(f"{seed}:{i}".encode()).digest():
            out.append(alphabet[b % len(alphabet)])
        i += 1
    return "".join(out[:n])


def _kinds(text: str) -> list[str]:
    return pf.private_kinds([{"role": "user", "content": text}])


# ---------------------------------------------------------------------------------------------------
# B2 -- a realistic pasted .env: HELD, and under an explicit cloud override every secret is MASKED
# ---------------------------------------------------------------------------------------------------
def _env_paste():
    secrets = {
        "OPENAI_API_KEY": "sk-" + "proj-" + _fake(48, "oa"),
        "ANTHROPIC_API_KEY": "sk-" + "ant-" + "api03-" + _fake(40, "an"),
        "DB_PASSWORD": "Sup3r" + "S3cret" + "Pw!",
        "POSTGRES_PASSWORD": "pg" + _fake(14, "pg"),
        "AWS_ACCESS_KEY_ID": "AK" + "IA" + _fake(16, "ak", "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"),
        "AWS_SECRET_ACCESS_KEY": _fake(40, "aws"),
        "SLACK_BOT_TOKEN": "xo" + "xb-" + _fake(12, "s1", "0123456789") + "-" + _fake(24, "s2"),
        "GITHUB_TOKEN": "github_" + "pat_" + _fake(40, "gh"),
        "GOOGLE_API_KEY": "AI" + "za" + _fake(35, "gg"),
        "HF_TOKEN": "hf" + "_" + _fake(34, "hf"),
        "STRIPE_SECRET_KEY": "sk" + "_live_" + _fake(24, "st"),
        "client_secret": _fake(32, "cs"),
        "JWT_SIGNING_KEY": _fake(32, "jw"),
        "passphrase": "correct-horse-" + _fake(8, "pp"),
    }
    db_pw = "Hunt" + "er2" + _fake(6, "db")
    redis_pw = "r3d" + _fake(10, "rd")
    lines = [
        "# orders-api local config -- please help me fix the connection error",
        "APP_NAME=orders-api",
        "DEBUG=false",
        "PORT=8080",
        "LOG_LEVEL=info",
        "MAX_TOKENS=4096",
        "TOKEN_TYPE=bearer",
    ]
    for k, v in secrets.items():
        sep = ": " if k in ("client_secret", "passphrase", "POSTGRES_PASSWORD") else "="
        lines.append(f"{k}{sep}{v}")
    lines.append(f"DATABASE_URL=postgres://orders:{db_pw}@db.example.com:5432/orders")  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    lines.append(f"REDIS_URL=redis://:{redis_pw}@cache.example.com:6379/0")
    lines.append("FEATURE_FLAGS=checkout,refunds")
    values = list(secrets.values()) + [db_pw, redis_pw]
    return "\n".join(lines), values


def test_env_paste_is_held():
    text, _ = _env_paste()
    kinds = _kinds(text)
    assert {"SECRET", "KEYVALUE", "DBURL"} <= set(kinds), kinds
    assert pf.egress_decision([{"role": "user", "content": text}], "", None)


def test_env_paste_every_secret_is_masked_on_the_way_to_a_cloud_tier(monkeypatch):
    """The cloud override (X-Bifrost-Egress: cloud on a direct address) lets a request leave -- the mask is
    then the last line. Drive the REAL dispatch choke point and read what the cloud backend received."""
    text, values = _env_paste()
    got = {}

    async def _anthropic(messages, **kw):
        got["messages"] = messages
        return json.loads(json.dumps(OK_BODY))
    monkeypatch.setattr(main, "anthropic_chat_completion", _anthropic)
    asyncio.run(main.dispatch_to_tier(Tier.T3_CLAUDE, [{"role": "user", "content": text}],
                                      stream=False, temperature=0.0, max_tokens=64))
    sent = json.dumps(got["messages"])
    leaked = [v for v in values if v in sent]
    assert leaked == [], f"{len(leaked)} of {len(values)} secret values reached the cloud backend unmasked"
    # CONTROL: the ordinary lines survive -- the mask did not just blank the paste
    for keep in ("APP_NAME=orders-api", "MAX_TOKENS=4096", "TOKEN_TYPE=bearer", "FEATURE_FLAGS=checkout,refunds"):
        assert keep in sent, keep
    assert sum(sent.count("__BIFROST_") for _ in [0]) >= len(values)


def test_env_paste_mask_control_the_old_patterns_miss_it():
    """The test can fail: masked with ONLY rc3's SECRET/BEARER/JWT/HEXSECRET shapes, most values cross."""
    text, values = _env_paste()
    old_secret = egress_shapes.re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{16,}"
                                          r"|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b")
    masked = old_secret.sub("__X__", text)
    assert sum(1 for v in values if v in masked) >= 8


# ---------------------------------------------------------------------------------------------------
# B2 -- per shape: each reviewer row HOLDS; ordinary code beside it does NOT
# ---------------------------------------------------------------------------------------------------
def _holds_rows():
    return [
        ("OPENAI_API_KEY=" + "sk-" + "proj-" + _fake(40, "r1"), "SECRET"),
        ("key: " + "sk-" + "svcacct-" + _fake(40, "r2"), "SECRET"),
        ("export DB_PASSWORD=Sup3r" + "S3cretPw!", "KEYVALUE"),
        ("POSTGRES_PASSWORD: " + "pg" + _fake(12, "r3"), "KEYVALUE"),
        ("AWS_SECRET_ACCESS_KEY=" + _fake(40, "r4"), "KEYVALUE"),
        ("SLACK_BOT_TOKEN=" + "xo" + "xb-" + _fake(20, "r5"), "SECRET"),
        ("client_secret: " + _fake(30, "r6"), "KEYVALUE"),
        ("passphrase: correct horse " + _fake(6, "r7"), None),          # the value is cut at the space
        ("token " + "github_" + "pat_" + _fake(40, "r8"), "SECRET"),
        ("maps key " + "AI" + "za" + _fake(35, "r9"), "SECRET"),
        ("hub " + "hf" + "_" + _fake(34, "r10"), "SECRET"),
        ("stripe " + "sk" + "_live_" + _fake(24, "r11"), "SECRET"),
        ("stripe " + "rk" + "_live_" + _fake(24, "r12"), "SECRET"),
        ("gitlab " + "glp" + "at-" + _fake(20, "r13"), "SECRET"),
        ("Authorization: Basic " + _fake(24, "r14"), "AUTHHEADER"),
        ("Authorization: Token " + _fake(30, "r15"), "AUTHHEADER"),
        ("-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n" + _fake(40, "r16") + "\n-----END PGP PRIVATE KEY BLOCK-----", "PEM"),
        ("mysql://root:" + "Hunt" + "er2" + _fake(4, "r17") + "@10.0.0.5/app", "DBURL"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("ASIA" + _fake(16, "r18", "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567") + " is the session key id", "SECRET"),
        ("password=" + "Summer2024" + ".Pass", "KEYVALUE"),
        ("password=$ecret" + "Pass99", "KEYVALUE"),
        ("link-local peer 169.254.10.20 answered", "PRIVIP"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("ssh build-01.internal", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("printer at nas-2.local", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("git.corp hosts the repo", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        # the rest of the README table's "catches" column, so no row of it is untested
        ("admin " + "sk-" + "admin-" + _fake(30, "r19"), "SECRET"),
        ("stripe " + "sk" + "_test_" + _fake(24, "r20"), "SECRET"),
        ("oauth " + "gh" + "o_" + _fake(36, "r21"), "SECRET"),
        ("legacy " + "sk-" + _fake(40, "r22"), "SECRET"),
        ("router.lan answers", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("wiki.intranet is down", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("nas.home.arpa is full", "INTERNALHOST"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("-----BEGIN EC " + "PRIVATE KEY-----", "PEM"),
        ("-----BEGIN ENCRYPTED " + "PRIVATE KEY-----", "PEM"),
        ("-----BEGIN " + "PRIVATE KEY-----", "PEM"),
        ("curl -H 'Bearer " + _fake(24, "r23") + "'", "BEARER"),
        ("peer 100.101.2.3 is up", "CGNAT"),  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
        ("ula fd12:3456:789a::1 replied", "PRIVIP6"),
        (r"open \\fileserver\finance\q3.xlsx", "UNCPATH"),
        ("ls /home/alice/src", "NIXPATH"),  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
        (r"C:\Users\alice\notes.txt", "WINPATH"),  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
        ("c:/users/alice/notes.txt", "WINPATH"),  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
        ('{"api-key": "' + _fake(24, "r24") + '"}', "KEYVALUE"),
        ("redis://:" + "r3d" + _fake(10, "r25") + "@cache:6379", "DBURL"),
    ]


@pytest.mark.parametrize("text,kind", _holds_rows(), ids=[f"{i}-{k}" for i, (_, k) in enumerate(_holds_rows())])
def test_review3_credential_and_host_rows_hold(text, kind):
    # v1.1.0 (rc5, review 4 NIT): iterate the rows themselves, so a row added to the table is a test
    kinds = _kinds(text)
    assert kinds, (text[:40], kinds)
    if kind:
        assert kind in kinds, (text[:40], kinds)


PASSES = [
    # ordinary code and docs that sit next to credentials in real prompts
    "max_tokens=4096",
    "token_type: bearer",
    "password_policy: strict-mode",
    "secret_name: orders-db-credentials",
    'api_key = os.environ["OPENAI_API_KEY"]',
    "TOKEN_LIMIT=100000",
    "password=password",
    "password: ********",
    'password="${DB_PASSWORD}"',
    "pwd: /var/www",
    "local = threading.local()",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "value = self.internal.cache",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "the fd00:: prefix is unique-local, as is fc00::/7",
    "ls /Users/me/project and /Users/Shared/tmp",  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
    "commit by jane@users.noreply.github.com",
    "write to alice@example.com",
    "postgres://user:${DB_PASSWORD}@db:5432/app",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "git clone git@github.com:org/repo.git",
    "pip install numpy==10.1.2.3",  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    "released as v10.1.2.3 today",
    "commit 3f2a9c1e5b7d4f6a8c0e2b4d6f8a0c2e4b6d8f0a",
    "image@sha256:" + "a" * 64,
    "ls /home/user/.bashrc and C:\\Users\\Public\\Desktop",  # rameau-scan: allow user-home-path -- test fixture: a synthetic filter input, not a real host or path
    "write to bob@mail.test and ops@corp.example",
    "token = useToken()",
    "secret = cfg.secret",
]


def test_holds_rows_floor():
    # a FLOOR, not a pin: the table grows; it must never shrink below rc4's 44 rows
    assert len(_holds_rows()) >= 44


@pytest.mark.parametrize("text", PASSES)
def test_ordinary_text_passes(text):
    assert _kinds(text) == [], (text, _kinds(text))


# Known misses -- documented in the README table. Pinned so the table cannot drift from the code.
KNOWN_MISSES = [
    "cat ~/notes/clients.txt",                 # a home-relative path names nobody
    "check /root/app/config.yaml",             # root's home, likewise
    r"open D:\Projects\acme\plan.docx",        # a Windows path outside \Users\
    "DB_PASSWORD=my_pass_1",                   # a literal shaped like an identifier reads as code
    "foo@bar.baz",                             # an address on an unknown TLD looks like a real one -- HOLDS
]


def test_known_misses_are_what_the_readme_says():
    assert [_kinds(t) for t in KNOWN_MISSES[:4]] == [[], [], [], []]
    assert _kinds(KNOWN_MISSES[4]) == ["EMAIL"]       # documented false positive, not a miss


# ---------------------------------------------------------------------------------------------------
# NIT -- the directive fails closed: anything but `cloud` is local
# ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value,expect", [
    ("local", "directed:local"), ("Local", "directed:local"), (" LOCAL ", "directed:local"),
    ("local, cloud", "directed:local"), ("local-only", "directed:local"), ("lcoal", "directed:local"),
    ("cloud", None), ("CLOUD", None), ("", "directed:local"), (None, None),   # rc6: present-but-empty holds
])
def test_directive_fails_closed(value, expect):
    assert pf.egress_decision([{"role": "user", "content": CLEAN}], "", value) == expect


# ---------------------------------------------------------------------------------------------------
# B1 -- the A2A loopback carries the headers (unit), plus the matrix cells
# ---------------------------------------------------------------------------------------------------
def test_forward_headers_carries_the_privacy_headers_only():
    h = {"X-Bifrost-Egress": "local", "X-Bifrost-Source": "ci", "Authorization": "x", "Cookie": "y"}
    assert pf.forward_headers(h) == {"X-Bifrost-Egress": "local", "X-Bifrost-Source": "ci"}
    assert pf.forward_headers({}) == {}


def test_every_internal_loopback_forwards_the_privacy_headers():
    """Every place the router re-sends a caller's request to itself must carry the directive. Found by
    searching for posts to the router's own address; a new one fails here until it is listed."""
    loopbacks = {"harness/router/main.py": "_a2a_message_send",
                 "harness/router/anthropic_adapter.py": "fwd_headers"}
    for rel, marker in loopbacks.items():
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert marker in src
        assert "X-Bifrost-Egress" in src, rel
    main_src = (ROOT / "harness/router/main.py").read_text(encoding="utf-8")
    assert main_src.count("127.0.0.1:{settings.port}") == 1, "a new self-loopback: forward the headers and list it"


def test_a2a_directed_local_never_reaches_cloud(matrix_rig):
    r = matrix_rig["post"]("INTERACTIVE", "a2a", False, CLEAN, {"X-Bifrost-Egress": "local"})
    assert not any(_is_cloud(c) for c in matrix_rig["called"]), (r.status_code, matrix_rig["called"])


def test_a2a_control_reaches_cloud_without_a_directive(matrix_rig):
    matrix_rig["post"]("INTERACTIVE", "a2a", False, CLEAN)
    assert any(_is_cloud(c) for c in matrix_rig["called"]), matrix_rig["called"]


# ---------------------------------------------------------------------------------------------------
# S1 / S2 -- enrichment: decided again after KB text is added; no web leg for a held request
# ---------------------------------------------------------------------------------------------------
@pytest.fixture
def enrich_rig(matrix_rig, monkeypatch):
    monkeypatch.setattr(main.settings, "search_enrichment_enabled", True, raising=False)
    monkeypatch.delenv("BIFROST_ENRICHMENT", raising=False)
    calls = {"kb": 0, "web": 0, "chunk": "background: the consensus layer uses Raft."}

    async def _kb(question, project=None, **kw):
        calls["kb"] += 1
        return [{"source": "notes.md", "text": calls["chunk"]}]

    async def _web(query, max_results=3, category=None, **kw):
        calls["web"] += 1
        return [{"title": "t", "url": "https://example.com/x", "content": "c"}]
    monkeypatch.setattr(main, "_query_kb_async", _kb)
    monkeypatch.setattr(main, "_searxng_search", _web)
    matrix_rig["enrich"] = calls
    return matrix_rig


ENRICH_ON = {"X-Bifrost-Enrichment": "on", "X-Bifrost-Project": "notes"}


def test_kb_chunk_with_private_material_is_held(enrich_rig):
    enrich_rig["enrich"]["chunk"] = "the primary is 10.20.30.40, password=" + "Hunt" + "er2" + _fake(6, "kb")  # rameau-scan: allow -- test fixture: a synthetic filter input, not a real host or path
    enrich_rig["post"]("INTERACTIVE", "cascade", False, CLEAN, ENRICH_ON)
    assert enrich_rig["enrich"]["kb"] == 1, "rig: KB enrichment did not run"
    assert not any(_is_cloud(c) for c in enrich_rig["called"]), enrich_rig["called"]


def test_kb_chunk_control_a_clean_chunk_still_reaches_cloud(enrich_rig):
    enrich_rig["post"]("INTERACTIVE", "cascade", False, CLEAN, ENRICH_ON)
    assert enrich_rig["enrich"]["kb"] == 1
    assert any(_is_cloud(c) for c in enrich_rig["called"]), enrich_rig["called"]


def test_held_request_gets_no_web_search(enrich_rig):
    enrich_rig["post"]("INTERACTIVE", "cascade", False, PRIVATE,
                       {"X-Bifrost-Enrichment": "on", "X-Web-Search": "true", "X-Bifrost-Project": "notes"})
    assert enrich_rig["enrich"]["kb"] == 1, "rig: the enrichment block did not open"
    assert enrich_rig["enrich"]["web"] == 0


def test_web_search_control_a_clean_request_searches(enrich_rig):
    enrich_rig["post"]("INTERACTIVE", "cascade", False, CLEAN,
                       {"X-Bifrost-Enrichment": "on", "X-Web-Search": "true", "X-Bifrost-Project": "notes"})
    assert enrich_rig["enrich"]["web"] == 1


# ---------------------------------------------------------------------------------------------------
# S3 -- one refusal function for both leg paths
# ---------------------------------------------------------------------------------------------------
def test_cloud_leg_refusal_holds_a_held_graph_and_passes_a_local_tier(monkeypatch):
    import airgap
    monkeypatch.setattr(airgap, "air_gapped", lambda: False)
    leg = [{"role": "user", "content": "Subtask 1: outline the module layout."}]
    sg.hold_graph_local("g-rc4", "directed:local")
    try:
        assert sg.cloud_leg_refusal("3-synthesis", leg, "g-rc4") == "graph_hold"
        assert sg.cloud_leg_refusal(Tier.T3_CLAUDE, leg, "g-rc4") == "graph_hold"
        assert sg.cloud_leg_refusal("2", leg, "g-rc4") is None          # a local leg is never refused here
    finally:
        sg.release_graph_hold("g-rc4")
    assert sg.cloud_leg_refusal("3-synthesis", leg, "g-rc4") is None    # CONTROL: released -> allowed
    assert sg.cloud_leg_refusal("3-synthesis", [{"role": "user", "content": PRIVATE}], None) == "privacy"


def test_tool_loop_branch_asks_the_same_refusal_before_entering_the_loop():
    src = (ROOT / "harness/router/subtask_graph.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            test_src = ast.get_source_segment(src, node.test) or ""
            if "_leg_should_use_tool_loop(" in test_src:
                found = True
                assert "cloud_leg_refusal(" in test_src, test_src
    assert found, "the leg tool-loop branch moved -- re-anchor this test"
    call_tier = ast.get_source_segment(src, next(
        n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_call_tier"))
    assert "cloud_leg_refusal(" in call_tier


def test_tool_loop_leg_on_a_held_graph_never_calls_the_cloud(monkeypatch):
    """Functional: with BIFROST_LEG_TOOL_LOOP=1 and a gateway URL, _leg_should_use_tool_loop is TRUE for a
    tool-capable cloud tier. The branch condition must still come out False for a held graph."""
    import airgap
    monkeypatch.setattr(airgap, "air_gapped", lambda: False)
    monkeypatch.setenv("BIFROST_LEG_TOOL_LOOP", "1")
    monkeypatch.delenv("BIFROST_TOOL_LOOP_DISABLE", raising=False)
    monkeypatch.setattr(sg.settings, "mcp_gateway_url", "http://gateway.invalid", raising=False)
    monkeypatch.setattr(sg, "_leg_should_use_tool_loop", lambda tier: True)
    leg = [{"role": "user", "content": "Subtask 1: outline the module layout."}]
    sg.hold_graph_local("g-rc4-tl", "privacy:WINPATH")
    try:
        enter = sg._leg_should_use_tool_loop("3-synthesis") and not sg.cloud_leg_refusal("3-synthesis", leg, "g-rc4-tl")
        assert enter is False
    finally:
        sg.release_graph_hold("g-rc4-tl")
    assert (sg._leg_should_use_tool_loop("3-synthesis")
            and not sg.cloud_leg_refusal("3-synthesis", leg, "g-rc4-tl")) is True   # CONTROL


# ---------------------------------------------------------------------------------------------------
# S4 -- one refusal shape
# ---------------------------------------------------------------------------------------------------
def test_hold_503_shape_chat_and_messages(matrix_rig, monkeypatch):
    monkeypatch.setattr(main, "get_cascade", lambda band: [Tier("3-claude")])
    r = matrix_rig["post"]("INTERACTIVE", "cascade", False, PRIVATE)
    assert r.status_code == 503 and r.json()["error"]["code"] == "EGRESS_HOLD_NO_LOCAL_TIER", r.text[:300]
    r = matrix_rig["post"]("INTERACTIVE", "messages", False, PRIVATE)
    assert r.status_code == 503, r.text[:300]
    assert r.json()["error"]["code"] == "EGRESS_HOLD_NO_LOCAL_TIER", r.text[:300]
    # CONTROL: nothing held + nothing local is the OLD outage answer, not a hold
    r = matrix_rig["post"]("INTERACTIVE", "messages", False, CLEAN)
    assert "EGRESS_HOLD" not in r.text


# ---------------------------------------------------------------------------------------------------
# NITs
# ---------------------------------------------------------------------------------------------------
def test_shared_modules_are_byte_identical_in_both_trees():
    for name in ("privacy_filter.py", "egress_shapes.py"):
        a = (ROOT / "harness/router" / name).read_bytes()
        b = (ROOT / "services/router" / name).read_bytes()
        assert a == b, name


def test_mask_is_never_narrower_than_the_hold():
    assert egress_shapes.CREDENTIAL_KINDS <= egress_guard._SECRET_KINDS


def test_a_tier_declared_on_a_cloud_machine_is_cloud(monkeypatch):
    import config
    fc = {"tiers": [{"tier": "x-hosted", "machine": "cloud", "type": "openai_compat"},
                    {"tier": "x-local", "machine": "box", "type": "ollama"}]}
    monkeypatch.setattr(config, "_load_fleet_config", lambda: fc)
    assert main._cloud_tier("x-hosted") is True
    assert main._cloud_tier("x-local") is False


def test_dockerignore_does_not_drop_the_shared_shapes_module():
    import fnmatch
    ign = (ROOT / "deploy/images/router/Dockerfile.dockerignore").read_text(encoding="utf-8")
    denies = [ln.strip()[3:] for ln in ign.splitlines() if ln.strip().startswith("**/")]
    assert not any(fnmatch.fnmatch("egress_shapes.py", p) for p in denies)
