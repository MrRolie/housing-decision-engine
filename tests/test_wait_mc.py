"""
Rent N years, then buy, on every Monte Carlo path (A.7): one path, one market.

The wait takes no draw of its own. Each path reads the owned option's own flows
and value track, the renter's flows (escalation shock, reset year, events,
other costs) and the renter's per-year portfolio return, and prices the wait
with the same `price_wait` the central line uses, its purchase year k its own.

The identities pin the bookkeeping on every path: with N = 0 and the exact
year-0 target the wait IS buy-now's path, with N = H it IS the renter's path;
with every channel frozen every path IS the central line.
"""

import copy
import dataclasses

import numpy as np
import pytest

from hde.decomposition import CHANNELS
from hde.monte_carlo import addressed_streams, run_monte_carlo
from hde.wait import central_inputs, central_wait
from tests.test_wait_central import H, _base, _load


UNCERTAIN = {
    "simulation": {"num_sims": 120, "random_seed": 7, "value_growth_vol": 0.08,
                   "house_maintenance_vol": 0.2, "condo_fee_vol": 0.1,
                   "other_cost_vol": 0.05, "rent_escalation_vol": 0.3,
                   "investment_return_vol": 0.12, "corr_inflation_other": 0.4,
                   "corr_inflation_event_cost": 0.3},
    "economic.inflation_vol": 0.01,
}

HOUSE_EVENT = {"house.events": [{"name": "roof", "base_cost": 15_000, "expected_year": 6,
                                 "timing_std_years": 2, "cost_vol": 0.2}],
               "house.price_shock": {"annual_hazard": 0.05, "severity_mean": 0.2}}

RENT_LINES = {"rent.other_recurring_costs": [{"name": "parking", "annual_amount": 1_200,
                                              "escalation_rate": 0.02}],
              "rent.events": [{"name": "move", "base_cost": 3_000, "expected_year": 4,
                               "timing_std_years": 1, "cost_vol": 0.1}]}

RESET = {"rent.reset_hazard": 0.1, "rent.reset_to_monthly_rent": 2_400,
         "rent.reset_market_escalation_rate": 0.035}

CONDO = {"house": None,
         "condo": {"initial_value": 400_000, "monthly_fee": 350, "value_growth_rate": 0.02,
                   "down_payment": 40_000, "mortgage_rate": 0.05,
                   "mortgage_rate_compounding": "effective_annual", "mortgage_term_years": 25,
                   "mortgage_insurance": "auto", "purchase_costs": 4_000,
                   "reserve_contribution_rate": 0.1, "reserve_initial_balance": 2_000,
                   "other_recurring_costs": [{"name": "tax", "annual_amount": 3_000,
                                              "escalation_rate": 0.02}],
                   "events": [{"name": "facade", "base_cost": 9_000, "expected_year": 4,
                               "timing_std_years": 1, "cost_vol": 0.2}]}}

ALL_CHANNELS = [c.id for c in CHANNELS]

TAXED = {"tax": {"marginal_rate": 0.4, "fhsa": {"balance": 8_000, "annual_contribution": 0,
                                                 "years_until_purchase": 0},
                 "renter_capital": {"tfsa": 30_000, "taxable": 22_000}},
         "house.first_time_buyer": True}


def _w(spec, plan):
    """The spec carrying the plan: the wait's one home."""
    return dataclasses.replace(spec, wait=plan)


def _uncertain(**over):
    merged = {**UNCERTAIN, **over}
    raw = _base(**{k: v for k, v in merged.items() if k != "simulation"})
    raw["simulation"] = {**UNCERTAIN["simulation"], **merged.get("simulation", {})}
    return raw


def _with_years(raw, years, **plan_over):
    spec, plan = _load(raw)
    return spec, dataclasses.replace(plan, years=years, **plan_over)


