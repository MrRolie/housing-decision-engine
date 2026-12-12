"""Item 3 (ruled 2026-12-08, option a): the monthly saving counts the same for
every option. The engine values monthly money at the discount rate between
renting and buying now; the wait alone invested its saving at the renter's
return. The wait is now charged what the same saving would earn a renter:
each year's saving to the wait's own purchase year k (the horizon on a path
that never buys), compounded at the renter's return to the horizon, in the
sheltered account, untaxed; and the FHSA contributions the wait actually made,
with their refunds, the FHSA haircut at the retirement rate at the horizon.
What waiting gains or loses then comes from housing and from when it buys.

So the wait's `savings_pv` is that renter's pile at the horizon, discounted:
sum over t <= k of S_t (1 + r)^(H - t) / (1 + dr)^H, and a wait that never
buys IS keep renting, at any return."""
from __future__ import annotations

import copy
import dataclasses
from pathlib import Path

import numpy as np
import pytest
import yaml

import hde.wait as wait_mod
from hde.config import load_config_dict
from hde.deterministic import _effective_growth_rate, compute_deterministic
from hde.monte_carlo import run_monte_carlo
from hde.wait import central_inputs, price_wait
from tests.test_wait_central import TAXED, _base, _load

REPO = Path(__file__).resolve().parent.parent
H = 10


def _never(purchase):
    return dataclasses.replace(purchase, years=purchase.horizon)


def _with_fhsa(raw):
    raw = copy.deepcopy(raw)
    raw["tax"]["fhsa"]["annual_contribution"] = 4_000
    raw["tax"]["fhsa"].pop("years_until_purchase", None)
    # below the 40% marginal rate, so the refunds and the haircut do not cancel
    raw["tax"]["retirement_marginal_rate"] = 0.25
    return raw


def _real_all_cash(**over):
    return _base(**{"economic": {"mode": "real", "inflation_rate": 0.02},
                    "house.all_cash": True, "house.down_payment": None,
                    "house.mortgage_rate": None, "house.mortgage_term_years": None,
                    "house.mortgage_rate_compounding": None,
                    "house.mortgage_insurance": None,
                    "rent.invested_down_payment": 100_000, **over})


CASES = {
    "nominal": lambda: _base(**{"rent.investment_return_rate": 0.08,
                                "wait.monthly_saving": 1_000}),
    "nominal taxed with FHSA contributions": lambda: _with_fhsa(_base(
        **TAXED, **{"rent.investment_return_rate": 0.08, "wait.monthly_saving": 1_000})),
    "real all cash": lambda: _real_all_cash(**{"rent.investment_return_rate": 0.07,
                                               "wait.monthly_saving": 1_500}),
}


@pytest.mark.parametrize("case", list(CASES))
def test_a_wait_that_never_buys_is_keep_renting_on_the_central_line(case):
    """Above the discount rate, saving used to make a never-buying wait
    cheaper than the renter it is; now it is the renter, saving and all."""
    spec, plan = _load(CASES[case]())
    inputs = central_inputs(spec, plan)
    assert any(s > 0 for s in inputs.purchase.savings)
    total, record = price_wait(inputs.owned, inputs.rent_flows, inputs.growth,
                               _never(inputs.purchase), inputs.closing, inputs.taxable_growth)
    assert record.purchase_year is None
    assert total == pytest.approx(compute_deterministic(spec).rent.total_pv, rel=1e-12)


@pytest.mark.parametrize("case", list(CASES))
def test_a_wait_that_never_buys_is_keep_renting_on_every_path(case, monkeypatch):
    """The same identity path by path: each path's own returns, the charge
    compounding at them."""
    raw = CASES[case]()
    raw["simulation"] = {"num_sims": 40, "random_seed": 7, "investment_return_vol": 0.12}
    spec = load_config_dict(copy.deepcopy(raw))
    real = wait_mod.price_wait

    def never(owned, rent, growth, purchase, closing, taxable=None):
        return real(owned, rent, growth, _never(purchase), closing, taxable)

    monkeypatch.setattr(wait_mod, "price_wait", never)
    mc = run_monte_carlo(spec)
    assert np.ptp(mc.rent.pvs) > 0                       # the paths do differ
    assert mc.wait.pvs == pytest.approx(mc.rent.pvs, rel=1e-12)


