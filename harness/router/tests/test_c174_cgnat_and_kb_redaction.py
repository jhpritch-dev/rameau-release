# SPDX-License-Identifier: Apache-2.0
"""C174: egress_guard PRIVIP covers the carrier-grade NAT block (CGNAT). R12: subtask_graph _KB_REDACTIONS covers the 172.16-31 private block.
Each with boundary negatives so a widened-to-everything pattern cannot pass."""
import egress_guard
import subtask_graph

PRIVIP = {k: rx for k, rx, *_ in egress_guard._PATTERNS}["PRIVIP"]  # rc4: entries are 4-tuples


def test_privip_covers_cgnat():
    for ip in ("100.64.0.1", "100.101.2.3", "100.88.17.40", "100.120.5.66", "100.127.255.254"):  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
        assert PRIVIP.search(ip), ip


def test_privip_cgnat_boundaries():
    for ip in ("100.63.255.255", "100.128.0.1", "100.1.2.3", "8.8.8.8"):
        assert not PRIVIP.search(ip), ip


def test_privip_rfc1918_unchanged():
    for ip in ("10.0.0.1", "192.168.7.20", "172.16.0.1", "172.31.255.254"):  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
        assert PRIVIP.search(ip), ip
    for ip in ("172.15.0.1", "172.32.0.1"):
        assert not PRIVIP.search(ip), ip


def test_sanitize_outbound_masks_a_tailscale_address():
    out, mapping = egress_guard.sanitize_outbound("ssh to 100.101.2.3 now")  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
    assert "100.101.2.3" not in out and "100.101.2.3" in mapping.values()  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape


def _redact(text):
    for rx, repl in subtask_graph._KB_REDACTIONS:
        text = rx.sub(repl, text)
    return text


def test_kb_redaction_covers_172_16_12():
    for ip in ("172.16.0.1", "172.20.4.5", "172.31.255.254"):  # rameau-scan: allow -- test fixture: the filter/redaction must detect this shape
        assert ip not in _redact("host " + ip + " here"), ip


def test_kb_redaction_boundaries():
    for ip in ("172.15.0.1", "172.32.0.1"):
        assert ip in _redact("host " + ip + " here"), ip
