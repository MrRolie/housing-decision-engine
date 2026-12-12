"""The best guess prices a stated rent reset
(docs/specs/2026-11-04-central-expected-crash.md §4; §6, tests T24 to T34).

Each test reads a public result or rendered output, and its docstring names the
mutation that fails it.
"""
from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from hde.config import load_config_dict, uncertainty_source_warnings
from hde.decomposition import CHANNELS
from hde.deterministic import compute_deterministic
from hde.monte_carlo import addressed_streams, run_monte_carlo
from hde.pv import pv_recurring_with_escalation, pv_single
from hde.serialization import read_back_lines
from hde.story_plots import _cumulative_cost_curves
from tests.decomposition_runs import _cli
from tests.test_central_expected_crash import _household, _raw, _verdict, _write

ROOT = Path(__file__).resolve().parents[1]
THREE = ROOT / "examples" / "rent_vs_condo_vs_house.yaml"
ALL_CHANNELS = [c.id for c in CHANNELS]


@pytest.fixture(autouse=True)
def _at_the_repo_root(monkeypatch):
    monkeypatch.chdir(ROOT)


def _with_reset(raw, hazard, market=2300, own=None):
    raw = copy.deepcopy(raw)
    raw["rent"].update(reset_hazard=hazard, reset_to_monthly_rent=market)
    if own is not None:
        raw["rent"]["monthly_rent"] = own
    if "sources" in raw:
        raw["sources"].update({"rent.reset_hazard": "assistant",
                               "rent.reset_to_monthly_rent": "assistant"})
    return raw


def _simple(hazard=0.1, years=12):
    """All-cash real mode, the two rates stated apart, so a hand sum needs no
    mortgage schedule and a shared rate cannot pass by accident."""
    raw = {"years": years, "discount_rate": 0.03, "rates": "real",
           "economic": {"mode": "real", "inflation_rate": 0.0},
           "condo": {"monthly_fee": 300, "fee_escalation_rate": 0.0, "initial_value": 400000,
                     "all_cash": True, "value_growth_rate": 0.02},
           "rent": {"monthly_rent": 1500, "rent_escalation_rate": 0.01},
           "simulation": {"num_sims": 50, "random_seed": 42}}
    if hazard:
        raw["rent"].update(reset_hazard=hazard, reset_to_monthly_rent=2400,
                           reset_market_escalation_rate=0.03)
    return raw


def _hand_rent_pv(h, years=12):
    total = 0.0
    for t in range(1, years + 1):
        q = 1 - (1 - h) ** t
        own = 1500 * 12 * 1.01 ** t
        market = 2400 * 12 * 1.03 ** t
        total += pv_single((1 - q) * own + q * market, 0.03, t)
    return total


def test_the_rent_is_the_mix_of_the_two_tracks():
    """T24. The hand sum, each track at its own rate. *Kills it:* q(t − 1); the
    market track at the tenant's rate; the two weights swapped."""
    det = compute_deterministic(load_config_dict(_simple(0.1)))
    assert det.rent.breakdown["rent_pv"] == pytest.approx(_hand_rent_pv(0.1), rel=1e-12)


def test_a_certain_reset_is_the_market_track_from_year_one():
    """T25. h = 1 is legal and q(1) is already 1, on the central line and on every
    path alike. *Kills it:* q(t − 1), which leaves year 1 on the tenant's rent."""
    raw = _simple(1.0)
    det = compute_deterministic(load_config_dict(raw))
    hand = sum(pv_single(2400 * 12 * 1.03 ** t, 0.03, t) for t in range(1, 13))
    assert det.rent.breakdown["rent_pv"] == pytest.approx(hand, rel=1e-12)
    drawn = run_monte_carlo(load_config_dict(raw))
    assert drawn.rent.pvs == pytest.approx(det.rent.total_pv, rel=1e-12)


def test_no_hazard_is_the_old_call():
    """T26, with `tests/test_opted_out_goldens.py` unregenerated for every example
    with no reset. No hazard reaches the old series, which the mix differs from in
    the last bits. *Kills it:* the gate on `rent_pv` dropped, so a config with no
    hazard takes the series."""
    spec = load_config_dict(_simple(None))
    det = compute_deterministic(spec)
    assert det.rent.breakdown["rent_pv"] == pv_recurring_with_escalation(
        1500 * 12, 0.01, 0.03, 12)
    assert not [line for line in read_back_lines(spec) if "reset" in line]


