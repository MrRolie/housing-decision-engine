"""Where a threshold beside a wait stops searching (rev-r11 B1, B2, S2, L2).

B1: the search ran to the last grid point the config accepted, so a claim
read "above $748,933, renting beats buying now" with renting clearly
cheapest past the searched end; the search now runs to the refusal edge
itself, and a clause that ends there names that end. B2: a refused grid
point ended the search below the run's own price; each tail now runs
outward from the run's value. S2: a stretch of the other call narrower
than the reads' spacing went unseen. L2: the refusal named was the grid
point's, not the one nearest the search."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.break_even import load_at
from hde.config import ConfigValidationError
from hde.deterministic import compute_deterministic
from hde.models import compute_verdict
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
KEY = "house.initial_value"


def _tight(price=None):
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    if price is not None:
        raw["house"]["initial_value"] = price
    return raw


def _record(raw):
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, break_evens=[KEY])
    return doc["break_evens"][0]


def _call(raw, value):
    spec = load_at(raw, KEY, value)
    det = compute_deterministic(spec)
    verdict = compute_verdict(det, None, years=spec.simulation.years,
                              discount_rate=spec.simulation.discount_rate, single_path=True)
    return verdict.best, bool(verdict.decisive)


def _refused(raw, value):
    try:
        compute_deterministic(load_at(raw, KEY, value))
    except (ConfigValidationError, ValueError):
        return True
    return False


@pytest.fixture(scope="module")
def tight():
    raw = _tight()
    return raw, _record(raw)


@pytest.fixture(scope="module")
def tight_720():
    raw = _tight(720_000)
    return raw, _record(raw)


def test_the_search_runs_to_the_refusal_edge(tight):
    raw, record = tight
    lo, hi = record["cheapest_changes"]["searched"]
    assert not _refused(raw, hi)
    assert _refused(raw, hi + 1.0)
    assert 797_000 < hi < 798_000


def test_the_refusal_named_is_the_one_at_the_edge(tight):
    _, record = tight
    reason = record["refused"]["reason"]
    assert "minimum down payment" in reason
    assert "insurer" not in reason


def test_the_span_holds_the_runs_own_value_past_a_refused_grid_point(tight_720):
    raw, record = tight_720
    changes = record["cheapest_changes"]
    lo, hi = changes["searched"]
    assert lo <= 720_000 <= hi
    assert not _refused(raw, hi) and _refused(raw, hi + 1.0)
    rent = next(s for s in changes["steps"]["above"] if s["best"] == "rent")
    assert rent["value"] == pytest.approx(748_933, abs=1.0)


@pytest.mark.parametrize("which", ["tight", "tight_720"])
def test_every_stretch_says_what_the_run_inside_it_says(which, request):
    """Each stretch's call, read at 401 points across the span: the island
    where buying now is clearly cheapest (about $684,500 to $697,000 on the
    tight example) is a stretch of its own."""
    raw, record = request.getfixturevalue(which)
    steps = record["cheapest_changes"]["steps"]
    stretches = [steps["holds"], *steps["below"], *steps["above"]]
    lo, hi = record["cheapest_changes"]["searched"]
    for i in range(401):
        v = lo + (hi - lo) * i / 400
        owner = [s for s in stretches if s["interval"][0] <= v <= s["interval"][1]]
        assert owner, v
        assert _call(raw, v) == (owner[0]["best"], owner[0]["decisive"]), v


def test_the_island_is_found(tight):
    _, record = tight
    above = record["cheapest_changes"]["steps"]["above"]
    assert (above[0]["best"], above[0]["decisive"]) == ("house", True)
    assert above[0]["interval"][0] == pytest.approx(684_500, abs=1_000)


def test_a_run_value_between_two_refused_grid_points_is_searched():
    """B2 where bisection from a neighbouring run cannot reach it: every grid
    point of 0–16 is refused, and only 4.5–5.5, around the run's own 5, is
    accepted. Read as a grid point, the run's value is carried to its edges."""
    from hde.break_even import solve_crossings

    def totals_at(v):
        if not 4.5 <= v <= 5.5:
            refused.append((v, f"{v} is refused"))
            return None
        return (v - 4.9, 0.0)

    refused = []
    out = solve_crossings("house.mortgage_rate", ("house", "rent"), 0.0, 16.0, totals_at,
                          refused=refused, around=5.0, to_refusal_edge=True)
    assert out["searched"] == [[4.5, 5.5]]
    assert len(refused) == 9                      # the grid's points, not the probes
    assert out["searched_ends"] == [["4.4999 is refused", "5.5001 is refused"]]


def test_a_narrow_stretch_between_widely_spaced_reads_is_found(monkeypatch):
    """S2 with four reads a region: the island where buying now is clearly
    cheapest lies between two reads that both say "too close to call", and
    only the bend of the totals across the step at about $684,500 finds it
    (measured: without it, 4, 6, 7 and 10 to 13 reads miss it; with it, no
    count from 2 to 40 does)."""
    import hde.break_even as be
    monkeypatch.setattr(be, "_STEP_SCAN_POINTS", 4)
    above = _record(_tight())["cheapest_changes"]["steps"]["above"]
    assert (above[0]["best"], above[0]["decisive"]) == ("house", True)
    assert above[0]["interval"][0] == pytest.approx(684_500, abs=1_000)
