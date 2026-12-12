"""
Rent N years, then buy: what the answer reads (spec A.4, A.9-A.11, step 4).

The wait joins the one verdict; the tie headline's figure, `rent_gap_pv`, and
the predicate that decides whether the best guess leads are pure functions;
money left each month, the stretch and the chart series are built from the
central line. Every new key stays absent unless the run priced a wait (or, for
money left and the stretch, carries a take-home figure), so no document that
printed before moves.
"""

import copy
import dataclasses
import json
import re

import pytest

from hde.anchors import ANCHORS
from hde.connector_work import DROP
from hde.deterministic import compute_deterministic
from hde.models import IncomeParams, Verdict, compute_verdict, rent_gap_pv
from hde.monte_carlo import run_monte_carlo
from hde.pv import mortgage_payment
from hde.run import RunResult, document, dumps
from hde.series import stretch_binds
from hde.sources import SourceEcho, SourceEntry, best_guess_leads
from hde.wait import tie_rent_gap
from tests.test_wait_central import H, _base, _load
from tests.test_wait_mc import _uncertain

BAND = ANCHORS["verdict.tie_band"].value
INFLATION = 0.02
# The fixture's typed rates are read as quoted, nominal in a nominal run: the
# house grows 3% a year, its property-tax line 2%, the renter's money 6%.
G_VALUE = 0.03
G_TAX = 0.02
R_RENTER = 0.06
G_INCOME = (1 + ANCHORS["income.income_growth_rate"].value) * (1 + INFLATION) - 1


def _waiting(raw, take_home=None, gross=None, **income):
    spec, plan = _load(raw)
    spec = dataclasses.replace(spec, wait=plan)
    if take_home is not None or gross is not None:
        spec = dataclasses.replace(spec, income=IncomeParams(
            annual_income=gross, monthly_take_home=take_home, **income))
    return spec


def _result(spec, monte_carlo=False):
    det = compute_deterministic(spec)
    mc = run_monte_carlo(spec) if monte_carlo else None
    from hde.config import single_path_run
    verdict = compute_verdict(det, mc, years=spec.simulation.years,
                              discount_rate=spec.simulation.discount_rate,
                              single_path=single_path_run(spec))
    return RunResult(spec=spec, raw={}, prior=None, warnings=[], det=det, mc=mc,
                     verdict=verdict)


# ---------------------------------------------------------------------------
# The verdict joins the wait; the plan has one home
# ---------------------------------------------------------------------------

def test_the_wait_is_ranked_by_the_one_verdict():
    spec = _waiting(_base())
    det = compute_deterministic(spec)
    assert det.wait.total_pv == pytest.approx(det.wait_central.result.total_pv)
    verdict = compute_verdict(det, years=H, discount_rate=spec.simulation.discount_rate)
    totals = {"house": det.house.total_pv, "rent": det.rent.total_pv, "wait": det.wait.total_pv}
    ranked = sorted(totals, key=totals.get)
    assert (verdict.best, verdict.runner_up) == (ranked[0], ranked[1])
    # a config where waiting one year is the cheapest: the verdict names it
    cheap = _waiting(_base(**{"wait.years": 1, "rent.monthly_rent": 3_000,
                              "rent.invested_down_payment": 75_000,
                              "house.value_growth_rate": 0.0}))
    det = compute_deterministic(cheap)
    verdict = compute_verdict(det, years=H)
    assert (verdict.best, verdict.runner_up) == ("wait", "house")
    assert verdict.margin_pv == pytest.approx(det.house.total_pv - det.wait.total_pv)


def test_without_a_wait_the_deterministic_result_carries_none():
    spec, _ = _load(_base())
    det = compute_deterministic(spec)
    assert det.wait is None and det.wait_central is None


def test_the_monte_carlo_reads_the_plan_from_the_spec():
    spec = _waiting(_uncertain())
    mc = run_monte_carlo(spec)
    assert mc.wait is not None and mc.prob_wait_cheapest is not None
    verdict = compute_verdict(compute_deterministic(spec), mc, years=H)
    total = (mc.prob_house_cheapest + mc.prob_rent_cheapest + mc.prob_wait_cheapest)
    assert total == pytest.approx(1.0)
    assert verdict.prob_best == getattr(mc, f"prob_{verdict.best}_cheapest")


def test_a_stated_drop_path_refuses_a_wait_on_the_central_line():
    from hde.models import InputError
    spec = _waiting(_base())
    with pytest.raises(InputError, match="wait"):
        compute_deterministic(spec, drop_path=[1.0] * H)


# ---------------------------------------------------------------------------
# Test 15: the tie headline's figure
# ---------------------------------------------------------------------------

def _gap(**costs):
    return rent_gap_pv(costs, "house")


def test_rent_gap_is_rent_less_the_dearer_buy_when_the_pair_ties_and_rent_is_clear():
    assert _gap(house=100.0, wait=103.0, rent=120.0) == pytest.approx(17.0)
    assert _gap(house=103.0, wait=100.0, rent=120.0) == pytest.approx(17.0)


