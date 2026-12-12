"""Rent now, buy later in the sweeps and the thresholds (spec tests 13 and
16): a sweep prices the wait at every point and `wait.years` is an axis; a
break-even solves the buy-now/wait pair, and a crossing, a band edge or a
band interior where the central purchase year moves is reported as a jump.
Every probe re-loads the config, so the wait's closing terms are the
point's own."""
from __future__ import annotations

import copy

import pytest

from hde import break_even as be
from hde.config import load_config_dict
from hde.deterministic import compute_deterministic
from hde.sweep import format_sweep, load_at, parse_sweep, run_sweep
from tests.test_wait_central import _base

KEY = "house.value_growth_rate"


def _near(**over):
    """A pile a little short of the purchase at N = 3, so the central k moves
    from 3 to 4 as the house's growth rises through the tie band."""
    return _base(**{"wait.monthly_saving": 600, **over})


# ---------------------------------------------------------------------------
# Test 13: the pair a threshold compares
# ---------------------------------------------------------------------------

def test_a_wait_makes_the_pair_buying_now_and_waiting():
    assert be._priced_options(_base()) == ["house", "wait"]
    both = _base(**{"condo": {"initial_value": 400_000, "monthly_fee": 350, "all_cash": True},
                    "wait.option": "condo"})
    assert be._priced_options(both) == ["condo", "wait"]
    assert be._priced_options(_base(**{"wait": None})) == ["house", "rent"]


def test_beside_a_wait_the_threshold_is_where_the_cheapest_of_all_changes():
    """Round-2 trials 2026-12-07: the buy-now/wait pair's crossing is not the
    threshold said; the flip is where the cheapest of every option changes
    (`tests/test_wait_flips.py` pins its figures)."""
    raw = _near(**{"rent.invested_down_payment": 40_000})
    result = be.solve_break_even(raw, KEY, 0.0, 0.04)
    assert result["options"] == ["house", "rent", "wait"] and "break_evens" not in result
    (below,) = [s for s in result["cheapest_changes"]["sides"] if s["direction"] == "below"]
    x = below["value"]
    totals = [compute_deterministic(load_at(raw, KEY, v)) for v in (x - 1e-4, x + 1e-4)]
    assert [min(("house", "rent", "wait"), key=lambda o: getattr(d, o).total_pv)
            for d in totals] == ["rent", "house"]


@pytest.mark.parametrize("pile", [31_500, 30_500])
def test_beside_a_wait_no_note_speaks_of_a_tie_band(pile):
    """The purchase year moving at the pair's band edge (31,500) or inside its
    band (30,500) was named while the pair was the threshold; no band is
    printed beside a wait now, so no clause speaks of one."""
    result = be.solve_break_even(_near(**{"rent.invested_down_payment": pile}), KEY, 0.0, 0.04)
    assert "tie band" not in (result.get("note") or "")


def _k_at(raw, value):
    ok, regime = be._financing_regime(raw, KEY, value)
    assert ok
    return regime["wait"]["k"]


def test_a_k_move_at_the_crossing_is_a_step_not_a_meeting():
    """Here the jump runs against the crossing (waiting gets cheaper when it
    buys a year later, while the gap falls with growth), so no crossing of
    this config lands on it; the crossing's own clause is read at the move."""
    raw = _near(**{"rent.invested_down_payment": 30_500})
    a, b = 0.0, 0.04
    assert (_k_at(raw, a), _k_at(raw, b)) == (3, 4)
    for _ in range(60):
        mid = 0.5 * (a + b)
        a, b = (mid, b) if _k_at(raw, mid) == 3 else (a, mid)
    clauses = be._step_clauses(raw, KEY, "the crossing", b, a, b)
    assert clauses == [
        f"the crossing at {b:.2%} is where the wait's purchase year moves — year 3 just below "
        f"it, year 4 just above — not a smooth cost crossing: the tie band around it is the "
        f"step's width, not a range of near-ties"]


def test_no_k_move_no_purchase_year_note():
    raw = _near(**{"rent.invested_down_payment": 40_000})
    result = be.solve_break_even(raw, KEY, 0.0, 0.04)
    assert "purchase year" not in (result.get("note") or "")