def test_read_back_says_what_is_priced():
    """T27. The whole sentence. *Kills it:* `never resets` restored; the annual
    chance printed as the chance by the horizon; the cash clause omitted."""
    (line,) = [l for l in read_back_lines(load_config_dict(_with_reset(
        _household(10, 0.04), 0.05))) if l.startswith("best guess: the rent")]
    assert line == (
        "best guess: the rent is priced at the expected mix of your rent and the market rent of "
        "$2,300/mo (rent.reset_to_monthly_rent), from a reset chance of 5.0% a year "
        "(rent.reset_hazard), 40.1% by year 10; that is an average, not a reset in any year; it "
        "reaches the rent's present value, not affordability or year-1 cash")


def test_cash_lines_stay_on_the_sitting_tenancy():
    """T28. Ratios, breaches and year-1 cash equal the run with no reset. *Kills it:*
    the mix applied in `_annual_costs_for_option`."""
    plain = _simple(None)
    plain["income"] = {"annual_income": 60000, "affordability_threshold": 0.30}
    reset = _simple(0.3)
    reset["income"] = dict(plain["income"])
    before, after = (compute_deterministic(load_config_dict(r)) for r in (plain, reset))
    assert after.income_report.rent_ratios == before.income_report.rent_ratios
    assert after.income_report.years_rent_exceeds == before.income_report.years_rent_exceeds
    assert after.rent.cash_year1 == before.rent.cash_year1
    assert after.rent.total_pv != before.rent.total_pv


def test_the_futures_mean_agrees_with_the_central_line():
    """T29. Shelter channel only, and no escalation shock, so the reset is isolated.
    *Kills it:* q(t − 1); a hazard of h/2 on the central line."""
    raw = _with_reset(_household(25, 0.04), 0.1)
    raw["simulation"].update(num_sims=20000, rent_escalation_vol=0.0)
    spec = load_config_dict(raw)
    det = compute_deterministic(spec)
    shelter_only = run_monte_carlo(spec, addressed_streams(42),
                                   freeze=[c.id for c in CHANNELS if c.id != 5])
    pvs = shelter_only.rent.pvs
    standard_error = pvs.std() / len(pvs) ** 0.5
    assert abs(det.rent.total_pv - pvs.mean()) <= 3 * standard_error


def test_the_frozen_shelter_channel_is_the_central_line(tmp_path):
    """T30. The all-frozen run prices the mix and `--decompose` is not refused.
    *Kills it:* frozen channel 5 left on the own-rent track, `identity_failed`."""
    raw = _with_reset(_household(25, 0.04), 0.1)
    raw["simulation"]["num_sims"] = 400
    spec = load_config_dict(copy.deepcopy(raw))
    frozen = run_monte_carlo(spec, addressed_streams(42), freeze=ALL_CHANNELS)
    assert frozen.rent.pvs == pytest.approx(compute_deterministic(spec).rent.total_pv, rel=1e-12)
    code, out, err = _cli(_write(tmp_path, raw), "--decompose", "--json")
    assert code == 0, err
    doc = json.loads(out)
    assert doc["decomposition"].get("refusal") is None
    assert doc["decomposition"]["level"]["all_frozen_margin"] == pytest.approx(
        doc["verdict"]["margin_pv"], abs=1e-6)


def test_frozen_shelter_reads_the_path_s_own_inflation():
    """The mix runs on the path's rates, not the central ones. A reset to one's own
    rent at one's own rate costs nothing on any path, with the economy live. *Kills
    it:* the frozen market track at the central rate."""
    without = _simple(None)
    without["economic"] = {"mode": "nominal", "inflation_rate": 0.02, "inflation_vol": 0.02}
    with_reset = copy.deepcopy(without)
    with_reset["rent"].update(reset_hazard=0.2, reset_to_monthly_rent=1500,
                              reset_market_escalation_rate=0.01)
    economy_only = [c.id for c in CHANNELS if c.id != 0]
    plain, mixed = (run_monte_carlo(load_config_dict(r), addressed_streams(42), freeze=economy_only)
                    for r in (without, with_reset))
    assert float(np.ptp(plain.rent.pvs)) > 0
    assert mixed.rent.pvs == pytest.approx(plain.rent.pvs, rel=1e-12)


@pytest.mark.parametrize("hazard", [0.05, 0.15])
def test_the_story_curve_ends_at_the_central_line(hazard):
    """T31. *Kills it:* the story's rent flows left on the own-rent track, at any
    hazard."""
    raw = _with_reset(_raw(THREE), hazard, market=3000)
    spec = load_config_dict(raw)
    assert _cumulative_cost_curves(spec)["rent"]["net"][-1] == pytest.approx(
        compute_deterministic(spec).rent.total_pv, rel=1e-9)


