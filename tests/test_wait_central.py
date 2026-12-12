"""
Rent N years, then buy: the delayed purchase on the central line.

The wait option buys the owned option's own property, in the same world, at the
end of its purchase year k: the first year t >= N in which the renter's pile
(the year-0 capital plus the monthly saving, compounding at the renter's return)
covers buy-now's down-payment share of the year-t price, the buffer and the
cash closing costs at that price. Before k it pays the renter's lines; after k
the owner's non-financing flows, year for year as buy-now pays them, plus a loan
opened at k. What the pile holds above the purchase stays invested to the
horizon.

The identities pin the bookkeeping: with N = 0 the wait IS buy-now, and a wait
that never buys IS rent-forever.
"""

import copy
import dataclasses

import pytest

from hde.closing import closing_at
from hde.config import ConfigValidationError, load_config_dict
from hde.deterministic import compute_deterministic, _compute_house_option
from hde.wait import central_inputs, central_wait, load_wait, price_wait

H = 10


def _base(**over):
    raw = {
        "years": H,
        "province": "QC",
        "economic": {"mode": "nominal", "inflation_rate": 0.02},
        "house": {
            "initial_value": 500_000, "value_growth_rate": 0.03,
            "annual_maintenance_rate": 0.01,
            "down_payment": 50_000, "mortgage_rate": 0.05,
            "mortgage_rate_compounding": "effective_annual", "mortgage_term_years": 25,
            "mortgage_insurance": "auto", "purchase_costs": 5_000,
            "other_recurring_costs": [
                {"name": "property_tax", "annual_amount": 4_000, "escalation_rate": 0.02}],
        },
        "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.03,
                 "invested_down_payment": 60_000, "investment_return_rate": 0.06},
        "wait": {"years": 3},
    }
    for path, value in over.items():
        node = raw
        keys = path.split(".")
        for key in keys[:-1]:
            node = node.setdefault(key, {})
        if value is None:
            node.pop(keys[-1], None)
        else:
            node[keys[-1]] = copy.deepcopy(value)
    return raw


def _load(raw):
    """The loader's plan, beside its spec with the wait taken off: the
    identities price the plan by hand against the other options' own run."""
    spec = load_config_dict(copy.deepcopy(raw))
    return dataclasses.replace(spec, wait=None), spec.wait


def _run(raw):
    spec, plan = _load(raw)
    return spec, plan, central_wait(spec, plan)


# ---------------------------------------------------------------------------
# Identity 1: N = 0, no saving, the year-0 target exactly — the wait IS buy-now
# ---------------------------------------------------------------------------