def _exact_target(raw, option="house"):
    """The config whose renter holds exactly buy-now's year-0 cash, saving 0."""
    spec, plan = _load(raw)
    inputs = central_inputs(spec, plan)
    first = inputs.closing(0, inputs.owned.value[0])
    down0 = inputs.owned.value[0] if first.down is None else first.down
    out = copy.deepcopy(raw)
    out["rent"]["invested_down_payment"] = down0 + first.cash_costs
    out.setdefault("wait", {})["monthly_saving"] = 0
    return out


# ---------------------------------------------------------------------------
# Identity 1 on every path: N = 0 with the exact target is buy-now
# ---------------------------------------------------------------------------

N0_CASES = {
    "house, value vol, a crash, a jittered event": {**HOUSE_EVENT},
    "condo, a reserve-covered event": {**CONDO},
    "house, a renewal ladder": {"house.mortgage_renewal_years": 5,
                                "house.mortgage_renewal_rates": [0.06, 0.04]},
    "condo, a crash": {**CONDO, "condo.price_shock": {"annual_hazard": 0.2,
                                                      "severity_mean": 0.2}},
}


@pytest.mark.parametrize("label", list(N0_CASES))
def test_waiting_zero_years_is_buy_nows_path_on_every_path(label):
    raw = _exact_target(_uncertain(**N0_CASES[label]))
    spec, plan = _with_years(raw, 0)
    mc = run_monte_carlo(_w(spec, plan))
    buy_now = getattr(mc, plan.option).pvs
    assert (mc.wait_paths.purchase_year == 0).all()
    assert mc.wait.pvs == pytest.approx(buy_now, abs=0.01), label


# ---------------------------------------------------------------------------
# Identity 2 on every path: N = H never buys and is the renter
# ---------------------------------------------------------------------------

NH_CASES = {
    "escalation shock, portfolio vol": {},
    "other costs and events, drawn": {**RENT_LINES},
    "other costs at zero vol": {**RENT_LINES, "simulation": {"other_cost_vol": 0.0}},
    "a drawn lease reset": {**RESET},
    "a flat portfolio (no return vol, no inflation vol)": {
        "simulation": {"investment_return_vol": 0.0}, "economic.inflation_vol": 0.0},
    "a portfolio on the inflation path only": {"simulation": {"investment_return_vol": 0.0}},
    "a tax block": {**TAXED},
    "a tax block, portfolio vol and a reset": {**TAXED, **RESET},
}


@pytest.mark.parametrize("label", list(NH_CASES))
def test_a_wait_that_never_buys_is_the_renters_path_on_every_path(label):
    raw = _uncertain(**NH_CASES[label])
    raw.setdefault("wait", {})["monthly_saving"] = 0
    spec, plan = _with_years(raw, H)
    mc = run_monte_carlo(_w(spec, plan))
    assert (mc.wait_paths.purchase_year == -1).all()
    assert mc.wait.pvs == pytest.approx(mc.rent.pvs, abs=0.01), label


def test_the_frozen_shelter_mix_is_the_renters_path_too():
    raw = _uncertain(**RESET, **RENT_LINES)
    raw["wait"]["monthly_saving"] = 0
    spec, plan = _with_years(raw, H)
    mc = run_monte_carlo(_w(spec, plan), addressed_streams(7), freeze={5})
    assert mc.wait.pvs == pytest.approx(mc.rent.pvs, abs=0.01)


# ---------------------------------------------------------------------------
# Every channel frozen: every path is the central line
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("over", [
    {**HOUSE_EVENT, **RESET, **RENT_LINES},
    {**CONDO, **RESET},
    {**TAXED, **HOUSE_EVENT},
], ids=["house, crash and reset", "condo, reserve and reset", "taxed, crash"])
def test_every_channel_frozen_prices_the_central_line_on_every_path(over):
    raw = _uncertain(**over, **{"rent.invested_down_payment": 60_000,
                                "wait.monthly_saving": 1_500})
    spec, plan = _load(raw)
    central = central_wait(spec, plan)
    mc = run_monte_carlo(_w(spec, plan), freeze=ALL_CHANNELS)
    assert (mc.wait_paths.purchase_year == central.record.purchase_year).all()
    assert mc.wait.pvs == pytest.approx(central.result.total_pv, rel=1e-9)


