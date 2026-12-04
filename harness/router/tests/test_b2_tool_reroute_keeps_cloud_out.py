# SPDX-License-Identifier: Apache-2.0
"""B2 (v1.1 review): the tool-aware reroute must never re-add a tier an earlier gate removed.

The reroute rebuilds a tools-bearing request's cascade from the band's FULL tier list. The egress
hold (C169/C171), air-gap and an open cloud breaker all remove cloud tiers BEFORE it runs, so
without being told what they removed the rebuild put them straight back. The reviewer's probe,
reproduced end to end below: FRONTIER, a held (WINPATH) prompt, tools present, and the band's first
local tier tool-INCAPABLE -> the request was dispatched to a cloud tier.

Each end-to-end case has a CONTROL that differs only in the gate being off, and the control must
reach a cloud tier -- otherwise "no cloud tier dispatched" would pass on a rig that never offers one.
"""
import pytest

import main
from config import ComplexityBand, Tier
from test_c169_egress_hold import CLEAN, PRIVATE, rig, _env  # noqa: F401  (fixtures)

TOOLS = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}}}]


@pytest.fixture
def first_local_incapable(monkeypatch):
    """Make the band's local tiers tool-INCAPABLE and every cloud tier capable: the worst case,
    where the only tool-capable tiers in the band are the ones the gate removed."""
    def cap(tier):
        return True if tier.value.startswith("3-") else False
    monkeypatch.setattr(main, "_tier_tool_capability", cap)


def _cloud(dispatched):
    return [t for t in dispatched if t.startswith("3-")]


def test_control_unheld_tools_request_does_reach_cloud(rig, first_local_incapable):
    r = rig["post"](CLEAN, band="FRONTIER", tools=TOOLS)
    assert r.status_code == 200
    assert _cloud(rig["dispatched"]), rig["dispatched"]  # the rig CAN reach cloud: the case below is not vacuous


def test_held_tools_request_never_reaches_cloud_through_the_reroute(rig, first_local_incapable):
    r = rig["post"](PRIVATE, band="FRONTIER", tools=TOOLS)
    assert _cloud(rig["dispatched"]) == [], rig["dispatched"]
    assert r.status_code == 503
    # v1.1.0 (rc5, review 4 NIT): a HELD request with no tool-capable local tier answers with the hold's own
    # 503 (the code every other hold uses), not no_tool_capable_tier
    err = r.json()["error"]
    assert err["code"] == "EGRESS_HOLD_NO_LOCAL_TIER" and err["hold"] == "privacy"


def test_directed_local_tools_request_never_reaches_cloud(rig, first_local_incapable):
    r = rig["post"](CLEAN, band="FRONTIER", tools=TOOLS, headers={"X-Bifrost-Egress": "local"})
    assert _cloud(rig["dispatched"]) == [] and r.status_code == 503
    err = r.json()["error"]
    assert err["code"] == "EGRESS_HOLD_NO_LOCAL_TIER" and err["hold"] == "directed"


def test_held_tools_request_reroutes_to_a_capable_LOCAL_tier(rig, monkeypatch):
    # COMPLEX in WORKSHOP: first local tier incapable, a later local tier capable, cloud capable.
    first = main.get_cascade(ComplexityBand.COMPLEX)[0]
    assert not first.value.startswith("3-")

    def cap(tier):
        return False if tier == first else True
    monkeypatch.setattr(main, "_tier_tool_capability", cap)
    r = rig["post"](PRIVATE, band="COMPLEX", tools=TOOLS)
    assert r.status_code == 200, r.text
    assert rig["dispatched"] and _cloud(rig["dispatched"]) == [] and first.value not in rig["dispatched"]


def test_air_gap_survives_the_reroute(rig, first_local_incapable, monkeypatch):
    monkeypatch.setattr(main, "_air_gapped", lambda: True)
    r = rig["post"](CLEAN, band="FRONTIER", tools=TOOLS)
    assert _cloud(rig["dispatched"]) == [] and r.status_code == 503


def test_open_breaker_survives_the_reroute(rig, first_local_incapable, monkeypatch):
    monkeypatch.setattr(main.egress_guard.CLOUD_BREAKER, "allow_cloud", lambda *a, **k: False, raising=False)
    r = rig["post"](CLEAN, band="FRONTIER", tools=TOOLS)
    assert _cloud(rig["dispatched"]) == [] and r.status_code == 503


def test_breaker_is_asked_once_per_request(rig, first_local_incapable, monkeypatch):
    # allow_cloud() can hand out the single half-open probe; the fix must not ask it a second time.
    calls = []
    monkeypatch.setattr(main.egress_guard.CLOUD_BREAKER, "allow_cloud",
                        lambda *a, **k: calls.append(1) or True, raising=False)
    rig["post"](CLEAN, band="FRONTIER", tools=TOOLS)
    assert len(calls) == 1


# ---- unit: the allow predicate ------------------------------------------------------------------
def test_unit_allow_filters_the_rebuild(monkeypatch):
    monkeypatch.setattr(main, "_tier_tool_capability", lambda t: t.value.startswith("3-"))
    band = ComplexityBand.FRONTIER
    casc = [t for t in main.get_cascade(band) if not t.value.startswith("3-")]
    assert casc, "FRONTIER has a local tier in this mode"
    out, hdr, none = main.tool_aware_reroute(casc, band, True)
    assert any(t.value.startswith("3-") for t in out)          # the defect, unfiltered
    out, hdr, none = main.tool_aware_reroute(casc, band, True, allow=lambda t: not t.value.startswith("3-"))
    assert out == [] and none is True