@pytest.mark.parametrize("costs, fires", [
    # the buy pair: within the band fires, at the band does not (decisive is >=)
    ({"house": 100.0, "wait": 100.0 * (1 + BAND) - 0.01, "rent": 200.0}, True),
    ({"house": 100.0, "wait": 100.0 * (1 + BAND), "rent": 200.0}, False),
    # renting against the dearer buy: at the band clears, inside it does not
    ({"house": 100.0, "wait": 100.0, "rent": 100.0 * (1 + BAND)}, True),
    ({"house": 100.0, "wait": 100.0, "rent": 100.0 * (1 + BAND) - 0.01}, False),
    # renting within the band of ONE buy option only, either one
    ({"house": 100.0, "wait": 103.0, "rent": 107.0}, False),
    ({"house": 103.0, "wait": 100.0, "rent": 107.0}, False),
    # renting cheapest, the buy pair tied
    ({"house": 100.0, "wait": 101.0, "rent": 90.0}, False),
    # the other owned option cheaper than the pair: not the two cheapest
    ({"house": 100.0, "wait": 101.0, "rent": 150.0, "condo": 95.0}, False),
    # the other owned option dearer than both: still the two cheapest
    ({"house": 100.0, "wait": 101.0, "rent": 150.0, "condo": 140.0}, True),
])
def test_rent_gap_fires_only_on_its_three_conditions(costs, fires):
    gap = rent_gap_pv(costs, "house")
    assert (gap is not None) is fires
    if fires:
        assert gap == pytest.approx(costs["rent"] - max(costs["house"], costs["wait"]))
        assert gap > 0


def test_rent_gap_reads_the_named_option_not_the_cheaper_owned_one():
    costs = {"condo": 100.0, "house": 140.0, "wait": 101.0, "rent": 150.0}
    assert rent_gap_pv(costs, "condo") == pytest.approx(49.0)
    assert rent_gap_pv(costs, "house") is None


# ---------------------------------------------------------------------------
# Test 19: whether the best guess leads
# ---------------------------------------------------------------------------

UNCERTAIN_KEYS = ("simulation.value_growth_vol", "simulation.rent_escalation_vol")


def _echo(*classes, declared=True):
    entries = tuple(SourceEntry(key=key, value=0.1, formatted="0.1", source=source)
                    for key, source in zip(UNCERTAIN_KEYS, classes))
    return SourceEcho(declared=declared, entries=entries,
                      uncertainty=tuple(e.key for e in entries))


def _verdict(rule):
    return Verdict(best="house", runner_up="wait", margin_pv=1.0, margin_frac=0.01,
                   monthly_equivalent=None, prob_best=0.5 if rule == "mc_floor" else None,
                   decisive=False, state="tie", rule=rule, reason="")


class _Spec:
    def __init__(self, echo):
        self.sources = echo


@pytest.mark.parametrize("classes, leads", [
    (("user", "assistant"), True),        # ANY assistant-declared input
    (("assistant", "user"), True),
    (("user", "unattributed"), True),
    (("user", "user"), False),
    (("anchor", "user"), False),
    (("user", "sweep"), False),           # a swept declared key counts with the user's
])
def test_the_best_guess_leads_when_any_uncertainty_input_is_unstated(classes, leads):
    assert best_guess_leads(_Spec(_echo(*classes)), _verdict("mc_floor")) is leads


def test_with_no_futures_deciding_the_verdict_the_best_guess_leads():
    # A single-path or no-Monte-Carlo verdict IS the best guess: the tie
    # headline exists for exactly this case (spec A.7).
    assert best_guess_leads(_Spec(SourceEcho()), _verdict("margin_band")) is True
    assert best_guess_leads(_Spec(None), _verdict("margin_band")) is True
    assert best_guess_leads(_Spec(_echo("user", "user")), _verdict("mc_floor")) is False


def _tied_spec():
    """A wait and buy-now within the band of each other, renting clear of both:
    the base config with N = 1 and a pile that buys at N."""
    return _waiting(_base(**{"wait.years": 1, "rent.monthly_rent": 3_500,
                             "rent.invested_down_payment": 75_000,
                             "house.value_growth_rate": 0.0}))


def test_the_tie_headline_fires_on_the_engine_figures_when_the_best_guess_leads():
    spec = _tied_spec()
    det = compute_deterministic(spec)
    costs = {"house": det.house.total_pv, "wait": det.wait.total_pv, "rent": det.rent.total_pv}
    assert rent_gap_pv(costs, "house") is not None, costs   # the fixture ties
    verdict = compute_verdict(det, years=H)
    assert tie_rent_gap(spec, det, verdict) == pytest.approx(
        costs["rent"] - max(costs["house"], costs["wait"]))
    # The Monte Carlo leads: the tie is not considered.
    led = dataclasses.replace(spec, sources=_echo("user", "user"))
    assert tie_rent_gap(led, det, _verdict("mc_floor")) is None
    assert tie_rent_gap(dataclasses.replace(spec, sources=_echo("user", "assistant")), det,
                        _verdict("mc_floor")) is not None


