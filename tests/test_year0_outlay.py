"""
The year-0 outlay: every dollar that leaves the buyer's pile at closing is
charged once, in every capital mode.

The present value charges year 0 as `downpayment_pv + purchase_costs_pv`, on
the central line and on every Monte Carlo path alike. So for each capital mode
that sum must equal the cash that left at closing, built here from the
records' own parts, never from `purchase_costs` itself:

* a stated pile (`cash_available`): the pile plus a first-time buyer's FHSA
  refunds and HBP withdrawal — the whole pile is spent;
* a typed down payment: that down payment, the additions, the stated costs,
  the transfer tax (net of any rebate) and the premium tax;
* all cash: the price, the stated costs and the transfer tax.

And `purchase_costs_pv` alone is stated + transfer tax + premium tax in every
financed mode: the premium tax is cash at closing whichever way the capital
was typed (an insured pile used to leave it out, so its PV was short by the
tax: $957.42 on the shipped Montréal example).
"""

import copy
import os

import numpy as np
import pytest
import yaml

from hde.config import load_config_dict
from hde.deterministic import compute_deterministic
from hde.monte_carlo import run_monte_carlo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _example():
    with open(os.path.join(ROOT, "examples", "first_time_buyer_montreal.yaml")) as fh:
        raw = yaml.safe_load(fh)
    raw.pop("sources", None)
    return raw


def _config(option, mode, *, insured, first_time):
    """The Montréal example, its condo moved to `option`, in one capital mode.

    `mode` is "pile", "down" or "all_cash". Insured: $60,000 on $450,000
    (under 20%); uninsured: $140,000. A non-first-time buyer drops the FHSA
    and HBP (they are first-home programs) but keeps the tax: block."""
    raw = _example()
    block = raw.pop("condo")
    if option == "house":
        block.pop("monthly_fee")
    amount = 60_000 if insured else 140_000
    block.pop("cash_available")
    if mode == "pile":
        block["cash_available"] = amount
    elif mode == "down":
        block["down_payment"] = amount
    else:
        block["all_cash"] = True
        for key in ("mortgage_insurance", "mortgage_rate", "mortgage_rate_compounding",
                    "mortgage_term_years"):
            block.pop(key)
    block["first_time_buyer"] = first_time
    if not first_time or mode == "all_cash":
        raw["tax"].pop("fhsa")
        raw["tax"].pop("hbp_withdrawal")
        raw["tax"]["renter_capital"]["taxable"] = 30_000   # the shares still sum to $75,000
    raw[option] = block
    return raw


CASES = [
    (option, mode, insured, first_time)
    for option in ("condo", "house")
    for mode in ("pile", "down", "all_cash")
    for insured in ((True, False) if mode != "all_cash" else (False,))
    for first_time in ((True, False) if mode != "all_cash" else (False,))
]


def _ids(case):
    option, mode, insured, first_time = case
    return f"{option}-{mode}-{'insured' if insured else 'uninsured'}-{'ftb' if first_time else 'not-ftb'}"


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_each_closing_dollar_is_charged_once_at_year_0(case):
    option, mode, insured, first_time = case
    raw = _config(option, mode, insured=insured, first_time=first_time)
    spec = load_config_dict(copy.deepcopy(raw))
    opt = getattr(spec, option)
    breakdown = getattr(compute_deterministic(spec), option).breakdown

    additions = spec.tax.day_one_additions if first_time else 0.0
    transfer = opt.land_transfer_tax
    insurance = opt.mortgage_insurance
    stated = transfer.stated_purchase_costs
    premium_tax = insurance.premium_tax if insurance is not None else 0.0
    assert (insurance is not None and insurance.premium_tax > 0) == (insured and mode != "all_cash")
    assert first_time == (additions > 0)

    # purchase_costs_pv is the cash closing costs, each part once, net of
    # Québec's first-time-buyer credit (cash back the same year, 0 elsewhere)
    credit = transfer.credit
    assert (credit > 0) == (first_time and mode != "all_cash")
    assert breakdown["purchase_costs_pv"] == pytest.approx(
        stated + transfer.total + premium_tax - credit, abs=1e-6)

    year0 = breakdown["downpayment_pv"] + breakdown["purchase_costs_pv"]
    block = raw[option]
    if mode == "pile":
        expected = block["cash_available"] + additions - credit
    elif mode == "down":
        expected = (block["down_payment"] + additions + stated + transfer.total + premium_tax
                    - credit)
    else:
        expected = block["initial_value"] + stated + transfer.total
    assert year0 == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("option", ["condo", "house"])
