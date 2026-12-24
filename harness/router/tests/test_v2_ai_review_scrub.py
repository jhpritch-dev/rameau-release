# SPDX-License-Identifier: Apache-2.0
"""v1.2: the ai-review cloud request is scrubbed, and an empty model answer is a failure.

Runs .github/scripts/ai_review.py end to end with urllib.request.urlopen stubbed, and captures
the request body that would have been sent. Test inputs that look like addresses or tokens are
assembled at run time, so this file itself holds no literal of those shapes. Every defect case
has a CONTROL that must behave the same before and after the change.
"""
import io
import json
import pathlib
import sys
import urllib.request

SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[1] / ".github" / "scripts" / "ai_review.py"

# Built from parts so no scanner sees a literal of these shapes in this source.
PRIV_IP = ".".join(["192", "168", "7", "9"])
TOKEN = "ghp_" + "A1b2C3d4E5" * 4
EMAIL = "someone" + "@" + "example.invalid"
HOME = "/home/" + "realuser" + "/work"
MODPATH = "from settings" + ".local import X"   # a module path on a reserved suffix, not a host


def _run(monkeypatch, tmp_path, diff_body, env, answers):
    """Run the script. answers: list of response bodies (str) consumed in order, one per request.

    A str is the model's content; None means an empty content field.
    Returns (request_texts, review_markdown, failure_marker_exists, stdout).
    """
    sent, it = [], iter(answers)

    class _Resp:
        def __init__(self, body): self._b = body
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None):
        payload = json.loads(req.data.decode())
        sent.append(payload["messages"][1]["content"] + " ||model=" + payload["model"])
        c = next(it)
        return _Resp(json.dumps({"choices": [{"message": {"content": c if c is not None else ""},
                                              "finish_reason": "stop"}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("MODEL", "vendor/primary")
    monkeypatch.delenv("AI_REVIEW_SCRUB", raising=False)
    monkeypatch.delenv("AI_REVIEW_FALLBACK_MODELS", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("AI_REVIEW_DIR", str(tmp_path))
    (tmp_path / "pr.diff").write_text(
        "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+" + diff_body + "\n")
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        exec(compile(SCRIPT_PATH.read_text(), "ai_review.py", "exec"), {"__name__": "__main__"})
    except SystemExit:
        pass
    finally:
        sys.stdout = old
    rv = tmp_path / "review.md"
    return sent, (rv.read_text() if rv.exists() else ""), (tmp_path / "ai_review_failed").exists(), buf.getvalue()


# ---- the cloud request is scrubbed -------------------------------------------------------------

def test_cloud_request_carries_no_address_token_email_or_home_user(monkeypatch, tmp_path):
    body = "host=%s tok=%s mail=%s path=%s" % (PRIV_IP, TOKEN, EMAIL, HOME)
    sent, md, failed, out = _run(monkeypatch, tmp_path, body, {}, ["ok review"])
    assert len(sent) == 1
    for leak in (PRIV_IP, TOKEN, EMAIL, "realuser"):
        assert leak not in sent[0], "cloud request still carries a scrubbed shape"
    assert "<REDACTED:private-ip>" in sent[0]
    assert "<REDACTED:github-token>" in sent[0]
    assert "scrubbed for cloud" in out
    # counts only: the log line never carries a value
    assert PRIV_IP not in out and TOKEN not in out


def test_control_ordinary_code_is_sent_unchanged(monkeypatch, tmp_path):
    sent, _, _, out = _run(monkeypatch, tmp_path, "value = compute(a, b)  # plain code", {}, ["ok"])
    assert "value = compute(a, b)  # plain code" in sent[0]
    assert "<REDACTED" not in sent[0]
    assert "scrubbed for cloud" not in out


def test_control_scrub_off_sends_the_raw_diff(monkeypatch, tmp_path):
    sent, _, _, _ = _run(monkeypatch, tmp_path, "host=" + PRIV_IP, {"AI_REVIEW_SCRUB": "0"}, ["ok"])
    assert PRIV_IP in sent[0]


# ---- an empty answer is a failure, not a review ------------------------------------------------

def test_every_entry_empty_is_a_failure_with_a_marker(monkeypatch, tmp_path):
    sent, md, failed, _ = _run(monkeypatch, tmp_path, "x = 1",
                               {"AI_REVIEW_FALLBACK_MODELS": "vendor/second"}, [None, None])
    assert len(sent) == 2
    assert failed, "no failure marker: the check would be green with an empty review"
    assert "request failed" in md and "empty content" in md


def test_empty_then_good_falls_through_to_the_next_entry(monkeypatch, tmp_path):
    sent, md, failed, _ = _run(monkeypatch, tmp_path, "x = 1",
                               {"AI_REVIEW_FALLBACK_MODELS": "vendor/second"}, [None, "a real review"])
    assert [s.rsplit("||model=", 1)[1] for s in sent] == ["vendor/primary", "vendor/second"]
    assert not failed
    assert "model: vendor/second" in md and "a real review" in md


def test_control_good_first_answer_is_one_call_no_marker(monkeypatch, tmp_path):
    sent, md, failed, _ = _run(monkeypatch, tmp_path, "x = 1",
                               {"AI_REVIEW_FALLBACK_MODELS": "vendor/second"}, ["a real review"])
    assert len(sent) == 1 and not failed
    assert "model: vendor/primary" in md


# ---- scrubber v2: leaks the first version had --------------------------------------------------

def test_dotted_secret_value_is_redacted(monkeypatch, tmp_path):
    val = "abc" + ".def" + ".ghi9"
    sent, _, _, _ = _run(monkeypatch, tmp_path, 'password = "%s"' % val, {}, ["ok"])
    assert val not in sent[0]
    assert "<REDACTED:assigned-secret>" in sent[0]


def test_secret_that_merely_contains_a_placeholder_word_is_redacted(monkeypatch, tmp_path):
    val = "k8Zq3example9Vw2"
    sent, _, _, _ = _run(monkeypatch, tmp_path, "api_key = " + val, {}, ["ok"])
    assert val not in sent[0]


def test_internal_hostname_is_redacted(monkeypatch, tmp_path):
    host = "box1." + "home" + ".arpa"
    sent, _, _, _ = _run(monkeypatch, tmp_path, "url = http://%s:8080/x" % host, {}, ["ok"])
    assert host not in sent[0]
    assert "<REDACTED:internal-host>" in sent[0]


def test_control_code_references_and_module_paths_are_kept(monkeypatch, tmp_path):
    body = "api_key = settings.api_key ; token = os.environ[NAME] ; " + MODPATH
    sent, _, _, _ = _run(monkeypatch, tmp_path, body, {}, ["ok"])
    assert "api_key = settings.api_key" in sent[0]
    assert "token = os.environ[NAME]" in sent[0]
    assert MODPATH in sent[0]