# ---------------------------------------------------------------------------
# One market, k per path
# ---------------------------------------------------------------------------

def test_a_drop_before_n_lowers_every_paths_price_by_the_drop():
    """A drop path takes no draw, so the run is paired path for path: with a
    pile that buys at N on every path, the price at N moves by m(N)."""
    raw = _uncertain(**{"rent.invested_down_payment": 900_000})
    spec, plan = _load(raw)
    plain = run_monte_carlo(_w(spec, plan))
    drop = [1.0, 0.8] + [0.8] * (H - 2)
    dropped = run_monte_carlo(_w(spec, plan), drop_path=drop)
    assert (plain.wait_paths.purchase_year == plan.years).all()
    assert dropped.wait_paths.price == pytest.approx(0.8 * plain.wait_paths.price, rel=1e-12)


def test_each_path_buys_at_its_own_k_and_some_never_buy():
    raw = _uncertain(**{"rent.invested_down_payment": 20_000, "wait.monthly_saving": 900,
                        "simulation": {"value_growth_vol": 0.2, "num_sims": 300}})
    spec, plan = _load(raw)
    mc = run_monte_carlo(_w(spec, plan))
    k = mc.wait_paths.purchase_year
    bought = k >= 0
    assert (k[bought] >= plan.years).all()
    assert (k[bought] > plan.years).any() and (k[bought] == plan.years).any()
    assert (~bought).any()
    assert mc.wait_paths.prob_late == pytest.approx(np.mean(k > plan.years))
    assert mc.wait_paths.prob_never == pytest.approx(np.mean(~bought))
    assert np.isnan(mc.wait_paths.price[~bought]).all()
    # the pile covered the target in the year each path bought
    assert (mc.wait_paths.pile[bought] >= mc.wait_paths.target[bought]).all()


def test_a_late_path_opens_its_loan_at_the_rate_for_its_own_k_plus_1():
    raw = _uncertain(**{"house.mortgage_rate": 0.04, "house.mortgage_renewal_years": 5,
                        "house.mortgage_renewal_rates": [0.05, 0.06],
                        "rent.invested_down_payment": 30_000, "wait.monthly_saving": 1_200,
                        "wait.years": 2, "simulation": {"value_growth_vol": 0.15,
                                                        "num_sims": 300}})
    spec, plan = _load(raw)
    mc = run_monte_carlo(_w(spec, plan))
    k = mc.wait_paths.purchase_year
    ladder = {k_: (0.04 if k_ + 1 <= 5 else 0.05 if k_ + 1 <= 10 else 0.06) for k_ in range(H)}
    for path in np.flatnonzero(k >= 0):
        assert mc.wait_paths.opening_rate[path] == pytest.approx(ladder[int(k[path])])
    assert len(set(mc.wait_paths.opening_rate[k >= 0].round(4))) >= 2


# ---------------------------------------------------------------------------
# Draws: none new, except the portfolio a wait with D0 = 0 still needs
# ---------------------------------------------------------------------------

BIT_CASES = {
    "year-0 capital, a reset": {**HOUSE_EVENT, **RENT_LINES, **RESET},
    # No year-0 capital: the plain run draws no portfolio, and the wait's own
    # portfolio draw must not take from the shared stream the others read.
    "no year-0 capital": {**HOUSE_EVENT, **RENT_LINES, "rent.invested_down_payment": 0,
                          "wait.monthly_saving": 2_000},
}


@pytest.mark.parametrize("label", list(BIT_CASES))
def test_the_other_options_are_bit_for_bit_with_and_without_the_wait(label):
    raw = _uncertain(**BIT_CASES[label])
    spec, plan = _load(raw)
    plain = run_monte_carlo(spec)
    with_wait = run_monte_carlo(_w(spec, plan))
    for name in ("house", "rent"):
        assert getattr(with_wait, name).pvs.tobytes() == getattr(plain, name).pvs.tobytes()
    assert plain.wait is None and plain.wait_paths is None and plain.prob_wait_cheapest is None