def test_a_point_whose_pile_never_reaches_the_purchase_is_refused_there():
    ok, reason = be._financing_regime(_base(**{"rent.invested_down_payment": 0,
                                               "wait.monthly_saving": 0}), KEY, 0.02)
    assert not ok and "never covers the purchase" in reason


# ---------------------------------------------------------------------------
# Sweeps
# ---------------------------------------------------------------------------

def test_wait_years_is_a_whole_number_axis():
    assert parse_sweep("wait.years=2.6,4") == ("wait.years", [3, 4])


def test_a_sweep_prices_the_wait_at_every_point():
    raw = _near(**{"rent.invested_down_payment": 31_500})
    result = run_sweep(raw, "wait.years", [1, 5, 9], monte_carlo=False)
    for row, years in zip(result["rows"], (1, 5, 9)):
        fresh = compute_deterministic(load_config_dict(
            _near(**{"rent.invested_down_payment": 31_500, "wait.years": years})))
        assert row["totals"]["wait"] == pytest.approx(fresh.wait.total_pv, abs=1e-6)
        assert set(row["totals"]) == {"house", "rent", "wait"}
    (head,) = [l for l in format_sweep(result).splitlines() if l.strip().startswith("wait.years |")]
    assert head.split("|")[1:4] == [f" {o:>12} " for o in ("House", "Rent", "Wait")]


def test_a_point_the_central_line_refuses_is_a_refused_row():
    raw = _base(**{"rent.invested_down_payment": 0})
    result = run_sweep(raw, "wait.monthly_saving", [0, 900], monte_carlo=False)
    refused, priced = result["rows"]
    assert "never covers the purchase" in refused["error"]
    assert "wait" in priced["totals"]


def test_each_wait_years_point_counts_toward_the_connector_cap():
    from hde.connector_work import Limits, cap_refusal
    raw = _base(**{"rent.invested_down_payment": 900_000})
    assert cap_refusal(raw, sweeps=["wait.years=1,2,3"], limits=Limits()) is None
    refused = cap_refusal(raw, sweeps=["wait.years=1,2,3,4"], limits=Limits())
    assert "the sweeps ask for 4 points" in refused


# ---------------------------------------------------------------------------
# The stale plan: every probe re-derives the wait's closing terms
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key,value", [("house.purchase_costs", 30_000),
                                       ("house.first_time_buyer", True),
                                       ("house.mortgage_term_years", 30)])
def test_a_probe_reads_the_points_own_closing_terms(key, value):
    raw = _base(**{"rent.invested_down_payment": 900_000, "house.land_transfer_tax": "auto"})
    edited = copy.deepcopy(raw)
    node = edited
    *path, leaf = key.split(".")
    for part in path:
        node = node[part]
    node[leaf] = value
    fresh = load_config_dict(edited)
    probe = load_at(raw, key, value)
    assert probe.wait.terms == fresh.wait.terms != load_config_dict(raw).wait.terms
    # a sweep row and a threshold probe price that plan
    (row,) = run_sweep(raw, key, [value], monte_carlo=False)["rows"]
    assert row["totals"]["wait"] == pytest.approx(
        compute_deterministic(fresh).wait.total_pv, abs=1e-6)


@pytest.mark.parametrize("band", [True, False])
def test_a_refused_side_says_the_band_only_where_one_is_printed(band):
    raw = _base(**{"rent.invested_down_payment": 0, "wait.monthly_saving": 0})
    (clause,) = be._step_clauses(raw, KEY, "the flip", 0.02, 0.0199, 0.0201, band=band)
    assert clause.startswith("the flip at 2.00% sits on the edge of what the config accepts: "
                             "values just below it are refused (")
    assert clause.endswith(", so the band around it is bounded by the refusal, not by near-ties"
                           if band else ")")