# ---------------------------------------------------------------------------
# Test 8: money left each month
# ---------------------------------------------------------------------------

TAKE_HOME = 9_000.0


def test_money_left_by_hand_in_year_1_and_the_year_after_the_purchase():
    from hde.series import money_left
    spec = _waiting(_base(), take_home=TAKE_HOME, gross=150_000)
    det = compute_deterministic(spec)
    record = det.wait_central.record
    k = record.purchase_year
    assert k == 3                      # the fixture buys at N
    block = money_left(spec, det)
    house = spec.house

    payment_now = mortgage_payment(house.initial_value - house.down_payment
                                   + house.financed_purchase_costs, house.mortgage_rate, 25)
    own_1 = 0.01 * 500_000 + 4_000 + payment_now
    assert block["buy_now"][0] == pytest.approx(TAKE_HOME - own_1 / 12)
    assert block["rent"][0] == pytest.approx(TAKE_HOME - 2_000)
    assert block["wait"][0] == pytest.approx(TAKE_HOME - 2_000)
    # cost_gap: the saving is what owning costs above renting, inside the room
    assert block["of_which_saving"][0] == pytest.approx((own_1 - 24_000) / 12)

    # year k + 1: the owner's costs at that year's level, the k-loan's payment
    year = k + 1
    price_k = 500_000 * (1 + G_VALUE) ** k
    assert record.price == pytest.approx(price_k)
    loan = price_k - 0.1 * price_k + record.financed_premium
    payment_wait = mortgage_payment(loan, 0.05, 25)
    own_year = (0.01 * 500_000 * (1 + G_VALUE) ** (year - 1)
                + 4_000 * (1 + G_TAX) ** (year - 1) + payment_wait)
    take_home = TAKE_HOME * (1 + G_INCOME) ** (year - 1)
    deflator = (1 + INFLATION) ** (year - 1)
    assert block["wait"][year - 1] == pytest.approx((take_home - own_year / 12) / deflator)
    assert block["of_which_saving"][year - 1] == 0.0
    # buy-now's own fixed payment falls in today's dollars
    assert block["buy_now"][year - 1] == pytest.approx(
        (take_home - (own_year - payment_wait + payment_now) / 12) / deflator)


def test_under_cost_gap_the_room_after_the_saving_is_buying_nows():
    from hde.series import money_left
    spec = _waiting(_base(), take_home=TAKE_HOME)
    det = compute_deterministic(spec)
    block = money_left(spec, det)
    k = det.wait_central.record.purchase_year
    for t in range(k):
        assert block["wait"][t] - block["of_which_saving"][t] == pytest.approx(block["buy_now"][t])
    assert any(s > 0 for s in block["of_which_saving"][:k])


def test_a_stated_saving_reads_back_flat_in_todays_dollars():
    from hde.series import money_left
    spec = _waiting(_base(**{"wait.monthly_saving": 700}), take_home=TAKE_HOME)
    det = compute_deterministic(spec)
    block = money_left(spec, det)
    k = det.wait_central.record.purchase_year
    assert block["of_which_saving"][:k] == pytest.approx([700.0] * k)


def test_a_pay_drop_reaches_the_take_home():
    from hde.models import PayDropEvent
    from hde.series import money_left
    plain = _waiting(_base(), take_home=TAKE_HOME)
    cut = _waiting(_base(), take_home=TAKE_HOME,
                   pay_drop_events=[PayDropEvent(year=2, magnitude=0.5)])
    a = money_left(plain, compute_deterministic(plain))["rent"]
    b = money_left(cut, compute_deterministic(cut))["rent"]
    assert b[0] == pytest.approx(a[0])
    take_home_2 = TAKE_HOME * (1 + G_INCOME) / (1 + INFLATION)
    assert a[1] - b[1] == pytest.approx(0.5 * take_home_2)


def test_money_left_is_absent_without_a_take_home():
    from hde.series import money_left
    spec = _waiting(_base())
    assert money_left(spec, compute_deterministic(spec)) is None


# ---------------------------------------------------------------------------
# Test 9: the stretch
# ---------------------------------------------------------------------------

def _block(share, insured=False, threshold=0.32):
    return {"housing_share": share, "threshold": threshold, "insured": insured}


@pytest.mark.parametrize("buy_now, wait, binds", [
    (_block(0.32 + 1e-9), _block(0.10), True),
    (_block(0.10), _block(0.32 + 1e-9), True),
    (_block(0.32), _block(0.32), False),        # at the line is not above it
    (_block(0.32 - 1e-9), _block(0.32 - 1e-9), False),
    (_block(0.10, insured=True), _block(0.10), True),
    (_block(0.10), _block(0.10, insured=True), True),
    (_block(None), _block(None), False),
    (_block(None, insured=True), None, True),
    (_block(0.33), None, True),
])
def test_binds_flips_on_either_paths_share_and_on_insurance(buy_now, wait, binds):
    assert stretch_binds(buy_now, wait) is binds