@pytest.mark.parametrize("hazard, gap, best, state", [
    # each gap $4,860.50 below §4's (12,139, −2,803, −22,440): Québec's
    # first-time-buyer credit, counted since; the states are the table's
    (0.05, 7279, "rent", "tie"),
    (0.10, -7664, "condo", "tie"),
    (0.20, -27300, "condo", "option"),
])
def test_the_verdict_follows_the_table(hazard, gap, best, state):
    """T32. §4's second table, a tenant far enough below market that the old central
    line names rent and disagrees. *Kills it:* the mix removed, which prints rent,
    disagreement at the last two."""
    raw = _with_reset(_household(10, 0.04), hazard, own=1500)
    verdict = _verdict(copy.deepcopy(raw))
    det = compute_deterministic(load_config_dict(raw))
    assert round(det.condo.total_pv - det.rent.total_pv) == gap
    assert (verdict.best, verdict.state) == (best, state)


def test_a_market_rent_below_your_own_is_priced_downward():
    """T32b. A reset can lower the rent. The mix's hand sum on the central line and on
    the frozen shelter channel, and a verdict it decides. *Kills it:* `q·max(own,
    market)`, which prices a reset as never lowering the rent."""
    raw = _simple(0.1)
    raw["rent"].update(reset_to_monthly_rent=1000, reset_market_escalation_rate=0.01)
    hand = sum(pv_single(((0.9 ** t) * 1500 + (1 - 0.9 ** t) * 1000) * 12 * 1.01 ** t, 0.03, t)
               for t in range(1, 13))
    spec = load_config_dict(copy.deepcopy(raw))
    det = compute_deterministic(spec)
    assert det.rent.breakdown["rent_pv"] == pytest.approx(hand, rel=1e-12)
    frozen = run_monte_carlo(spec, addressed_streams(42), freeze=ALL_CHANNELS)
    assert frozen.rent.pvs == pytest.approx(det.rent.total_pv, rel=1e-12)
    above = _with_reset(_household(10, 0.04), 0.2, market=1200, own=1900)
    verdict = _verdict(copy.deepcopy(above))
    assert (verdict.best, verdict.state) == ("rent", "option")
    det = compute_deterministic(load_config_dict(above))
    assert round(det.condo.total_pv - det.rent.total_pv) == 31673   # 36,533 before the credit


def test_a_hazard_with_no_market_figure_raises():
    """T33. The loader refuses it, so only a directly built spec reaches this. *Kills
    it:* the raise deleted, which prices no reset for a user who stated one."""
    spec = load_config_dict(_simple(None))
    spec.rent = dataclasses.replace(spec.rent, reset_hazard=0.1)
    with pytest.raises(ValueError, match="reset_to_monthly_rent is None"):
        compute_deterministic(spec)


@pytest.mark.parametrize("shocked, expected", [
    (False, "the best-guess line, which itself carries the expected rent from "
            "rent.reset_hazard, says "),
    (True, "the best-guess line, which itself carries the expected loss from condo.price_shock "
           "and the expected rent from rent.reset_hazard, says "),
])
def test_decisiveness_warning_names_what_the_line_carries(shocked, expected):
    """T34. Beside a crash and alone. *Kills it:* either clause dropped."""
    raw = _with_reset(_household(10, 0.04), 0.05)
    if shocked:
        raw["condo"]["price_shock"] = {"annual_hazard": 0.05, "severity_mean": 0.2,
                                       "severity_vol": 0.1}
        for sub in raw["condo"]["price_shock"]:
            raw["sources"][f"condo.price_shock.{sub}"] = "assistant"
    spec = load_config_dict(copy.deepcopy(raw))
    verdict = _verdict(copy.deepcopy(raw))
    (line,) = uncertainty_source_warnings(spec, compute_deterministic(spec), verdict)
    assert expected in line


def test_a_crash_panel_beside_a_reset_still_prints_rows(tmp_path):
    """T35. A reset is not a refusal of the panel, and its rows carry the mix on the
    rent's side. *Kills it:* the panel widened to refuse a reset; the rent left out of
    the mix on the panel's central line."""
    raw = _with_reset(_household(10, 0.04), 0.1)
    raw["simulation"]["num_sims"] = 100
    code, out, err = _cli(_write(tmp_path, raw), "--crash-panel",
                          "drop=0.2;year=3;recovery=permanent", "--json")
    assert code == 0, err
    panel = json.loads(out)["crash_panel"]
    assert panel["refused"] is None and panel["rows"]
    mix = compute_deterministic(load_config_dict(copy.deepcopy(raw))).rent.total_pv
    assert panel["rows"][0]["central"]["totals"]["rent"] == pytest.approx(mix, rel=1e-12)