def test_each_change_of_the_short_version_carries_one_plain_sentence_to_quote():
    """rev-r7 S4 (ii): the flow quotes a sweep's sentence verbatim, but the
    sweep's rows speak in keys and present values; each change carries its
    own sentence in words the answer may say, now the table's (trial 15 A
    K3: "buying now beats renting, still too close to call" was a second
    vocabulary beside the cells')."""
    import yaml
    from pathlib import Path
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent / "examples"
                          / "wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    out = run_sweep(raw, "house.value_growth_rate", [0.0, 0.02, 0.04], monte_carlo=False)
    assert out["lead_changes"]
    last = out["lead_changes"][-1]
    assert (last["from_value"], last["to_value"]) == (0.02, 0.04)
    assert last["plain"].startswith("If house prices grow 4.00% a year rather than "
                                    "2.00% (assumed 3.10%): buying now "), last["plain"]
    for change in out["lead_changes"]:
        for banned in ("PV", "tie band", "house.", "value_growth_rate", "too close to call",
                       "beats", "cheapest,"):
            assert banned not in change["plain"], change["plain"]
    assert all("plain" not in flip for flip in out["flips"])


def test_a_change_names_which_home_when_two_are_priced():
    """The plans' names come in per point, as the table names them; the
    words are the short version's change between the two points, read by
    the band the lead is written from."""
    import yaml
    from pathlib import Path
    from hde.sweep import lead_changes
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent / "examples"
                          / "wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    rows = [{"value": 400_000, "totals": {"condo": 90.0, "house": 100.0, "rent": 300.0}},
            {"value": 500_000, "totals": {"condo": 100.0, "house": 90.0, "rent": 300.0}}]
    names = {500_000: {"condo": "buying the condo now", "house": "buying the house now",
                       "rent": "renting"}}
    (change,) = lead_changes(raw, "house.initial_value", rows, names)
    assert change["plain"] == ("If the house's price is $500,000 rather than $400,000 (you said "
                               "$650,000): buying the house now is clearly the cheapest.")
    rows[1]["totals"]["house"] = 98.0
    (change,) = lead_changes(raw, "house.initial_value", rows, names)
    assert change["plain"].endswith(": buying the house now and buying the condo now come out "
                                    "about even."), change["plain"]
    # a gap exactly at the band is clear, as the lead's own rule reads it
    rows[1]["totals"].update(house=100.0, condo=105.0)
    (change,) = lead_changes(raw, "house.initial_value", rows, names)
    assert change["plain"].endswith(": buying the house now is clearly the cheapest.")
    # no change of the short version, no line; a refused point is skipped
    rows[0]["totals"].update(house=100.0, condo=105.0)
    assert lead_changes(raw, "house.initial_value", rows, names) == []
    rows.insert(1, {"value": 450_000, "error": "refused"})
    rows[0]["totals"].update(house=110.0, condo=90.0)
    (change,) = lead_changes(raw, "house.initial_value", rows, names)
    assert (change["from_value"], change["to_value"]) == (400_000, 500_000)


@pytest.mark.parametrize("key, convention, words", [
    # rev-r8 S2: the input in plain words, a rate with its convention; in
    # the two-plan form a convertible rate is labelled only when read real,
    # a contract rate always (J7, rev-r9 S2)
    # judge round 9, item 5 (replacing rev-r10 L2): "quoted" on a contract
    # rate only; a convertible rate bare as quoted, "real" under rates: real
    ("rent.investment_return_rate", "as_quoted", "your investments return 3.00% a year "
                                                 "rather than 2.00%"),
    ("rent.investment_return_rate", "real", "your investments return 3.00% real a year rather "
                                            "than 2.00% real"),
    ("discount_rate", "real", "the discount rate is 3.00% real rather than 2.00% real"),
    ("house.mortgage_rate", "real", "the mortgage rate is 3.00% quoted rather than 2.00% quoted"),
    ("house.annual_maintenance_rate", "as_quoted", "upkeep costs 3.00% of the price a year "
                                                   "rather than 2.00%"),
    ("house.other_recurring_costs.municipal_tax.escalation_rate", "as_quoted",
     "the house's municipal tax growth is 3.00% rather than 2.00%"),
    ("wait.monthly_saving", "as_quoted", "what you save while you wait is $3 a month rather than $2"),
])
def test_a_flip_names_its_input_and_its_rate_convention(key, convention, words):
    import yaml
    from pathlib import Path
    from hde.sweep import _point_head
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent / "examples"
                          / "wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    was, now = (2, 3) if key == "wait.monthly_saving" else (0.02, 0.03)
    head = _point_head(key, was, now, raw, convention)
    assert head.startswith(f"If {words} ("), head
    assert head.endswith(")") and "_" not in head