def test_an_insured_pile_and_the_typed_down_payment_it_nets_to_price_the_same(option):
    """The insured pile nets to a down payment; typing that down payment
    instead gives the same loan, the same premium and the same cash at
    closing, so the two must price the same — on the central line and on
    every seeded Monte Carlo path."""
    pile = _config(option, "pile", insured=True, first_time=True)
    pile["simulation"]["num_sims"] = 200
    spec_pile = load_config_dict(copy.deepcopy(pile))
    netted = getattr(spec_pile, option)
    typed = copy.deepcopy(pile)
    typed[option].pop("cash_available")
    typed[option]["down_payment"] = netted.down_payment - spec_pile.tax.day_one_additions
    spec_typed = load_config_dict(typed)
    assert getattr(spec_typed, option).down_payment == pytest.approx(netted.down_payment, abs=1e-6)
    assert getattr(spec_typed, option).financed_purchase_costs == pytest.approx(
        netted.financed_purchase_costs, abs=1e-6)
    assert netted.mortgage_insurance.premium_tax > 0

    central = [getattr(compute_deterministic(s), option).total_pv for s in (spec_pile, spec_typed)]
    assert central[0] == pytest.approx(central[1], abs=1e-6)

    paths = [getattr(run_monte_carlo(s), option).pvs for s in (spec_pile, spec_typed)]
    assert np.allclose(paths[0], paths[1], rtol=0, atol=1e-6)


def test_the_shipped_montreal_pile_is_spent_whole_at_year_0():
    """$60,000 typed + $17,889.40 of first-time additions, all of it out at
    closing: the down payment, the stated $2,000, the Montréal duty and the
    $957.42 premium tax; Québec's first-time-buyer credit, the whole $4,860.50
    duty (under its first $5,000), comes back the same year."""
    spec = load_config_dict(_example())
    breakdown = compute_deterministic(spec).condo.breakdown
    assert spec.condo.land_transfer_tax.credit == pytest.approx(4_860.50, abs=0.005)
    assert breakdown["downpayment_pv"] + breakdown["purchase_costs_pv"] == pytest.approx(
        60_000 + 15_000 + 2_889.40 - 4_860.50, abs=0.005)
    assert spec.condo.mortgage_insurance.premium_tax == pytest.approx(957.42, abs=0.005)


VARIANTS = {
    # Toronto, first-time: both rebates net the transfer tax (rebate > 0)
    "toronto rebate": {"province": "ON", "municipality": "toronto", "initial_value": 650_000},
    # closing costs as a rate of the price, not dollars
    "rate closing costs": {"purchase_costs": None, "purchase_costs_rate": 0.01},
}


@pytest.mark.parametrize("mode", ["pile", "down"])
@pytest.mark.parametrize("variant", list(VARIANTS))
def test_a_rebate_and_rate_costs_are_charged_once_too(variant, mode):
    raw = _config("condo", mode, insured=True, first_time=True)
    block = raw["condo"]
    for key, value in VARIANTS[variant].items():
        if key == "province":
            raw["province"] = value
        elif value is None:
            block.pop(key)
        else:
            block[key] = value
    spec = load_config_dict(copy.deepcopy(raw))
    opt = spec.condo
    breakdown = compute_deterministic(spec).condo.breakdown
    transfer, insurance = opt.land_transfer_tax, opt.mortgage_insurance
    assert insurance is not None and insurance.premium_tax > 0
    if variant == "toronto rebate":
        assert transfer.rebate > 0
    else:
        assert transfer.stated_purchase_costs == pytest.approx(0.01 * block["initial_value"])
    costs = transfer.stated_purchase_costs + transfer.total + insurance.premium_tax
    # Toronto has no credit; the Montréal rate-costs variant nets Québec's
    credit = transfer.credit
    assert (credit > 0) == (variant != "toronto rebate")
    assert breakdown["purchase_costs_pv"] == pytest.approx(costs - credit, abs=1e-6)
    additions = spec.tax.day_one_additions
    expected = (block["cash_available"] + additions if mode == "pile"
                else block["down_payment"] + additions + costs) - credit
    assert breakdown["downpayment_pv"] + breakdown["purchase_costs_pv"] == pytest.approx(expected, abs=1e-6)