# --- the probe's figures (comfortable and tight at an 8% return) ------------

def _example(name, **over):
    raw = yaml.safe_load((REPO / "examples" / f"{name}.yaml").read_text(encoding="utf-8"))
    raw["rent"]["investment_return_rate"] = 0.08
    raw["sources"]["rent.investment_return_rate"] = "assistant"
    for key, value in over.items():
        section, leaf = key.split(".")
        raw[section][leaf] = value
    spec = load_config_dict(raw)
    return spec, compute_deterministic(spec)


def _hand_savings_pv(spec, det):
    """The renter's pile at H from the wait's own savings to its year k."""
    central = det.wait_central
    k = central.record.purchase_year
    horizon = spec.simulation.years
    r = _effective_growth_rate(spec.rent.investment_return_rate, spec.economic)
    dr = spec.simulation.discount_rate
    return sum(central.savings[t - 1] * (1 + r) ** (horizon - t)
               for t in range(1, k + 1)) / (1 + dr) ** horizon


SAVINGS = {"cost_gap": "cost_gap", "$2,583": 2_583, "$4,000": 4_000}


@pytest.mark.parametrize("saving", list(SAVINGS))
def test_comfortable_at_8_percent_charges_the_renters_pile(saving):
    spec, det = _example("wait_then_buy_comfortable", **{"wait.monthly_saving": SAVINGS[saving]})
    assert det.wait_central.record.purchase_year == 3
    assert det.wait_central.result.breakdown["savings_pv"] == pytest.approx(
        _hand_savings_pv(spec, det), rel=1e-12)


def test_comfortable_at_8_percent_the_saving_moves_the_wait_only_through_its_year():
    """cost_gap, double it, $4,000: before, $2,583 a month flipped rent to the
    wait (rent by 3.2%, then the wait by 1.4%); now all three buy in year 3
    and land on one gap: rent cheapest, the wait 7.8% above it and $9,100
    below buying now."""
    gaps = []
    for saving in SAVINGS.values():
        _spec, det = _example("wait_then_buy_comfortable", **{"wait.monthly_saving": saving})
        wait = det.wait_central.result.total_pv
        gaps.append((wait - det.rent.total_pv, wait - det.house.total_pv))
        assert det.rent.total_pv < wait < det.house.total_pv
        assert (wait - det.rent.total_pv) / det.rent.total_pv == pytest.approx(0.078, abs=5e-4)
    assert gaps[1] == pytest.approx(gaps[0], rel=1e-9)
    assert gaps[2] == pytest.approx(gaps[0], rel=1e-9)
    assert round(gaps[0][0], -2) == 30_200 and round(gaps[0][1], -2) == -9_100


def test_tight_at_8_percent_the_wait_no_longer_wins_by_investing():
    """Before: the wait cheapest by 5.8%. Now buying now by 2.1% over renting,
    the wait $7,600 above buying now and $300 above renting."""
    spec, det = _example("wait_then_buy_tight")
    assert det.wait_central.result.breakdown["savings_pv"] == pytest.approx(
        _hand_savings_pv(spec, det), rel=1e-12)
    wait = det.wait_central.result.total_pv
    assert round(wait - det.house.total_pv, -2) == 7_600
    assert round(wait - det.rent.total_pv, -2) == 300
    assert (det.rent.total_pv - det.house.total_pv) / det.house.total_pv == pytest.approx(
        0.021, abs=5e-4)


# --- the read-back says so whenever the charge can move (ruling 2026-12-08) --

UNTAXED_LINE = ("wait savings: the monthly saving is counted as if invested the same way "
                "under keep renting, so waiting gains nothing from investing it, only from "
                "when it buys")


@pytest.mark.parametrize("saving", list(SAVINGS))
def test_without_a_tax_block_a_return_off_the_discount_rate_is_read_back(saving):
    """The comfortable example has no tax block; at an 8% return its charge is
    nonzero (the pile pinned above), a priced assumption, so it is read back."""
    _spec, det = _example("wait_then_buy_comfortable", **{"wait.monthly_saving": SAVINGS[saving]})
    lines = [l for l in det.wait_central.read_back if l.startswith("wait savings:")]
    assert lines == [UNTAXED_LINE]