IDENTITY_CASES = {
    "house, insured, single rate": {},
    "house, insured, a stated pile": {"house.down_payment": None, "house.cash_available": 60_000},
    "house, a renewal ladder": {"house.mortgage_renewal_years": 5,
                                "house.mortgage_renewal_rates": [0.06, 0.04]},
    "house, a crash hazard": {"house.price_shock": {"annual_hazard": 0.05,
                                                    "severity_mean": 0.2}},
    "house, an event": {"house.events": [{"name": "roof", "base_cost": 15_000,
                                          "expected_year": 6}]},
    "house, all cash": {"house.all_cash": True, "house.down_payment": None,
                        "house.mortgage_rate": None, "house.mortgage_term_years": None,
                        "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None},
    "condo, a reserve event and a ladder": {
        "house": None,
        "condo": {"initial_value": 400_000, "monthly_fee": 350, "value_growth_rate": 0.02,
                  "down_payment": 40_000, "mortgage_rate": 0.05,
                  "mortgage_rate_compounding": "effective_annual", "mortgage_term_years": 25,
                  "mortgage_insurance": "auto", "purchase_costs": 4_000,
                  "reserve_contribution_rate": 0.1, "reserve_initial_balance": 2_000,
                  "mortgage_renewal_years": 3, "mortgage_renewal_rates": 0.055,
                  "events": [{"name": "facade", "base_cost": 9_000, "expected_year": 4}]},
    },
}


@pytest.mark.parametrize("label", list(IDENTITY_CASES))
def test_waiting_zero_years_with_the_exact_target_is_buying_now(label):
    spec, plan = _load(_base(**IDENTITY_CASES[label]))
    name = plan.option
    inputs = central_inputs(spec, plan)
    price0 = inputs.owned.value[0]
    first = inputs.closing(0, price0)
    down0 = price0 if first.down is None else first.down
    purchase = dataclasses.replace(
        inputs.purchase, years=0, savings=tuple(0.0 for _ in inputs.purchase.savings),
        capital=down0 + first.cash_costs)
    total, record = price_wait(inputs.owned, inputs.rent_flows, inputs.growth, purchase,
                               inputs.closing)
    assert record.purchase_year == 0
    buy_now = getattr(compute_deterministic(spec), name).total_pv
    assert total == pytest.approx(buy_now, abs=0.01), label


def test_a_pile_above_the_target_stays_invested_and_is_credited_at_the_horizon():
    """What the pile holds above the purchase is not spent: it compounds at the
    renter's return to the horizon. At a return equal to the discount rate the
    extra capital charged at year 0 and its credit at H cancel, so the N = 0
    identity holds with any surplus."""
    spec, plan = _load(_base())
    inputs = central_inputs(spec, plan)
    price0 = inputs.owned.value[0]
    first = inputs.closing(0, price0)
    at_dr = [1 + spec.simulation.discount_rate] * H
    purchase = dataclasses.replace(
        inputs.purchase, years=0, savings=tuple(0.0 for _ in inputs.purchase.savings),
        capital=first.down + first.cash_costs + 40_000)
    total, record = price_wait(inputs.owned, inputs.rent_flows, at_dr, purchase,
                               inputs.closing)
    assert record.excess == pytest.approx(40_000, abs=1e-6)
    assert total == pytest.approx(compute_deterministic(spec).house.total_pv, abs=0.01)


# ---------------------------------------------------------------------------
# Identity 2: a wait that never buys IS rent-forever
# ---------------------------------------------------------------------------

RENT_CASES = {
    "plain": {},
    "other costs and an event": {
        "rent.other_recurring_costs": [{"name": "tenant insurance", "annual_amount": 300,
                                        "escalation_rate": 0.02}],
        "rent.events": [{"name": "move", "base_cost": 3_000, "expected_year": 4}]},
    "a reset hazard": {"rent.reset_hazard": 0.1, "rent.reset_to_monthly_rent": 2_400},
    "real mode": {"economic.mode": "real", "house.all_cash": True, "house.down_payment": None,
                  "house.mortgage_rate": None, "house.mortgage_term_years": None,
                  "house.mortgage_insurance": None,
                  "house.mortgage_rate_compounding": None},
}


@pytest.mark.parametrize("label", list(RENT_CASES))
def test_a_wait_that_never_buys_is_renting(label):
    spec, plan = _load(_base(**RENT_CASES[label]))
    inputs = central_inputs(spec, plan)
    purchase = dataclasses.replace(inputs.purchase, years=H,
                                   savings=tuple(0.0 for _ in inputs.purchase.savings))
    total, record = price_wait(inputs.owned, inputs.rent_flows, inputs.growth, purchase,
                               inputs.closing)
    assert record.purchase_year is None
    assert total == pytest.approx(compute_deterministic(spec).rent.total_pv, abs=0.01), label


def test_saving_at_the_discount_rate_changes_nothing_when_it_never_buys():
    """Savings are outlays, charged in their year; the pile they build is
    credited at the horizon. At a return equal to the discount rate the two
    cancel, so any saving leaves rent-forever unchanged — and dropping the
    outlay charge would make saving look free."""
    spec, plan = _load(_base())
    inputs = central_inputs(spec, plan)
    at_dr = [1 + spec.simulation.discount_rate] * H
    never = dataclasses.replace(inputs.purchase, years=H)
    flat = dataclasses.replace(never, savings=tuple(0.0 for _ in never.savings))
    saving = dataclasses.replace(never, savings=tuple(12_000.0 for _ in never.savings))
    without, _ = price_wait(inputs.owned, inputs.rent_flows, at_dr, flat, inputs.closing)
    with_saving, _ = price_wait(inputs.owned, inputs.rent_flows, at_dr, saving, inputs.closing)
    assert with_saving == pytest.approx(without, abs=0.01)


# ---------------------------------------------------------------------------
# One market, one clock
# ---------------------------------------------------------------------------

def test_the_price_at_k_is_buy_nows_value_track_and_a_crash_lowers_it():
    spec, plan, plain = _run(_base(**{"rent.invested_down_payment": 900_000}))
    k = plain.record.purchase_year
    growth = (1 + spec.house.value_growth_rate) * (1 + spec.economic.inflation_rate) - 1
    assert plain.record.price == pytest.approx(500_000 * (1 + growth) ** k, rel=1e-12)

    _spec, _plan, crashed = _run(_base(**{"house.price_shock": {"annual_hazard": 0.1,
                                                                "severity_mean": 0.25},
                                          "rent.invested_down_payment": 900_000}))
    assert crashed.record.purchase_year == k
    assert crashed.record.price < plain.record.price


def test_an_owner_line_in_year_k_plus_1_is_buy_nows_year_k_plus_1_amount():
    """A property-tax line escalates from TODAY, not from the purchase: the
    delayed owner's first bill is buy-now's bill in that same calendar year."""
    raw = _base(**{"house.annual_maintenance_rate": 0.0})
    spec, plan, central = _run(raw)
    k = central.record.purchase_year
    escalation = (1 + 0.02)  # the line's 2% as quoted, nominal run: used as typed
    assert central.record.owner_flows[0] == pytest.approx(4_000 * escalation ** (k + 1),
                                                          rel=1e-12)
    trace = []
    _compute_house_option(spec.house, spec.simulation, spec.economic, trace=trace)
    assert central.record.owner_flows == pytest.approx(trace[k:], rel=1e-12)


def test_the_montreal_knee_crossed_at_k_moves_the_closing_exactly():
    """An all-cash Montréal house under the $552,300 knee today and over it at
    k: the duty at k is the 2% bracket's on the then-price, and the user's own
    dollar costs are carried at inflation."""
    raw = _base(**{"house.all_cash": True, "house.down_payment": None,
                   "house.mortgage_rate": None, "house.mortgage_term_years": None,
                   "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None,
                   "house.initial_value": 540_000, "house.land_transfer_tax": "auto",
                   "house.municipality": "montreal",
                   "rent.invested_down_payment": 900_000, "wait.years": 2})
    spec, plan, central = _run(raw)
    record = central.record
    assert record.purchase_year == 2
    assert record.price > 552_300 > 540_000
    duty = (62_900 * 0.005 + (315_000 - 62_900) * 0.010 + (552_300 - 315_000) * 0.015
            + (record.price - 552_300) * 0.020)
    assert record.cash_costs == pytest.approx(5_000 * 1.02 ** 2 + duty, abs=1e-6)
    assert record.down == pytest.approx(record.price, rel=1e-12)


# ---------------------------------------------------------------------------
# The purchase year
# ---------------------------------------------------------------------------

def _zero_return(**over):
    return _base(**{"rent.investment_return_rate": 0.0, "wait.monthly_saving": 0, **over})


def _saved_to_n(raw, n=3):
    spec, plan = _load(raw)
    return sum(central_inputs(spec, plan).purchase.savings[:n])


def test_a_pile_at_the_target_buys_at_n_and_a_dollar_short_waits():
    spec, plan, probe = _run(_zero_return(**{"rent.invested_down_payment": 10_000_000}))
    target = probe.record.build[3].target          # the target at N = 3
    # D0 compounds at 0% and nothing is saved: the pile at N is D0 itself.
    _s, _p, at = _run(_zero_return(**{"rent.invested_down_payment": target}))
    assert at.record.purchase_year == 3
    saving = {"wait.monthly_saving": 500}
    short = _zero_return(**saving, **{
        "rent.invested_down_payment": target - 1 - _saved_to_n(_zero_return(**saving))})
    _s, _p, later = _run(short)
    assert later.record.build[3].pile == pytest.approx(target - 1, abs=1e-6)
    assert later.record.purchase_year == 4


def test_the_target_is_buy_nows_share_not_the_legal_minimum():
    """Buy-now puts 20% down. A pile covering 10% and the closing — twice the
    5% minimum — still waits: the comparison is timing, not leverage."""
    raw = _zero_return(**{"house.down_payment": 100_000})
    spec, plan, probe = _run(dict(raw, rent={**raw["rent"],
                                             "invested_down_payment": 10_000_000}))
    at_n = probe.record.build[3]
    ten_percent = 0.10 * at_n.price + (at_n.target - 0.20 * at_n.price)
    over = {"house.down_payment": 100_000, "wait.monthly_saving": 1_000}
    d0 = ten_percent - _saved_to_n(_zero_return(**over))
    assert d0 > 0
    _s, _p, waited = _run(_zero_return(**over, **{"rent.invested_down_payment": d0}))
    assert waited.record.build[3].pile == pytest.approx(ten_percent, rel=1e-12)
    assert waited.record.build[3].pile > 0.05 * at_n.price + (at_n.target - 0.20 * at_n.price)
    assert waited.record.purchase_year > 3
    assert waited.record.down == pytest.approx(0.20 * waited.record.price, rel=1e-12)


def test_a_central_line_short_through_the_last_year_is_refused_with_four_figures():
    raw = _zero_return(**{"rent.invested_down_payment": 20_000})
    spec, plan = _load(raw)
    with pytest.raises(ConfigValidationError) as caught:
        central_wait(spec, plan)
    message = str(caught.value)
    for phrase in ("year 9", "pile", "target", "short by", "a month"):
        assert phrase in message
    solved = float(message.split("A saving of $")[1].split(" a month")[0].replace(",", ""))
    _s, _p, reached = _run(_zero_return(**{"rent.invested_down_payment": 20_000,
                                           "wait.monthly_saving": solved}))
    assert reached.record.purchase_year == 3
    _s, _p, missed = _run(_zero_return(**{"rent.invested_down_payment": 20_000,
                                          "wait.monthly_saving": solved - 1}))
    assert missed.record.purchase_year > 3   # a dollar a month less misses N


def test_cost_gap_saves_what_owning_costs_above_renting():
    """The default saving: max(0, buy-now's cash outlay − the renter's), year by
    year in the run's dollars, on the affordability convention."""
    spec, plan, central = _run(_base())
    from hde.deterministic import _annual_costs_for_option
    own = _annual_costs_for_option("house", spec.house, spec.simulation, spec.economic)
    rent = _annual_costs_for_option("rent", spec.rent, spec.simulation, spec.economic)
    expected = [max(0.0, o - r) for o, r in zip(own, rent)]
    assert central_inputs(spec, plan).purchase.savings == pytest.approx(expected, rel=1e-12)


def test_a_typed_saving_is_todays_money_carried_at_inflation():
    spec, plan = _load(_base(**{"wait.monthly_saving": 1_000}))
    savings = central_inputs(spec, plan).purchase.savings
    assert savings[0] == pytest.approx(12_000, rel=1e-12)
    assert savings[4] == pytest.approx(12_000 * 1.02 ** 4, rel=1e-12)


# ---------------------------------------------------------------------------
# The rate at purchase
# ---------------------------------------------------------------------------

def _ladder(**over):
    return _base(**{"house.mortgage_rate": 0.04, "house.mortgage_renewal_years": 5,
                    "house.mortgage_renewal_rates": [0.05, 0.06], **over})


def test_the_loan_opens_at_the_ladders_rate_for_year_k_plus_1():
    spec, plan, central = _run(_ladder(**{"wait.years": 2, "rent.invested_down_payment": 0,
                                          "wait.monthly_saving": 1_050}))
    k = central.record.purchase_year
    assert k == 5
    assert central.record.opening_rate == pytest.approx(0.05)   # year 6: the first renewal
    assert any("today's quote" in w for w in central.warnings)  # N + 1 = 3 is in the first term


def test_the_rate_warning_is_silent_once_n_plus_1_is_past_the_first_term():
    _spec, _plan, central = _run(_ladder(**{"wait.years": 5,
                                            "rent.invested_down_payment": 900_000}))
    assert central.record.purchase_year == 5
    assert central.record.opening_rate == pytest.approx(0.05)
    assert not any("today's quote" in w for w in central.warnings)


def test_without_a_ladder_the_loan_opens_at_todays_quote_and_says_so():
    _spec, _plan, central = _run(_base(**{"rent.invested_down_payment": 900_000}))
    assert central.record.opening_rate == pytest.approx(0.05)
    assert any("today's quote" in w for w in central.warnings)


def test_a_stated_wait_rate_overrides_the_opening_rate():
    _spec, _plan, central = _run(_base(**{"rent.invested_down_payment": 900_000,
                                          "wait.mortgage_rate": 0.045,
                                          "house.mortgage_rate_compounding": "effective_annual"}))
    assert central.record.opening_rate == pytest.approx(0.045)


# ---------------------------------------------------------------------------
# The buffer
# ---------------------------------------------------------------------------

def test_the_buffer_raises_the_target_and_never_the_down_payment():
    spec, plan, central = _run(_base(**{"wait.buffer": 20_000,
                                        "rent.invested_down_payment": 900_000}))
    record = central.record
    k = record.purchase_year
    buffer_k = 20_000 * 1.02 ** k
    assert record.target == pytest.approx(record.down + record.cash_costs + buffer_k, rel=1e-12)
    assert record.pile >= record.target
    assert record.down == pytest.approx(0.1 * record.price, rel=1e-12)   # buy-now's 10%
    ltv_now = spec.house.mortgage_insurance.ltv
    assert (record.price - record.down) / record.price == pytest.approx(ltv_now, rel=1e-9)
    assert record.excess == pytest.approx(record.pile - record.down - record.cash_costs,
                                          rel=1e-12)


# ---------------------------------------------------------------------------
# Refusals, each fired and each widened to an allowed neighbour
# ---------------------------------------------------------------------------

REFUSED = {
    "N below 1": ({"wait.years": 0}, {"wait.years": 1}),
    "N at the horizon": ({"wait.years": H}, {"wait.years": H - 1}),
    "no rent block": ({"rent": None}, {}),
    "a financed wait in real mode": (
        {"economic.mode": "real"},
        {"economic.mode": "real", "house.all_cash": True, "house.down_payment": None,
         "house.mortgage_rate": None, "house.mortgage_term_years": None,
         "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None}),
    # An unset schedule defaults to auto beside a wait (test_wait_insurance_default.py);
    # an explicit none is still refused.
    "no premium schedule on a financed option": ({"house.mortgage_insurance": "none"}, {}),
    "a negative saving": ({"wait.monthly_saving": -1}, {"wait.monthly_saving": 0}),
    "a negative buffer": ({"wait.buffer": -1}, {"wait.buffer": 0}),
    "a saving that is neither dollars nor cost_gap": ({"wait.monthly_saving": "gap"},
                                                      {"wait.monthly_saving": "cost_gap"}),
    "an option that is not an owned block": ({"wait.option": "condo"},
                                             {"wait.option": "house"}),
    "an unknown key": ({"wait.yeras": 3}, {}),
    "a rate on an all-cash wait": (
        {"wait.mortgage_rate": 0.05, "house.all_cash": True, "house.down_payment": None,
         "house.mortgage_rate": None, "house.mortgage_term_years": None,
         "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None},
        {"house.all_cash": True, "house.down_payment": None,
         "house.mortgage_rate": None, "house.mortgage_term_years": None,
         "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None}),
    "an anchor-sourced wait rate": (
        # the anchor's own figure, so the source echo accepts the declaration
        # and the wait's own refusal is the one that fires
        {"wait.mortgage_rate": 0.0401,
         "sources": {"wait.mortgage_rate": "anchor:mortgage_rate.contracted_5y_insured"}},
        {"wait.mortgage_rate": 0.05, "sources": {"wait.mortgage_rate": "assistant"}}),
    "an FHSA still saving": (
        {"tax": {"marginal_rate": 0.3, "fhsa": {"balance": 8_000, "annual_contribution": 8_000,
                                                "years_until_purchase": 1},
                 "renter_capital": {"tfsa": 44_000, "taxable": 0}},
         "house.first_time_buyer": True},
        {"tax": {"marginal_rate": 0.3, "fhsa": {"balance": 8_000, "annual_contribution": 0,
                                                "years_until_purchase": 0},
                 "renter_capital": {"tfsa": 892_000, "taxable": 0}},
         "house.first_time_buyer": True}),
    "an HBP withdrawal": (
        {"tax": {"marginal_rate": 0.3, "hbp_withdrawal": 10_000,
                 "renter_capital": {"tfsa": 50_000, "rrsp": 10_000}},
         "house.first_time_buyer": True},
        {"tax": {"marginal_rate": 0.3, "renter_capital": {"tfsa": 900_000}},
         "house.first_time_buyer": True}),
    "RRSP money in the renter's capital": (
        {"tax": {"marginal_rate": 0.3,
                 "renter_capital": {"tfsa": 50_000, "rrsp": 10_000, "taxable": 0}}},
        {"tax": {"marginal_rate": 0.3,
                 "renter_capital": {"tfsa": 900_000, "rrsp": 0, "taxable": 0}}}),
}


# The phrase each refusal's own message carries, so a row cannot pass on
# another guard (or the loader) refusing the same config first.
REFUSED_BY = {
    "N below 1": "wait.years=0 is outside 1 to 9",
    "N at the horizon": "wait.years=10 is outside 1 to 9",
    "no rent block": "needs a rent: block",
    "a financed wait in real mode": "economic.mode: nominal only",
    "no premium schedule on a financed option": "no premium schedule",
    "a negative saving": "a saving cannot be negative",
    "a negative buffer": "the cushion cannot be negative",
    "a saving that is neither dollars nor cost_gap": "dollars a month or 'cost_gap'",
    "an option that is not an owned block": "has no condo: block",
    "an unknown key": "unknown key 'wait.yeras'",
    "a rate on an all-cash wait": "bought all cash",
    "an anchor-sourced wait rate": "anchors no future mortgage rate",
    "an FHSA still saving": "years_until_purchase=1",
    "an HBP withdrawal": "tax.hbp_withdrawal",
    "RRSP money in the renter's capital": "tax.renter_capital.rrsp is $10,000",
}


def _two_owned(**over):
    return _base(**{"condo": {"initial_value": 400_000, "monthly_fee": 350, "all_cash": True},
                    **over})


@pytest.mark.parametrize("label", list(REFUSED))
def test_each_refusal_fires_and_its_neighbour_is_allowed(label):
    refused, allowed = REFUSED[label]
    with pytest.raises(ConfigValidationError) as caught:
        _run(_base(**refused))
    # An unknown key is the loader's one refusal for every section, not the wait's.
    assert str(caught.value).startswith("wait: ") or label == "an unknown key", label
    assert REFUSED_BY[label] in str(caught.value), label
    _run(_base(**{"rent.invested_down_payment": 900_000, **allowed}))


def test_a_rent_only_config_has_nothing_to_buy():
    raw = _base(**{"house": None})
    with pytest.raises(ConfigValidationError, match="needs an owned block"):
        _load(raw)


def test_two_owned_blocks_need_the_option_named():
    with pytest.raises(ConfigValidationError, match="option"):
        _load(_two_owned())
    _spec, plan = _load(_two_owned(**{"wait.option": "condo"}))
    assert plan.option == "condo"


def test_a_market_scenario_or_a_rate_file_is_refused():
    spec, _plan = _load(_base())
    for field, value in (("market_scenario", object()), ("renewal_rate_paths", object())):
        with pytest.raises(ConfigValidationError):
            load_wait(_base(), dataclasses.replace(spec, **{field: value}))


def test_a_zero_price_never_reaches_the_wait():
    """Buy-now's share needs a price; the loader already refuses a zero one."""
    raw = _two_owned(**{"wait.option": "condo", "condo.initial_value": 0})
    with pytest.raises(ConfigValidationError, match="initial_value must be > 0"):
        _load(raw)


# ---------------------------------------------------------------------------
# The renter's tax treatment of the pile
# ---------------------------------------------------------------------------

TAXED = {"tax": {"marginal_rate": 0.4, "fhsa": {"balance": 8_000, "annual_contribution": 0,
                                                 "years_until_purchase": 0},
                 "renter_capital": {"tfsa": 30_000, "taxable": 22_000}},
         "house.first_time_buyer": True}


def test_a_taxed_pile_that_never_buys_is_the_taxed_renter():
    """The shares compound as the renter's do — the taxable share after tax,
    the FHSA share haircut at the retirement rate when it is never spent on a
    home — so a wait that never buys is rent-forever under the same tax: block."""
    spec, plan = _load(_base(**TAXED))
    inputs = central_inputs(spec, plan)
    never = dataclasses.replace(inputs.purchase, years=H,
                                savings=tuple(0.0 for _ in inputs.purchase.savings))
    total, record = price_wait(inputs.owned, inputs.rent_flows, inputs.growth, never,
                               inputs.closing, inputs.taxable_growth)
    assert record.purchase_year is None
    assert total == pytest.approx(compute_deterministic(spec).rent.total_pv, abs=0.01)


def test_the_purchase_spends_the_fhsa_then_the_taxed_money_then_the_sheltered():
    """The FHSA is tax-free only for a home, so it goes first; then the taxed
    account, so what stays invested keeps its shelter."""
    raw = _base(**TAXED, **{"rent.invested_down_payment": 230_000, "wait.monthly_saving": 0,
                            "tax.renter_capital": {"tfsa": 200_000, "taxable": 22_000}})
    spec, plan, central = _run(raw)
    record = central.record
    k = record.purchase_year
    sheltered, fhsa, taxable = record.excess_accounts
    assert fhsa == 0.0 and taxable == 0.0
    assert sheltered == pytest.approx(record.excess, rel=1e-12)
    taxed_k = 22_000 * central_inputs(spec, plan).taxable_growth[0] ** k
    spent_from_shelter = record.down + record.cash_costs - 8_000 * 1.06 ** k - taxed_k
    assert sheltered == pytest.approx(200_000 * 1.06 ** k - spent_from_shelter, rel=1e-12)


def test_savings_join_the_sheltered_account_untaxed():
    raw = _base(**TAXED, **{"wait.monthly_saving": 1_000})
    spec, plan = _load(raw)
    inputs = central_inputs(spec, plan)
    assert inputs.purchase.capital_split == pytest.approx((30_000, 8_000, 22_000))
    assert inputs.taxable_growth[0] < inputs.growth[0]


def test_taxed_savings_are_sheltered_so_saving_at_the_discount_rate_changes_nothing():
    """Savings compound untaxed (the read-back names it: counted the same way
    under keep renting since item 3, so it favours no option).
    At a gross return equal to the discount rate a sheltered saving and its
    credit cancel; a saving put in the taxed account would not."""
    spec, plan = _load(_base(**TAXED))
    inputs = central_inputs(spec, plan)
    at_dr = [1 + spec.simulation.discount_rate] * H
    never = dataclasses.replace(inputs.purchase, years=H)
    flat = dataclasses.replace(never, savings=tuple(0.0 for _ in never.savings))
    saving = dataclasses.replace(never, savings=tuple(12_000.0 for _ in never.savings))
    without, _ = price_wait(inputs.owned, inputs.rent_flows, at_dr, flat, inputs.closing,
                            inputs.taxable_growth)
    with_saving, _ = price_wait(inputs.owned, inputs.rent_flows, at_dr, saving, inputs.closing,
                                inputs.taxable_growth)
    assert with_saving == pytest.approx(without, abs=0.01)


# ---------------------------------------------------------------------------
# An interior purchase, by hand: 0 < k < H
# ---------------------------------------------------------------------------

def test_an_interior_purchase_prices_every_leg_by_hand():
    """N = k = 3, 20% down (no premium), a 5% single-rate 25-year loan: the
    rent to year 3, the loan's payments in years 4..10 and its balance at 10,
    each against its own closed form."""
    raw = _base(**{"house.down_payment": 100_000, "rent.invested_down_payment": 900_000,
                   "wait.monthly_saving": 0})
    spec, plan, central = _run(raw)
    record, parts = central.record, central.result.breakdown
    k, dr = 3, spec.simulation.discount_rate
    assert record.purchase_year == k
    price = 500_000 * 1.03 ** k
    loan = 0.8 * price
    payment = loan * 0.05 / (1 - 1.05 ** -25)
    assert record.loan == pytest.approx(loan, rel=1e-12)
    assert parts["rent_pv"] == pytest.approx(
        sum(24_000 * 1.03 ** t / (1 + dr) ** t for t in range(1, k + 1)), rel=1e-12)
    assert parts["mortgage_pv"] == pytest.approx(
        sum(payment / (1 + dr) ** t for t in range(k + 1, H + 1)), rel=1e-12)
    y = H - k
    balance = loan * 1.05 ** y - payment * (1.05 ** y - 1) / 0.05
    sale = 500_000 * 1.03 ** H * (1 - spec.house.selling_cost_rate)
    assert parts["terminal_equity_pv"] == pytest.approx(-(sale - balance) / (1 + dr) ** H,
                                                        rel=1e-12)
    excess = 900_000 * 1.06 ** k - 0.2 * price - 5_000 * 1.02 ** k
    assert parts["invested_excess_pv"] == pytest.approx(
        -excess * 1.06 ** (H - k) / (1 + dr) ** H, rel=1e-12)


def test_the_loan_renews_on_the_calendar_ladder_from_its_own_opening():
    """Bought at k = 6 on a 5-year ladder (4%, then 5%, 6%, 7%): the loan opens
    in year 7 at 5% and renews in years 12, 17, 22 and 27 at the rate in force
    in each — past the horizon too, so the record names the whole contract."""
    raw = _base(**{"house.mortgage_rate": 0.04, "house.mortgage_renewal_years": 5,
                   "house.mortgage_renewal_rates": [0.05, 0.06, 0.07],
                   "wait.years": 6, "rent.invested_down_payment": 900_000})
    _spec, _plan, central = _run(raw)
    assert central.record.purchase_year == 6
    assert central.record.loan_rates == pytest.approx((0.05, 0.06, 0.07, 0.07, 0.07))


def test_the_solved_saving_reaches_the_target_under_a_tax_block():
    raw = _base(**TAXED, **{"rent.investment_return_rate": 0.08,
                            "rent.invested_down_payment": 20_000,
                            "tax.renter_capital": {"tfsa": 6_000, "taxable": 6_000},
                            "wait.monthly_saving": 0, "house.value_growth_rate": 0.2})
    spec, plan = _load(raw)
    with pytest.raises(ConfigValidationError) as caught:
        central_wait(spec, plan)
    solved = float(str(caught.value).split("A saving of $")[1].split(" a month")[0].replace(",", ""))
    _s, _p, reached = _run(dict(raw, wait={**raw["wait"], "monthly_saving": solved}))
    assert reached.record.purchase_year == 3
    _s, _p, missed = _run(dict(raw, wait={**raw["wait"], "monthly_saving": solved - 1}))
    assert missed.record.purchase_year > 3


@pytest.mark.parametrize("over,phrase", [
    ({"wait": 3}, "must be a mapping"),
    ({"wait.option": "townhouse"}, "must be house or condo"),
    ({"wait.years": 2.5}, "whole number"),
    ({"wait.mortgage_rate": -0.01}, "must be >= 0"),
])
def test_malformed_wait_values_are_refused(over, phrase):
    with pytest.raises(ConfigValidationError, match=phrase):
        _run(_base(**over))
    if "wait.mortgage_rate" in over:
        _run(_base(**{"wait.mortgage_rate": 0.0, "rent.invested_down_payment": 900_000}))


# ---------------------------------------------------------------------------
# Step 2 review pins
# ---------------------------------------------------------------------------

def test_the_quoted_saving_is_rounded_up_so_it_reaches_the_target_at_n():
    """The exact saving here is $733.9807 a month. Rounded to the nearest cent
    ($733.98) the pile falls $0.05 short and buys a year late; the quote is
    rounded UP to the cent, so feeding it back buys at N, and a cent less
    does not."""
    raw = _base(**{"rent.invested_down_payment": 10_000, "wait.monthly_saving": 0,
                   "wait.years": 5})
    spec, plan = _load(raw)
    with pytest.raises(ConfigValidationError) as caught:
        central_wait(spec, plan)
    quoted = float(str(caught.value).split("A saving of $")[1].split(" a month")[0].replace(",", ""))
    assert quoted == 733.99
    _s, _p, reached = _run(_base(**{"rent.invested_down_payment": 10_000,
                                    "wait.monthly_saving": quoted, "wait.years": 5}))
    assert reached.record.purchase_year == 5
    _s, _p, missed = _run(_base(**{"rent.invested_down_payment": 10_000,
                                   "wait.monthly_saving": round(quoted - 0.01, 2),
                                   "wait.years": 5}))
    assert missed.record.purchase_year > 5


def test_the_taxed_money_left_after_the_purchase_grows_after_tax():
    """TFSA $10,000, taxable $70,000, FHSA $8,000 at a 45% marginal rate and
    $500 a month: bought at k = 3, the FHSA and part of the taxable account
    are spent and $28,439.93 taxable is left. It grows at 6% less the tax on
    half the gain (4.65%) to the horizon; the TFSA's rest grows at 6%."""
    raw = _base(**TAXED, **{"tax.marginal_rate": 0.45,
                            "tax.renter_capital": {"tfsa": 10_000, "taxable": 70_000},
                            "rent.invested_down_payment": 88_000,
                            "wait.monthly_saving": 500})
    spec, _plan, central = _run(raw)
    record = central.record
    assert record.purchase_year == 3
    sheltered, fhsa, taxable = record.excess_accounts
    assert fhsa == 0.0
    assert taxable == pytest.approx(28_439.93, abs=0.005)
    dr = spec.simulation.discount_rate
    credit = sheltered * 1.06 ** (H - 3) + taxable * 1.0465 ** (H - 3)
    assert central.result.breakdown["invested_excess_pv"] == pytest.approx(
        -credit / (1 + dr) ** H, rel=1e-12)


def test_the_rate_warning_fires_when_n_plus_1_is_the_first_terms_last_year():
    """N = 4 on a 5-year term: the earliest loan opens in year 5, still the
    first term, so it opens at today's quote and says so."""
    _spec, _plan, central = _run(_ladder(**{"wait.years": 4,
                                            "rent.invested_down_payment": 900_000}))
    assert central.record.purchase_year == 4
    assert any("today's quote" in w for w in central.warnings)


# ---------------------------------------------------------------------------
# The read-back lines the central line carries (printed once a surface serves it)
# ---------------------------------------------------------------------------

def _line(central, start):
    lines = [l for l in central.read_back if l.startswith(start)]
    assert len(lines) == 1, central.read_back
    return lines[0]


def test_a_typed_saving_reads_in_todays_dollars_rising_with_inflation():
    _s, _p, central = _run(_base(**{"wait.monthly_saving": 1_000,
                                    "rent.invested_down_payment": 900_000}))
    assert _line(central, "wait saving:") == (
        "wait saving: $1,000 a month, in today's dollars, rising with inflation")


def test_the_default_saving_reads_as_the_cost_gap():
    _s, _p, central = _run(_base(**{"rent.invested_down_payment": 900_000}))
    assert "cost_gap" in _line(central, "wait saving:")


def test_the_loan_rate_line_names_whose_figure_it_is():
    _s, _p, stated = _run(_base(**{"rent.invested_down_payment": 900_000,
                                   "wait.mortgage_rate": 0.045}))
    assert _line(stated, "wait loan rate:") == (
        "wait loan rate: 4.50% effective from year 4 — wait.mortgage_rate, as stated")
    _s, _p, path = _run(_ladder(**{"wait.years": 5, "rent.invested_down_payment": 900_000}))
    assert _line(path, "wait loan rate:") == (
        "wait loan rate: 5.00% effective from year 6 — house's rate path, the rate in force "
        "that year")


def test_the_spend_order_is_named_with_its_direction_and_its_size():
    """FHSA, then taxed, then sheltered: the order that keeps the shelter. It
    favours waiting, so the line states what the reverse order (sheltered,
    then taxed, then FHSA) would add to the wait's cost on this run."""
    raw = _base(**TAXED, **{"tax.marginal_rate": 0.45,
                            "tax.renter_capital": {"tfsa": 10_000, "taxable": 70_000},
                            "rent.invested_down_payment": 88_000,
                            "wait.monthly_saving": 500})
    spec, plan, central = _run(raw)
    inputs = central_inputs(spec, plan)
    reverse = dataclasses.replace(inputs.purchase, spend_order=(0, 2, 1))
    alt, alt_record = price_wait(inputs.owned, inputs.rent_flows, inputs.growth, reverse,
                                 inputs.closing, inputs.taxable_growth)
    assert alt_record.excess_accounts[0] == 0.0        # the TFSA went first
    added = alt - central.result.total_pv
    assert added > 0
    assert _line(central, "wait spend order:") == (
        "wait spend order: the purchase spends the FHSA, then the taxed account, then the "
        f"TFSA, so what stays invested keeps its shelter — this favours waiting; the "
        f"reverse order would add ${added:,.0f} to the wait's cost on this run")
    assert _line(central, "wait savings:") == (
        "wait savings: the monthly saving is counted as if invested the same way (in the TFSA, "
        "untaxed) under keep renting, so waiting gains nothing from investing it, only from "
        "when it buys")


def test_without_a_tax_block_there_is_no_spend_order_to_name():
    _s, _p, central = _run(_base(**{"rent.invested_down_payment": 900_000}))
    assert not any(l.startswith("wait spend order:") for l in central.read_back)
    # a 6% return against a 5.06% discount rate: the parity charge moves, so
    # it is read back, without the TFSA (ruling 2026-12-08)
    assert _line(central, "wait savings:") == (
        "wait savings: the monthly saving is counted as if invested the same way under keep "
        "renting, so waiting gains nothing from investing it, only from when it buys")


def test_a_saving_with_cents_reads_back_to_the_cent():
    _s, _p, central = _run(_base(**{"wait.monthly_saving": 733.99,
                                    "rent.invested_down_payment": 900_000}))
    assert _line(central, "wait saving:").startswith("wait saving: $733.99 a month")


def test_a_spend_order_that_changes_nothing_is_not_named():
    """One account (a TFSA only): the reverse order spends the same money, so
    there is no direction to name."""
    raw = _base(**{"tax": {"marginal_rate": 0.4, "renter_capital": {"tfsa": 900_000}},
                   "rent.invested_down_payment": 900_000})
    _s, _p, central = _run(raw)
    assert central.record.purchase_year == 3
    assert not any(l.startswith("wait spend order:") for l in central.read_back)
    assert any(l.startswith("wait savings:") for l in central.read_back)
