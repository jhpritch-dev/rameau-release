# SPDX-License-Identifier: Apache-2.0
"""v1.1-rc2 (review SF2): 3-gemini is retired in the published router source, not only in the image.

v1.1 dropped 3-gemini's fleet_config.json entry but left it FIRST in the CLOUD_PLUS and CLOUD_ONLY
COMPLEX cascades, so every COMPLEX request in those modes made one guaranteed failed attempt
(KeyError in dispatch), logged an escalation and counted a cloud-breaker failure. The general
property is pinned, not just the one tier: every tier any cascade table names has a backend.
"""
import pytest

import arbiter
import autopilot_graph
import main
import review_prompts
from config import CASCADE_TABLES, ComplexityBand, Tier, get_tier_backends


def test_every_cascade_tier_has_a_backend():
    backends = get_tier_backends()
    missing = sorted({(m.value, b.value, t.value) for m, table in CASCADE_TABLES.items()
                      for b, tiers in table.items() for t in tiers if t not in backends})
    assert missing == []


def test_no_cascade_names_3_gemini():
    assert not [(m, b) for m, table in CASCADE_TABLES.items() for b, tiers in table.items()
                if Tier.T3_GEMINI in tiers]


def test_policy_planner_alias_and_reviewer_lists_drop_it():
    assert all("3-gemini" not in allowed for allowed in arbiter.MODE_TIER_POLICY.values())
    assert "3-gemini" not in autopilot_graph._ALL_TIER_STRINGS
    assert "bifrost-gemini" not in main._MODEL_ALIAS_TIER_PINS
    assert review_prompts.BAND_PROVIDER_MAP[ComplexityBand.COMPLEX] != "gemini"


def test_3_gemini_is_still_classified_cloud():
    # the enum stays so a user who re-adds the tier is still treated as cloud by every gate
    assert autopilot_graph._is_cloud_tier("3-gemini")
    assert main._cloud_tier("3-gemini")