def test_with_no_year_0_capital_the_portfolio_is_still_drawn_for_the_savings():
    raw = _uncertain(**{"rent.invested_down_payment": 0, "wait.monthly_saving": 2_000,
                        "simulation": {"value_growth_vol": 0.0}})
    spec, plan = _load(raw)
    mc = run_monte_carlo(_w(spec, plan))
    bought = mc.wait_paths.purchase_year >= 0
    assert bought.any()
    assert np.ptp(mc.wait_paths.pile[bought]) > 1.0


def test_a_wait_that_never_buys_and_saves_nothing_ties_rent_and_wins_no_path():
    # Wait equals rent on every path up to float noise; the noise must not
    # hand the path to the wait.
    raw = _uncertain(**{"rent.invested_down_payment": 5_000, "wait.monthly_saving": 0})
    spec, plan = _load(raw)
    plain = run_monte_carlo(spec)
    mc = run_monte_carlo(_w(spec, plan))
    assert (mc.wait_paths.purchase_year == -1).all()
    assert mc.prob_wait_cheapest == 0.0
    assert mc.prob_rent_cheapest == plain.prob_rent_cheapest
    assert mc.prob_house_cheapest == plain.prob_house_cheapest


@pytest.mark.parametrize("inflation_vol", [0.0, 0.01])
def test_the_buffer_and_dollar_closing_costs_carry_each_paths_own_inflation(inflation_vol):
    # target − share × price − the closing at that price without the dollar
    # costs = (buffer + dollar costs) × the path's price level at k. With
    # inflation drawn, two paths buying in the same year carry different levels.
    from hde.closing import closing_at
    raw = _uncertain(**{"wait.buffer": 10_000, "wait.monthly_saving": 1_500,
                        "economic.inflation_vol": inflation_vol})
    spec, plan = _load(raw)
    mc = run_monte_carlo(_w(spec, plan))
    paths = mc.wait_paths
    share = spec.house.down_payment / spec.house.initial_value
    bare = dataclasses.replace(plan.terms, purchase_costs=0.0)
    k = paths.purchase_year
    year = int(np.bincount(k[k >= 0]).argmax())
    on = np.flatnonzero(k == year)
    assert len(on) >= 10
    levels = np.array([
        (paths.target[i] - share * paths.price[i]
         - closing_at(bare, paths.price[i], down=share * paths.price[i]).cash_costs)
        / (10_000 + plan.terms.purchase_costs) for i in on])
    if inflation_vol == 0.0:
        assert levels == pytest.approx(1.02 ** year, rel=1e-12)
    else:
        assert np.ptp(levels) > 1e-3
        assert np.mean(levels) == pytest.approx(1.02 ** year, rel=0.02)


def test_addressed_streams_give_the_savings_portfolio_its_own_channel():
    # Under addressed streams the portfolio channel is already the renter's
    # own: with no year-0 capital the wait reads it as it does with a dollar,
    # so each path's pile moves by about that dollar grown, not by a new draw.
    over = {"wait.monthly_saving": 2_000, "simulation": {"value_growth_vol": 0.0}}
    piles = []
    for capital in (0, 1):
        spec, plan = _load(_uncertain(**{"rent.invested_down_payment": capital, **over}))
        mc = run_monte_carlo(_w(spec, plan), addressed_streams(7))
        assert (mc.wait_paths.purchase_year >= 0).all()
        piles.append(mc.wait_paths.pile)
    assert piles[1] - piles[0] == pytest.approx(np.full(len(piles[0]), 1.0), abs=1.0)