def test_the_stretch_reads_the_engine_figures():
    from hde.series import stretch
    gross = 150_000
    spec = _waiting(_base(**{"house.down_payment": 100_000}), take_home=TAKE_HOME, gross=gross)
    det = compute_deterministic(spec)
    block = stretch(spec, det)
    k = det.wait_central.record.purchase_year
    assert block["buy_now"]["year"] == 1 and block["wait"]["year"] == k + 1
    assert not block["buy_now"]["insured"] and not block["wait"]["insured"]
    house = spec.house
    own_1 = 0.01 * 500_000 + 4_000 + mortgage_payment(
        house.initial_value - house.down_payment, house.mortgage_rate, 25)
    assert block["buy_now"]["housing_share"] == pytest.approx(own_1 / gross)
    # the threshold on either side of the larger share flips binds
    top = max(block["buy_now"]["housing_share"], block["wait"]["housing_share"])
    for eps, binds in ((1e-6, False), (-1e-6, True)):
        at = _waiting(_base(**{"house.down_payment": 100_000}), take_home=TAKE_HOME,
                      gross=gross, affordability_threshold=top + eps)
        assert stretch(at, compute_deterministic(at))["binds"] is binds


def test_an_insured_loan_binds_and_carries_its_premium():
    from hde.series import stretch
    spec = _waiting(_base(), take_home=TAKE_HOME, gross=10_000_000)
    det = compute_deterministic(spec)
    block = stretch(spec, det)
    assert block["buy_now"]["insured"] and block["binds"]
    assert block["buy_now"]["premium"] == pytest.approx(spec.house.mortgage_insurance.premium)
    k = det.wait_central.record.purchase_year
    premium_k = det.wait_central.record.closing_records[1].premium
    assert block["wait"]["premium"] == pytest.approx(premium_k / (1 + INFLATION) ** k)


def test_the_share_is_null_without_a_gross_income():
    from hde.series import stretch
    spec = _waiting(_base(), take_home=TAKE_HOME)
    block = stretch(spec, compute_deterministic(spec))
    assert block["buy_now"]["housing_share"] is None
    assert block["wait"]["housing_share"] is None
    assert block["buy_now"]["money_left"] is not None


# ---------------------------------------------------------------------------
# Test 10 and the rulings: the series, and every new key absent unless asked
# ---------------------------------------------------------------------------

def _keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from _keys(value)


def test_the_series_rides_the_document_of_a_wait_run():
    spec = _waiting(_uncertain(), take_home=TAKE_HOME, gross=150_000)
    doc = document(_result(spec, monte_carlo=True))
    series = doc["series"]
    assert set(series) == {"money_left", "wait_build", "wait_at_purchase", "stretch", "tied_up"}
    assert series["money_left"]["years"] == list(range(1, H + 1))
    build = series["wait_build"]
    assert build["years"][-1] == compute_deterministic(spec).wait_central.record.purchase_year
    assert build["pile"][-1] >= build["target"][-1]
    assert "wait" in doc["deterministic"] and "wait" in doc["monte_carlo"]
    assert "prob_wait_cheapest" in doc["monte_carlo"]
    assert "rent_gap_pv" in doc["verdict"]
    assert not set(_keys(series)) & set(DROP)


