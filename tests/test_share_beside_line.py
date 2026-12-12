"""rev-r9 L7 and its siblings: a share printed beside a line it is compared
with never prints as the line itself. "39.0% … under the 39% line" in the
lender sentence, and the same class wherever a share sits beside its
threshold: the affordability warning's peak ("exceeds 32% … (max 32.0%)"),
the stretch's year shares the answer sets against their line, and the note
that matches the two."""
from __future__ import annotations

import re
from types import SimpleNamespace as NS

import pytest

from hde.config import affordability_warnings
from hde.series import _rounded
from hde.unpriced import share_beside
from hde.warning_notes import warning_notes


@pytest.mark.parametrize("fraction, line, shown", [
    (0.418, 0.32, "41.8"), (0.3896, 0.39, "38.96"), (0.38996, 0.39, "38.996"),
    (0.3904, 0.39, "39.04"), (0.39, 0.39, "39.0"), (0.32004, 0.32, "32.004"),
    (0.3204, 0.32, "32.04"), (0.325, 0.32, "32.5")])
def test_the_fewest_decimals_that_keep_a_share_off_its_line(fraction, line, shown):
    assert share_beside(fraction, line) == shown


def _report(ratios, threshold=0.32):
    exceeds = [i + 1 for i, r in enumerate(ratios) if r > threshold]
    return NS(income_report=NS(rent_ratios=[], condo_ratios=[], house_ratios=ratios, wait_ratios=[],
                               years_rent_exceeds=[], years_condo_exceeds=[],
                               years_house_exceeds=exceeds, years_wait_exceeds=[],
                               threshold=threshold, wait_purchase_year=None))


def test_a_breach_just_over_the_line_prints_above_it():
    (warning,) = affordability_warnings(_report([0.32004, 0.30]))
    assert "exceeds 32% of income in years [1] (max 32.004%)" in warning
    (warning,) = affordability_warnings(_report([0.367, 0.30]))
    assert "(max 36.7%)" in warning


def test_the_stretch_carries_a_share_off_its_line_and_others_as_before():
    out = _rounded({"housing_share": 0.32004, "threshold": 0.32, "stress_share": 0.418})
    assert out == {"housing_share": 0.32004, "threshold": 0.32, "stress_share": 0.418}
    assert _rounded({"housing_share": 0.3684, "threshold": 0.32})["housing_share"] == 0.368
    assert _rounded({"housing_share": 0.3196, "threshold": 0.32})["housing_share"] == 0.3196


def test_the_note_matches_a_breach_printed_with_more_decimals():
    doc = {"series": {"stretch": {"buy_now": {"housing_share": 0.32004, "threshold": 0.32}}},
           "warnings": ["affordability: house housing cost exceeds 32% of income in years [1] "
                        "(max 32.004%) — GDS-shaped ratio [income.affordability_threshold]"]}
    notes = warning_notes(doc, "house")
    assert notes[0]["covered_by"] == "causes", notes   # the friend's voice (2026-12-09)