def test_real_mode_carries_the_buffer_and_dollar_costs_at_todays_level_on_every_path():
    # In real mode the run's dollars are today's: the drawn inflation must not
    # lift the buffer or the dollar closing costs.
    from hde.closing import closing_at
    raw = _uncertain(**{"economic.mode": "real", "house.all_cash": True,
                        "house.down_payment": None, "house.mortgage_insurance": None,
                        "house.mortgage_rate": None, "house.mortgage_rate_compounding": None,
                        "house.mortgage_term_years": None,
                        "rent.invested_down_payment": 300_000,
                        "wait.buffer": 10_000, "wait.monthly_saving": 4_000})
    spec, plan = _load(raw)
    mc = run_monte_carlo(_w(spec, plan))
    paths = mc.wait_paths
    bought = np.flatnonzero(paths.purchase_year >= 0)
    assert len(bought) >= 10
    bare = dataclasses.replace(plan.terms, purchase_costs=0.0)
    rest = [paths.target[i] - paths.price[i] - closing_at(bare, paths.price[i]).cash_costs
            for i in bought]
    assert rest == pytest.approx([10_000 + plan.terms.purchase_costs] * len(bought), rel=1e-12)


def test_the_wait_joins_the_cheapest_option_count():
    spec, plan = _load(_uncertain(**{"rent.invested_down_payment": 60_000,
                                     "wait.monthly_saving": 1_500}))
    mc = run_monte_carlo(_w(spec, plan))
    stacked = np.stack([mc.house.pvs, mc.rent.pvs, mc.wait.pvs])
    assert mc.prob_wait_cheapest == pytest.approx(np.mean(np.argmin(stacked, axis=0) == 2))
    assert mc.prob_house_cheapest + mc.prob_rent_cheapest + mc.prob_wait_cheapest == pytest.approx(1)


# ---------------------------------------------------------------------------
# A.10 wait_at_purchase and A.4's never-reached paths
# ---------------------------------------------------------------------------

from hde.wait import never_reached_warning, wait_at_purchase  # noqa: E402


def _late_run():
    """About 7% of the paths never buy: more than the 5th percentile, so a
    percentile taken over every path would read a path that never bought."""
    raw = _uncertain(**{"rent.invested_down_payment": 20_000, "wait.monthly_saving": 600,
                        "simulation": {"value_growth_vol": 0.2, "num_sims": 300}})
    spec, plan = _load(raw)
    return spec, plan, run_monte_carlo(_w(spec, plan))


def test_wait_at_purchase_reads_the_paths_that_buy_in_todays_dollars():
    """Paths buy in different years, so each path's price and pile are
    brought to today's dollars by that path's own price level at its k before
    the percentiles are taken; the year and price percentiles are over the
    paths that buy."""
    spec, plan, mc = _late_run()
    block = wait_at_purchase(spec, mc.wait_paths)
    paths = mc.wait_paths
    bought = paths.purchase_year >= 0
    k = paths.purchase_year[bought]
    today = paths.level[bought]
    price, pile = paths.price[bought] / today, paths.pile[bought] / today
    assert block["price_p5"] == pytest.approx(np.percentile(price, 5), rel=1e-12)
    assert block["price_p50"] == pytest.approx(np.percentile(price, 50), rel=1e-12)
    assert block["price_p95"] == pytest.approx(np.percentile(price, 95), rel=1e-12)
    assert block["pile_p50"] == pytest.approx(np.percentile(pile, 50), rel=1e-12)
    assert (block["year_p5"], block["year_p50"], block["year_p95"]) == pytest.approx(
        tuple(np.percentile(k, q, method="inverted_cdf") for q in (5, 50, 95)))
    assert block["prob_late"] == pytest.approx(np.mean(paths.purchase_year > plan.years))
    assert block["prob_never"] == pytest.approx(np.mean(~bought))
    assert 0.05 < block["prob_never"] < 1
    assert block["year_p5"] >= plan.years


def test_wait_at_purchase_is_absent_on_a_single_path_run():
    raw = _base(**{"rent.invested_down_payment": 900_000, "simulation": {"num_sims": 20}})
    spec, plan = _load(raw)
    assert wait_at_purchase(spec, run_monte_carlo(_w(spec, plan)).wait_paths) is None