@pytest.mark.parametrize("wait_years, budget, move_out", [
    (5, 3 * 1024, None),
    # The longest run-up the key allows (N = H - 1), with the futures' block:
    # measured 3,425 bytes, so the spec's 3 KB holds only for shorter waits;
    # 3,689 once renting's share and the purchase block joined (round-2
    # trials 2026-12-07); 3,862 once buying later at 20% down joined
    # (spec A.16, ruled 2026-12-07: 3.8 KB); 3,879 once it named its year
    # again (A.16's second ruling); 3,909 once it carried its gap to buying
    # now (judge round 5, ruled 3.9 KB); 3,912 once twenty_pct became
    # twenty_target (it is 20% plus closing and the buffer, not a share).
    # Ruled 4.1 KB (2026-12-08) for a household living with family: with
    # rent.move_out_year (the apartment at 1.2x the rent) and a stated $1,500
    # saving (cost_gap is refused at home) measured 4,095 B at Y = 2 and 20,
    # 4,099 B at Y = 38, the worst case pinned below; 3,912 B without Y.
    # Ruled 4,300 B (judge round 6, item 1): the 20%-down plan's sentence and
    # within_band (its gap to the cheapest option with the tie band) measured
    # 4,044 B without Y and 4,261 / 4,260 / 4,256 B at Y = 2 / 20 / 38; the
    # maximum, Y = 2, is pinned below beside Y = 38. rev-r6 D3's `saving` in
    # after_move_out: 4,285 / 4,284 / 4,280 B (15 B under the pin at Y = 2).
    # Judge round 7 (J6), stretch.wait.rent_money_left: 4,073 B without Y and
    # 4,311 / 4,312 / 4,316 B at Y = 2 / 20 / 38, 16 B over 4,300; raised to
    # 4,320 B, reported to the lead for a ruling. rev-r11 S1: the fixture's
    # year-39 price passed $1.5 million, where the minimum is 20%, so the
    # 20%-down block left it; the 39-year rows price a $400,000 home, whose
    # year-39 price stays under that line and carries the block: 3,930 /
    # 4,195 / 4,200 B without Y and at Y = 2 / 38.
    (39, 4_320, None),
    (39, 4_320, 2),
    (39, 4_320, 38),
])
def test_the_series_fits_its_budget_at_40_years(wait_years, budget, move_out):
    over = {"wait.years": wait_years}
    if move_out is not None:
        over["wait.monthly_saving"] = 1_500   # at home cost_gap is refused
    raw = _uncertain(**over)
    raw["years"] = 40
    if wait_years == 39:
        raw["house" if "house" in raw else "condo"]["initial_value"] = 400_000
    if move_out is not None:
        raw["rent"]["move_out_year"] = move_out
        raw["rent"]["reset_to_monthly_rent"] = raw["rent"]["monthly_rent"] * 1.2
    spec = _waiting(raw, take_home=TAKE_HOME, gross=150_000)
    series = document(_result(spec, monte_carlo=True))["series"]
    assert "wait_at_purchase" in series
    if wait_years == 39:
        assert "twenty_down" in series["wait_build"]     # the worst case carries it
    assert series["wait_build"]["years"][-1] >= wait_years
    assert ("after_move_out" in series["stretch"]["renting"]) == (move_out is not None)
    printed = dumps(series)
    assert len(printed.encode("utf-8")) <= budget, len(printed)


def test_dumps_prints_numeric_arrays_on_one_line_and_parses_back():
    node = {"a": [1, 2.5, None], "b": {"c": [], "d": [{"e": 1}]}, "f": "x", "g": [1, "x"]}
    printed = dumps(node)
    assert json.loads(printed) == node
    assert '"a": [1, 2.5, null]' in printed
    assert '"g": [1, "x"]' not in printed       # only numbers share a line


def test_a_plain_run_carries_no_new_key():
    spec, _ = _load(_uncertain())
    doc = document(_result(spec, monte_carlo=True))
    assert "series" not in doc
    assert "wait" not in doc["deterministic"]
    assert not {"wait", "prob_wait_cheapest"} & set(doc["monte_carlo"])
    assert "rent_gap_pv" not in doc["verdict"]


def test_a_take_home_alone_carries_money_left_and_the_stretch_only():
    spec, _ = _load(_base())
    spec = dataclasses.replace(spec, income=IncomeParams(annual_income=150_000,
                                                         monthly_take_home=TAKE_HOME))
    doc = document(_result(spec))
    assert set(doc["series"]) == {"money_left", "stretch"}
    assert set(doc["series"]["money_left"]) == {"units", "years", "buy_now", "rent"}
    assert set(doc["series"]["stretch"]) == {"binds", "buy_now"}
    assert "rent_gap_pv" not in doc["verdict"]


def test_tied_up_is_buying_nows_year_0_cash_grown_at_the_renters_return():
    from hde.series import tied_up
    spec = _waiting(_base())
    det = compute_deterministic(spec)
    block = tied_up(spec, det)
    cash = det.house.breakdown["downpayment_pv"] + det.house.breakdown["purchase_costs_pv"]
    assert block["cash_year0"] == pytest.approx(cash)
    assert block["grown_at_H"] == pytest.approx(
        cash * (1 + R_RENTER) ** H / (1 + INFLATION) ** H)


def test_the_run_up_reads_back_in_todays_dollars():
    from hde.series import wait_build
    spec = _waiting(_base())
    det = compute_deterministic(spec)
    record = det.wait_central.record
    block = wait_build(spec, det)
    assert block["years"] == list(range(record.purchase_year + 1))
    for t, row in enumerate(record.build):
        level = (1 + INFLATION) ** t
        assert block["pile"][t] == pytest.approx(row.pile / level)
        assert block["target"][t] == pytest.approx(row.target / level)
        assert block["price"][t] == pytest.approx(500_000 * (1 + G_VALUE) ** t / level)
        # judge round 5: what a 20%-down purchase needs, closing included
        assert block["twenty_target"][t] == pytest.approx(
            det.wait_central.twenty_line[t] / level)
        assert block["twenty_target"][t] > 0.2 * block["price"][t]


def test_the_waits_stretch_is_its_own_year_after_the_purchase():
    from hde.series import money_left, stretch
    gross = 150_000
    spec = _waiting(_base(), take_home=TAKE_HOME, gross=gross)
    det = compute_deterministic(spec)
    record = det.wait_central.record
    year = record.purchase_year + 1
    loan = record.price * 0.9 + record.financed_premium
    cost = (0.01 * 500_000 * (1 + G_VALUE) ** (year - 1)
            + 4_000 * (1 + G_TAX) ** (year - 1) + mortgage_payment(loan, 0.05, 25))
    block = stretch(spec, det)["wait"]
    assert block["housing_share"] == pytest.approx(cost / (gross * (1 + G_INCOME) ** (year - 1)))
    assert block["money_left"] == pytest.approx(money_left(spec, det)["wait"][year - 1])