def test_without_a_tax_block_at_the_discount_rate_nothing_is_read_back():
    """Return equal to the discount rate: every ratio is 1, the charge exactly
    0, and the shipped example reads back as it did."""
    raw = yaml.safe_load((REPO / "examples" / "wait_then_buy_comfortable.yaml")
                         .read_text(encoding="utf-8"))
    det = compute_deterministic(load_config_dict(raw))
    assert "tax" not in raw
    assert not any(l.startswith("wait savings:") for l in det.wait_central.read_back)


def test_without_a_tax_block_a_return_below_the_discount_rate_is_read_back_too():
    raw = yaml.safe_load((REPO / "examples" / "wait_then_buy_comfortable.yaml")
                         .read_text(encoding="utf-8"))
    raw["rent"]["investment_return_rate"] = 0.01
    raw["sources"]["rent.investment_return_rate"] = "assistant"
    det = compute_deterministic(load_config_dict(raw))
    assert [l for l in det.wait_central.read_back if l.startswith("wait savings:")] == [
        UNTAXED_LINE]


# --- rev-r8 B1: the line is gated on the charge, not on a tax block ---------

def _no_tax(saving, rate, years):
    """No tax block: a $500,000 Québec house, the renter at `rate` against a
    5% discount rate, the wait three years."""
    raw = {
        "years": years, "province": "QC", "discount_rate": 0.05,
        "economic": {"mode": "nominal", "inflation_rate": 0.021},
        "house": {"initial_value": 500_000, "cash_available": 60_000, "mortgage_rate": 0.045,
                  "mortgage_term_years": 25, "mortgage_insurance": "auto",
                  "land_transfer_tax": "auto", "first_time_buyer": True,
                  "purchase_costs": 2_500, "value_growth_rate": 0.031,
                  "annual_maintenance_rate": 0.01,
                  "other_recurring_costs": [{"name": "municipal_tax", "annual_amount": 4_000,
                                             "escalation_rate": 0.021}]},
        "rent": {"monthly_rent": 2_200, "rent_escalation_rate": 0.031,
                 "invested_down_payment": 60_000, "investment_return_rate": rate},
        "wait": {"years": 3},
    }
    if saving is not None:
        raw["wait"]["monthly_saving"] = saving
    spec = load_config_dict(raw)
    return spec, compute_deterministic(spec)


def _deposits_pv(spec, det):
    dr, k = spec.simulation.discount_rate, det.wait_central.record.purchase_year
    return sum(det.wait_central.savings[t - 1] / (1 + dr) ** t for t in range(1, k + 1))


@pytest.mark.parametrize("saving, rate, years", [(1_500, 0.08, 15), (None, 0.09, 10)])
def test_without_a_tax_block_the_charge_is_priced_and_read_back(saving, rate, years):
    """rev-r8 B1: $1,500 a month at 8% against 5% (k = 3, H = 15) charges
    $22,180 (savings_pv $72,201.40 against deposits worth $50,021.24), and
    cost_gap at 9% charges too; both read the line back."""
    spec, det = _no_tax(saving, rate, years)
    assert det.wait_central.record.purchase_year == 3
    savings_pv = det.wait_central.result.breakdown["savings_pv"]
    assert savings_pv == pytest.approx(_hand_savings_pv(spec, det), rel=1e-12)
    assert savings_pv - _deposits_pv(spec, det) > 0
    if saving is not None:
        assert savings_pv == pytest.approx(72_201.40, abs=0.01)
        assert _deposits_pv(spec, det) == pytest.approx(50_021.24, abs=0.01)
    assert [l for l in det.wait_central.read_back if l.startswith("wait savings:")] == [
        UNTAXED_LINE]


def test_under_a_tax_block_a_zero_charge_reads_nothing_back():
    """The tight example: a TFSA, its return at the discount rate, no FHSA
    contribution. The charge is exactly 0, so there is nothing to read back."""
    raw = yaml.safe_load((REPO / "examples" / "wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    det = compute_deterministic(load_config_dict(raw))
    assert not any(l.startswith("wait savings:") for l in det.wait_central.read_back)
    _spec, det = _example("wait_then_buy_tight")          # at 8%
    assert [l for l in det.wait_central.read_back if l.startswith("wait savings:")] == [
        "wait savings: the monthly saving is counted as if invested the same way (in the "
        "TFSA, untaxed) under keep renting, so waiting gains nothing from investing it, only "
        "from when it buys"]