def test_when_no_path_buys_the_purchase_figures_are_null():
    raw = _uncertain(**{"rent.invested_down_payment": 0, "wait.monthly_saving": 0})
    spec, plan = _load(raw)
    block = wait_at_purchase(spec, run_monte_carlo(_w(spec, plan)).wait_paths)
    assert block["prob_never"] == 1.0 and block["prob_late"] == 0.0
    assert all(block[key] is None for key in ("price_p5", "price_p50", "price_p95",
                                              "pile_p50", "year_p5", "year_p50", "year_p95"))


def test_never_reached_paths_are_warned_with_their_share():
    spec, plan, mc = _late_run()
    share = mc.wait_paths.prob_never
    warning = never_reached_warning(spec, mc.wait_paths)
    assert f"{share:.1%}" in warning and f"year {H - 1}" in warning
    assert "rent" in warning and "to the horizon" in warning


def test_no_warning_when_every_path_buys():
    raw = _uncertain(**{"rent.invested_down_payment": 900_000})
    spec, plan = _load(raw)
    assert never_reached_warning(spec, run_monte_carlo(_w(spec, plan)).wait_paths) is None


# ---------------------------------------------------------------------------
# Each path's own price level (review of 82bed2b)
# ---------------------------------------------------------------------------

def _run_capturing_worlds(monkeypatch, spec, plan):
    """Run the Monte Carlo and keep each path's world, in path order."""
    import hde.monte_carlo as engine
    worlds = []
    draw = engine._draw_path_world

    def recording(*args, **kwargs):
        world = draw(*args, **kwargs)
        worlds.append(world)
        return world

    monkeypatch.setattr(engine, "_draw_path_world", recording)
    mc = run_monte_carlo(_w(spec, plan))
    assert len(worlds) == spec.simulation.num_sims
    return mc, worlds


def _level(world, k):
    """The path's price level at the end of year k, rebuilt from its world."""
    return float(np.prod(world.inflation_factors[:k]))


def test_wait_at_purchase_brings_each_path_back_by_its_own_price_level(monkeypatch):
    raw = _uncertain(**{"wait.buffer": 10_000, "wait.monthly_saving": 1_500,
                        "simulation": {"num_sims": 2_000}})
    spec, plan = _load(raw)
    mc, worlds = _run_capturing_worlds(monkeypatch, spec, plan)
    paths = mc.wait_paths
    bought = np.flatnonzero(paths.purchase_year >= 0)
    levels = np.array([_level(worlds[i], paths.purchase_year[i]) for i in bought])
    flat = 1.02 ** paths.purchase_year[bought]
    assert np.max(np.abs(levels / flat - 1)) > 1e-3      # the two deflators differ
    price, pile = paths.price[bought] / levels, paths.pile[bought] / levels
    block = wait_at_purchase(spec, paths)
    for q in (5, 50, 95):
        assert block[f"price_p{q}"] == pytest.approx(np.percentile(price, q), rel=1e-12)
    assert block["pile_p50"] == pytest.approx(np.percentile(pile, 50), rel=1e-12)


def test_the_buffer_carries_each_paths_own_level(monkeypatch):
    # No dollar closing costs: what the target holds above the down payment
    # and the closing is the buffer, at that path's level.
    from hde.closing import closing_at
    raw = _uncertain(**{"wait.buffer": 10_000, "wait.monthly_saving": 1_500,
                        "house.purchase_costs": 0})
    spec, plan = _load(raw)
    assert plan.terms.purchase_costs == 0
    mc, worlds = _run_capturing_worlds(monkeypatch, spec, plan)
    paths = mc.wait_paths
    share = spec.house.down_payment / spec.house.initial_value
    bought = np.flatnonzero(paths.purchase_year >= 0)
    assert len(bought) >= 10
    for i in bought:
        k, price = int(paths.purchase_year[i]), paths.price[i]
        cash = closing_at(plan.terms, price, down=share * price).cash_costs
        assert paths.target[i] - share * price - cash == pytest.approx(
            10_000 * _level(worlds[i], k), rel=1e-9)