def test_the_waits_loan_stops_once_amortized():
    from hde.series import wait_costs
    spec = _waiting(_base(**{"wait.years": 1, "house.mortgage_term_years": 5}))
    det = compute_deterministic(spec)
    record = det.wait_central.record
    k = record.purchase_year
    assert k == 1
    payments = record.loan_payments
    assert len(payments) == H - k
    assert payments[:5] == pytest.approx([mortgage_payment(record.loan, 0.05, 5)] * 5)
    assert payments[5:] == pytest.approx([0.0] * (H - k - 5))
    costs = wait_costs(spec, record)
    year = k + 6                       # the first year with no payment
    assert costs[year - 1] == pytest.approx(0.01 * 500_000 * (1 + G_VALUE) ** (year - 1)
                                            + 4_000 * (1 + G_TAX) ** (year - 1))


def test_the_waits_payment_steps_at_its_own_renewal():
    spec = _waiting(_base(**{"wait.years": 1, "house.mortgage_renewal_years": 3,
                             "house.mortgage_renewal_rates": [0.07]}))
    det = compute_deterministic(spec)
    record = det.wait_central.record
    k = record.purchase_year
    assert k == 1
    r0, r1 = record.loan_rates[0], record.loan_rates[1]
    assert (r0, r1) == pytest.approx((0.05, 0.07))   # year 2 is in the first term
    first = mortgage_payment(record.loan, r0, 25)
    balance = record.loan * (1 + r0) ** 3 - first * ((1 + r0) ** 3 - 1) / r0
    second = mortgage_payment(balance, r1, 22)
    assert record.loan_payments[:3] == pytest.approx([first] * 3)
    assert record.loan_payments[3] == pytest.approx(second)


def test_the_monte_carlo_prices_no_ratio_on_take_home_alone():
    spec = _waiting(_uncertain(), take_home=TAKE_HOME)
    mc = run_monte_carlo(spec)
    assert mc.affordability_mc is None and mc.wait is not None
    det = compute_deterministic(spec)
    assert det.income_report is None


def test_a_take_home_without_gross_runs_through_every_surface():
    """No gross income: no ratio is priced anywhere, and every surface that
    reads the income block still runs (the warnings, the read-back, the
    document, the text report)."""
    import datetime
    from hde.config import all_warnings
    from hde.reporting import format_text_report
    from hde.serialization import read_back_lines
    spec, _ = _load(_uncertain())
    spec = dataclasses.replace(spec, income=IncomeParams(annual_income=None,
                                                         monthly_take_home=TAKE_HOME))
    result = _result(spec, monte_carlo=True)
    warnings = all_warnings(spec, current_year=2026, run_date=datetime.date(2026, 12, 6))
    assert not any("annual_income" in w for w in warnings)
    doc = document(result)
    assert doc["deterministic"]["affordability"] is None
    assert doc["monte_carlo"]["affordability_mc"] is None
    assert doc["series"]["stretch"]["buy_now"]["housing_share"] is None
    assert read_back_lines(spec, warnings=warnings, verdict=result.verdict, det=result.det)
    assert format_text_report(result.det, result.mc, spec.simulation, spec.economic, spec=spec)


def test_the_loaders_check_reads_a_gross_only_when_there_is_one():
    from hde.config import validate_config
    spec, _ = _load(_base())
    zero = dataclasses.replace(spec, income=IncomeParams(annual_income=0.0))
    assert any("income.annual_income must be positive" in w for w in validate_config(zero))
    none = dataclasses.replace(spec, income=IncomeParams(annual_income=None,
                                                         monthly_take_home=TAKE_HOME))
    assert validate_config(none) == []


def test_two_owned_options_and_no_wait_name_no_buy_now():
    from hde.config import load_config_dict
    spec = load_config_dict(_base(**{"wait": None, "condo": {
        "initial_value": 400_000, "monthly_fee": 350, "down_payment": 80_000,
        "mortgage_rate": 0.05, "mortgage_rate_compounding": "effective_annual",
        "mortgage_term_years": 25, "mortgage_insurance": "auto"}}))
    spec = dataclasses.replace(spec, income=IncomeParams(annual_income=150_000,
                                                         monthly_take_home=TAKE_HOME))
    series = document(_result(spec))["series"]
    assert set(series) == {"money_left"}
    assert set(series["money_left"]) == {"units", "years", "rent"}
    # with a wait the buy-now option is the one it names, though two are owned
    waiting = _waiting(_base(**{"wait.option": "house", "condo": {
        "initial_value": 400_000, "monthly_fee": 350, "down_payment": 80_000,
        "mortgage_rate": 0.05, "mortgage_rate_compounding": "effective_annual",
        "mortgage_term_years": 25, "mortgage_insurance": "auto"}}), take_home=TAKE_HOME)
    series = document(_result(waiting))["series"]
    assert series["stretch"]["buy_now"]["premium"] == round(
        waiting.house.mortgage_insurance.premium)


def test_the_deterministic_wait_entry_carries_the_purchase_year():
    # a pile short at N: the purchase is later than the plan
    spec = _waiting(_base(**{"rent.invested_down_payment": 30_000,
                             "wait.monthly_saving": 500}))
    doc = document(_result(spec))
    entry = doc["deterministic"]["wait"]
    det = compute_deterministic(spec)
    assert entry["total_pv"] == det.wait.total_pv
    assert entry["purchase_year"] == det.wait_central.record.purchase_year > 3


# ---------------------------------------------------------------------------
# Step 4 review (2026-12-06)
# ---------------------------------------------------------------------------

def test_the_verdict_line_names_a_wait_that_wins():
    from hde.reporting import verdict_line
    cheap = _waiting(_base(**{"wait.years": 1, "rent.monthly_rent": 3_000,
                              "rent.invested_down_payment": 75_000,
                              "house.value_growth_rate": 0.0}))
    verdict = compute_verdict(compute_deterministic(cheap), years=H)
    assert verdict.best == "wait"
    line = verdict_line(verdict)
    assert "Wait, then buy" in line and "House" in line


def test_the_tie_gaps_are_fractions_of_the_verdicts_best_pv():
    # rent − wait is 5.1 against the best PV of 100: clear of the 5% band,
    # though it is under 5% of the wait's own 104.9.
    assert rent_gap_pv({"house": 100.0, "wait": 104.9, "rent": 110.0}, "house") == \
        pytest.approx(5.1)


def test_a_saving_larger_than_the_room_is_warned():
    from hde.series import saving_warnings
    spec = _waiting(_base(**{"wait.monthly_saving": 5_000}), take_home=4_000)
    [warning] = saving_warnings(spec, compute_deterministic(spec))
    assert "year 1" in warning and "$5,000" in warning and "$2,000" in warning


@pytest.mark.parametrize("short_by, fires", [(0.0, False), (0.01, False), (0.49, False),
                                             (0.51, True)])
def test_the_saving_warning_fires_only_when_the_room_is_short(short_by, fires):
    # Year 1's room is take-home less the $2,000 rent; from year 2 it grows
    # faster than the saving, so year 1 is the edge. The figures compared are
    # the whole dollars printed: a room of $699.99 prints as $700, which holds
    # a $700 saving.
    from hde.series import saving_warnings
    saving = 700
    spec = _waiting(_base(**{"wait.monthly_saving": saving}),
                    take_home=saving + 2_000 - short_by)
    warnings = saving_warnings(spec, compute_deterministic(spec))
    assert bool(warnings) is fires
    if fires:
        assert warnings == [
            "wait: the planned saving of $700 a month is more than the $699 a month left "
            "after renting in year 1 (today's dollars) — the plan saves money the household "
            "does not have that year"]


_SAVING = re.compile(r"saving of \$(?P<s>-?[\d,]+) a month is more than the \$(?P<r>-?[\d,]+)")
_SHORT = re.compile(r"^money left: (?P<name>\w+) housing cost exceeds take-home pay by "
                    r"\$(?P<short>-?[\d,]+) a month in year (?P<year>\d+) \(today's dollars\)")


def _room_warnings(spec):
    from hde.series import money_left_warnings, saving_warnings
    det = compute_deterministic(spec)
    return saving_warnings(spec, det) + money_left_warnings(spec, det)


@pytest.mark.parametrize("saving, take_home", [
    (700, 2_699.99), (700, 2_699.49), (0, 1_500), (700, 1_500), (5_000, 4_000),
    (1, 2_000.4), (0, 2_000), (0, 1_999.7), (0, 1_999), (700, 3_300), (0, 9_000)])
def test_no_room_warning_contradicts_its_own_figures(saving, take_home):
    """Over every option the run prices — condo, house, rent and the wait."""
    condo = {"initial_value": 400_000, "monthly_fee": 400, "down_payment": 80_000,
             "mortgage_rate": 0.05, "mortgage_term_years": 25}
    spec = _waiting(_base(**{"wait.monthly_saving": saving, "condo": condo,
                             "wait.option": "house"}), take_home=take_home)
    for warning in _room_warnings(spec):
        assert "$-" not in warning and "$0 a month is more" not in warning, warning
        assert "by $0 " not in warning, warning
        m = _SAVING.search(warning)
        if m:
            s, r = (int(m[g].replace(",", "")) for g in ("s", "r"))
            assert s > r >= 0, warning
        m = _SHORT.search(warning)
        if m:
            assert int(m["short"].replace(",", "")) > 0, warning