def test_the_dollar_closing_costs_carry_each_paths_own_level(monkeypatch):
    # No buffer: what the target holds above the down payment is the closing,
    # its dollar costs at that path's level.
    from hde.closing import closing_at
    raw = _uncertain(**{"wait.monthly_saving": 1_500})
    spec, plan = _load(raw)
    assert plan.buffer == 0 and plan.terms.purchase_costs > 0
    mc, worlds = _run_capturing_worlds(monkeypatch, spec, plan)
    paths = mc.wait_paths
    share = spec.house.down_payment / spec.house.initial_value
    bought = np.flatnonzero(paths.purchase_year >= 0)
    assert len(bought) >= 10
    for i in bought:
        k, price = int(paths.purchase_year[i]), paths.price[i]
        terms = dataclasses.replace(plan.terms, purchase_costs=plan.terms.purchase_costs
                                    * _level(worlds[i], k))
        cash = closing_at(terms, price, down=share * price).cash_costs
        assert paths.target[i] - share * price == pytest.approx(cash, rel=1e-9)


def test_a_genuine_near_tie_with_the_renter_is_ranked_as_drawn(monkeypatch):
    # A wait that never buys is the renter to float noise, saving or not
    # (item 3, 2026-12-08: the saving counts the same for both), and that
    # noise ranks as rent. A gap of a few dollars is genuine: set each path's
    # wait $3 either side of what it priced, and argmin ranks them as they are.
    import hde.wait as wait_mod
    raw = _uncertain(**{"rent.invested_down_payment": 5_000, "wait.monthly_saving": 1})
    spec, plan = _load(raw)
    real, calls = wait_mod.price_wait, []

    def offset(*args):
        total, record = real(*args)
        calls.append(None)
        return total + (3.0 if len(calls) % 2 else -3.0), record

    monkeypatch.setattr(wait_mod, "price_wait", offset)
    mc = run_monte_carlo(_w(spec, plan))
    gap = mc.wait.pvs - mc.rent.pvs
    assert gap.min() < -1 and gap.max() > 1 and np.abs(gap).max() < 1_000
    raw_share = np.mean(np.argmin(np.stack([mc.house.pvs, mc.rent.pvs, mc.wait.pvs]),
                                  axis=0) == 2)
    assert mc.prob_wait_cheapest == raw_share > 0


def test_the_year_percentiles_are_whole_years():
    # Four paths buying in years 3, 4, 4 and 9: a linear percentile reads 3.15
    # at the 5th; the purchase year is a whole year, so the percentile is one.
    from hde.models import WaitPaths
    spec, _ = _load(_uncertain())
    k = np.array([3, 4, 4, 9])
    ones = np.ones(4)
    paths = WaitPaths(planned_year=3, purchase_year=k, price=ones * 500_000,
                      pile=ones * 60_000, target=ones * 60_000, opening_rate=ones * 0.05,
                      level=ones)
    block = wait_at_purchase(spec, paths)
    assert (block["year_p5"], block["year_p50"], block["year_p95"]) == (3.0, 4.0, 9.0)


def test_a_path_share_keeps_four_places_and_a_printed_share_one_tenth():
    """Judge round 4 (J5) rounded the shares a warning prints to its tenth of
    a percent; a path share is a count over the paths, and one never-buying
    path in 10,000 rounded that way read as none while its warning fired."""
    from hde.series import _rounded
    assert _rounded({"prob_never": 0.0001, "prob_late": 0.12345}) == {
        "prob_never": 0.0001, "prob_late": 0.1235}
    assert _rounded({"housing_share": 0.41848, "stress_share": 0.54848, "threshold": 0.39}) == {
        "housing_share": 0.418, "stress_share": 0.548, "threshold": 0.39}
    # a down share is printed to two decimals, as the financing warnings print it
    assert _rounded({"down_share": 0.088449}) == {"down_share": 0.0884}
    assert _rounded({"down_share": 0.08847}) == {"down_share": 0.0885}