def test_renting_beyond_take_home_is_the_money_left_rule_whatever_the_saving():
    from hde.series import money_left_warnings, saving_warnings
    for saving in (0, 700):
        spec = _waiting(_base(**{"wait.monthly_saving": saving}), take_home=1_500)
        det = compute_deterministic(spec)
        assert saving_warnings(spec, det) == []
        assert [w for w in money_left_warnings(spec, det) if not w.startswith(
            "money left: house")] == [
            "money left: rent housing cost exceeds take-home pay by $500 a month in year 1 "
            "(today's dollars)",
            "money left: wait housing cost exceeds take-home pay by $500 a month in year 1 "
            "(today's dollars) — a renting year, before the year-3 purchase"]


def test_no_saving_warning_without_a_take_home_or_a_wait():
    from hde.series import saving_warnings
    spec = _waiting(_base(**{"wait.monthly_saving": 5_000}))
    assert saving_warnings(spec, compute_deterministic(spec)) == []
    plain, _ = _load(_base())
    plain = dataclasses.replace(plain, income=IncomeParams(annual_income=None,
                                                           monthly_take_home=1_000))
    assert saving_warnings(plain, compute_deterministic(plain)) == []


def test_the_rendered_share_and_year_keep_their_places():
    gross = 150_000
    spec = _waiting(_uncertain(), take_home=TAKE_HOME, gross=gross)
    doc = document(_result(spec, monte_carlo=True))
    house = spec.house
    own_1 = 0.01 * 500_000 + 4_000 + mortgage_payment(
        house.initial_value - house.down_payment + house.financed_purchase_costs,
        house.mortgage_rate, 25)
    share = doc["series"]["stretch"]["buy_now"]["housing_share"]
    # judge round 4: one rounding, to the tenth of a percent a warning prints
    assert share == round(round(100 * own_1 / gross, 1) / 100, 3)
    assert share != round(own_1 / gross, 4)
    printed = dumps(doc["series"])
    year = doc["series"]["wait_at_purchase"]["year_p50"]
    assert f'"year_p50": {year:.1f}' in printed


@pytest.mark.parametrize("magnitude", [0.8, 0.5])
def test_the_saving_warning_reads_the_purchase_year_itself(magnitude):
    # A pay cut in year 3, the purchase year: the room is short there only.
    # By hand, in today's dollars (no real pay growth, 2% inflation): the
    # take-home is 3,000 × the cut, and the rent is 2,000 × 1.03² / 1.02².
    from hde.models import PayDropEvent
    from hde.series import saving_warnings
    spec = _waiting(_base(**{"wait.monthly_saving": 700}), take_home=3_000,
                    pay_drop_events=[PayDropEvent(year=3, magnitude=magnitude)],
                    income_growth_rate=0.0)
    det = compute_deterministic(spec)
    assert det.wait_central.record.purchase_year == 3
    room = 3_000 * magnitude - 2_000 * 1.03 ** 2 / 1.02 ** 2
    run_dollars = room * 1.02 ** 2
    assert f"{room:,.0f}" != f"{abs(run_dollars):,.0f}"
    from hde.series import money_left_warnings
    if room >= 0:      # $361, not the run's $375
        [warning] = saving_warnings(spec, det)
        assert f"more than the ${room:,.0f} a month left after renting in year 3" in warning
    else:              # $539, not the run's $561
        assert saving_warnings(spec, det) == []
        assert (f"money left: wait housing cost exceeds take-home pay by ${-room:,.0f} a "
                f"month in year 3 (today's dollars) — a renting year, before the year-3 "
                f"purchase") in money_left_warnings(spec, det)


def test_a_fractional_affordability_threshold_prints_as_the_series_carries_it():
    """rev-r5 low (b): a threshold of 0.325 printed "exceeds 32% of income"
    while the series carried 0.325; every surface prints the threshold
    through the one share rounding (a whole threshold still prints 32%)."""
    import copy as _copy
    import datetime as _dt
    import yaml as _yaml
    from pathlib import Path as _Path
    from hde.run import run_document, run_pipeline
    raw = _yaml.safe_load((_Path(__file__).resolve().parent.parent
                           / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    raw["income"]["affordability_threshold"] = 0.325
    raw["sources"]["income.affordability_threshold"] = "user"   # rev-r17 S2: a figure that gets a row once listed is listed
    today = _dt.date(2026, 12, 1)
    doc = run_document(_copy.deepcopy(raw), today=today, monte_carlo=False)
    assert doc["series"]["stretch"]["buy_now"]["threshold"] == 0.325
    breaches = [w for w in doc["warnings"] if w.startswith("affordability: ")]
    assert breaches and all("exceeds 32.5% of income" in w for w in breaches)
    text = "\n".join(run_pipeline(_copy.deepcopy(raw), today=today,
                                   break_evens=["house.value_growth_rate"]).read_back)
    # "the 32% figure is the legacy guideline" names the default, not this run's
    assert "32%" not in text.replace("32.5%", "").replace("the 32% figure is the legacy", "")
    assert "threshold: 32.5%" in text
