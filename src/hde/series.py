"""
Money left each month, the stretch, and the chart series (spec A.4, A.9, A.10).

Every block here is built only when it is asked for: `money_left` with a
take-home figure, the wait's blocks with a `wait:` plan, the stretch with
either. A config with neither gets no `series` at all, so nothing it printed
before moves.

* **Money left each month** = monthly take-home pay − housing cash costs / 12.
  The housing cash costs are `_annual_costs_for_option` exactly (the
  affordability convention: year 1 unescalated). The take-home figure is the
  user's own; it follows the income trajectory, pay drops included. For the
  wait, the years up to its purchase year k are the renter's costs and the
  planned saving sits inside the room (`of_which_saving`); from k + 1 they are
  buy-now's owner costs with the k-loan's payment in place of buy-now's.
* **Display units.** Year t's flow is shown in today's dollars, deflated by
  (1 + inflation)^(t − 1) in nominal mode, matching the unescalated year 1; a
  value at the end of year t (a price, a pile) by (1 + inflation)^t. Real
  mode's figures are today's dollars already. Pricing never reads these.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Optional, Sequence

from .money import money
from .anchors import ANCHORS
from .deterministic import (
    _annual_costs_for_option, _compute_income_trajectory, mortgage_payments_by_year,
    renter_terminal_for, wait_cost_series,
)
from .models import ComparisonDeterministicResult, ComparisonSpec, gap_fraction
from .unpriced import price_share_percent, share_beside, share_percent

MONEY_LEFT_UNITS = "$ a month, today's dollars"
DOLLAR_UNITS = "$, today's dollars"


def _today(spec: ComparisonSpec) -> float:
    econ = spec.economic
    return 1 + econ.inflation_rate if econ.mode == "nominal" else 1.0


def buy_now_option(spec: ComparisonSpec) -> Optional[str]:
    """The owned option "buying now" names: the one the wait buys later, else
    the config's only owned option; None when there is none, or two and no
    wait to say which."""
    if spec.wait is not None:
        return spec.wait.option
    owned = [name for name in ("condo", "house") if getattr(spec, name) is not None]
    return owned[0] if len(owned) == 1 else None


def take_home_by_year(spec: ComparisonSpec) -> Optional[List[float]]:
    """The monthly take-home pay in years 1..H, in the run's dollars: the
    user's figure carried on the income trajectory (growth composed as the
    costs are, pay drops at their year). None without one."""
    income = spec.income
    if income is None or income.monthly_take_home is None:
        return None
    monthly = dataclasses.replace(income, annual_income=income.monthly_take_home)
    return _compute_income_trajectory(monthly, spec.simulation.years, spec.economic)


def gross_by_year(spec: ComparisonSpec) -> Optional[List[float]]:
    income = spec.income
    if income is None or income.annual_income is None:
        return None
    return _compute_income_trajectory(income, spec.simulation.years, spec.economic)


def wait_costs(spec: ComparisonSpec, record: Any) -> List[float]:
    """The wait's housing cash costs in years 1..H, in the run's dollars, on
    the central line: `wait_cost_series` over the central arrays."""
    sim, econ = spec.simulation, spec.economic
    name = spec.wait.option
    params = getattr(spec, name)
    return wait_cost_series(_annual_costs_for_option("rent", spec.rent, sim, econ),
                            _annual_costs_for_option(name, params, sim, econ),
                            mortgage_payments_by_year(params, sim.years), record)


def housing_costs(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> Dict[str, List[float]]:
    """Annual housing cash costs in years 1..H, in the run's dollars, for each
    of buy-now, the wait and renting that the run prices."""
    sim, econ = spec.simulation, spec.economic
    out: Dict[str, List[float]] = {}
    option = buy_now_option(spec)
    if option is not None:
        out["buy_now"] = _annual_costs_for_option(option, getattr(spec, option), sim, econ)
    if spec.wait is not None and det.wait_central is not None:
        out["wait"] = wait_costs(spec, det.wait_central.record)
    if spec.rent is not None:
        out["rent"] = _annual_costs_for_option("rent", spec.rent, sim, econ)
    return out


def _left(spec: ComparisonSpec, take_home: Sequence[float], costs: Sequence[float]) -> List[float]:
    today = _today(spec)
    return [(take_home[t] - costs[t] / 12) / today ** t for t in range(spec.simulation.years)]


def owned_money_left(spec: ComparisonSpec, name: str) -> Optional[List[float]]:
    """An owned option bought now, priced as `money_left` prices buy-now:
    its money left each month, years 1..H, in today's dollars; None without
    a take-home figure. rev-r10 S1: with a condo and a house both priced,
    the kind the wait does not buy is a row of the table too, and `money_left`
    carries buy-now's only (the series keeps its size)."""
    take_home = take_home_by_year(spec)
    if take_home is None:
        return None
    sim, econ = spec.simulation, spec.economic
    return _left(spec, take_home, _annual_costs_for_option(name, getattr(spec, name), sim, econ))


def money_left(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> Optional[Dict[str, Any]]:
    """Money left each month, years 1..H, in today's dollars; None without a
    take-home figure."""
    take_home = take_home_by_year(spec)
    if take_home is None:
        return None
    today = _today(spec)
    horizon = spec.simulation.years
    block: Dict[str, Any] = {"units": MONEY_LEFT_UNITS, "years": list(range(1, horizon + 1))}
    for name, costs in housing_costs(spec, det).items():
        block[name] = _left(spec, take_home, costs)
    if "wait" in block:
        record = det.wait_central.record
        savings = det.wait_central.savings
        block["of_which_saving"] = [
            (savings[t] / 12 / today ** t if t + 1 <= record.purchase_year else 0.0)
            for t in range(horizon)]
    return block


def _whole(dollars: float) -> int:
    """The whole dollars a warning prints, as the number it compares."""
    return int(f"{dollars:.0f}")


def saving_warnings(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> List[str]:
    """A planned saving larger than the room it sits in (ruled 2026-12-06:
    warned, not refused, as the affordability breaches are): the first year
    up to the purchase in which a saving above $0 is more than the money left
    after renting, both in today's dollars and compared as the whole dollars
    they print. A room below $0 is `money_left_warnings`' to state. Empty
    without a take-home figure or a wait, or when the room always holds it."""
    if spec.wait is None:
        return []
    block = money_left(spec, det)
    if block is None:
        return []
    k = det.wait_central.record.purchase_year
    for t, (saving, room) in enumerate(zip(block["of_which_saving"][:k], block["wait"][:k])):
        s, r = _whole(saving), _whole(room)
        if s > r >= 0:
            return [f"wait: the planned saving of {money(s, None)} a month is more than the {money(r, None)} a "
                    f"month left after renting in year {t + 1} (today's dollars) — the plan "
                    f"saves money the household does not have that year"]
    return []


def money_left_warnings(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> List[str]:
    """Every option the run prices whose housing cost exceeds the take-home pay
    in some year (ruled 2026-12-07): one warning each, at the first such year,
    the shortfall in today's dollars compared as the whole dollars it prints.
    With or without a wait; empty without a take-home figure."""
    take_home = take_home_by_year(spec)
    if take_home is None:
        return []
    sim, econ = spec.simulation, spec.economic
    today = _today(spec)
    costs: Dict[str, List[float]] = {
        name: _annual_costs_for_option(name, getattr(spec, name), sim, econ)
        for name in ("condo", "house", "rent") if getattr(spec, name) is not None}
    k = None
    if spec.wait is not None and det.wait_central is not None:
        k = det.wait_central.record.purchase_year
        costs["wait"] = wait_costs(spec, det.wait_central.record)
    warnings: List[str] = []
    for name, cost in costs.items():
        for t in range(sim.years):
            short = -_whole((take_home[t] - cost[t] / 12) / today ** t)
            if short > 0:
                leg = ("" if name != "wait" else
                       f" — a renting year, before the year-{k} purchase" if t + 1 <= k else
                       f" — owning, after the year-{k} purchase")
                warnings.append(f"money left: {name} housing cost exceeds take-home pay by "
                                f"{money(short, None)} a month in year {t + 1} (today's dollars){leg}")
                break
    return warnings


def _stretch_at(spec: ComparisonSpec, costs: Sequence[float], year: int,
                gross: Optional[Sequence[float]], take_home: Optional[Sequence[float]],
                premium: float) -> Dict[str, Any]:
    today = _today(spec)
    income = spec.income
    threshold = (income.affordability_threshold if income is not None
                 else ANCHORS["income.affordability_threshold"].value)
    cost = costs[year - 1]
    return {
        "year": year,
        "housing_share": cost / gross[year - 1] if gross is not None else None,
        "threshold": threshold,
        "insured": premium > 0,
        "premium": premium,
        "money_left": ((take_home[year - 1] - cost / 12) / today ** (year - 1)
                       if take_home is not None else None),
    }


def stretch(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> Optional[Dict[str, Any]]:
    """Spec A.4: buy-now in year 1 and the wait in the year after its central
    purchase, each with its gross housing share, the threshold, whether the
    loan is insured and its premium (today's dollars), and the money left.
    `binds` is true when either share is above the threshold or either loan
    is insured. None with no buy-now option to read; `series` builds it only
    with a wait or a take-home figure."""
    option = buy_now_option(spec)
    if option is None:
        return None
    gross, take_home = gross_by_year(spec), take_home_by_year(spec)
    costs = housing_costs(spec, det)
    params = getattr(spec, option)
    insurance = params.mortgage_insurance
    block: Dict[str, Any] = {"buy_now": _stretch_at(
        spec, costs["buy_now"], 1, gross, take_home,
        insurance.premium if insurance is not None else 0.0)}
    if "wait" in costs:
        record = det.wait_central.record
        k = record.purchase_year
        renting: Dict[str, Any] = {}
        if take_home is not None:
            # Left to live on (cold trials 2026-12-07): in the renting years
            # the planned saving sits inside the room, so what is left to
            # spend is the room less the saving; buying now plans no saving,
            # so its room is what it leaves to live on. Stated here so no
            # answer computes it, or compares the wrong two figures.
            room = take_home[0] - costs["wait"][0] / 12
            saving = det.wait_central.savings[0] / 12 if k >= 1 else 0.0
            # Year 1's figures; the room is money_left.wait[0], carried so
            # the lead can say it with the saving inside it (round-3 judge).
            renting = {"money_left": room, "saving": saving, "left_to_live_on": room - saving}
        if gross is not None and "rent" in costs:
            # Renting's own share of income in year 1 (round-2 trials
            # 2026-12-07), against the same line as the owned paths'.
            renting.update(housing_share=costs["rent"][0] / gross[0],
                           threshold=block["buy_now"]["threshold"])
        step = spec.rent.step_year if spec.rent is not None else None
        if step is not None and "rent" in costs and (gross is not None or take_home is not None):
            # Year 1 at home is the rosiest year; the year after the move is
            # the apartment's (docs/specs/2026-12-08-living-with-family.md).
            left = ((take_home[step - 1] - costs["rent"][step - 1] / 12)
                    / _today(spec) ** (step - 1) if take_home is not None else None)
            renting["after_move_out"] = {
                "year": step,
                "money_left": left,
                "housing_share": (costs["rent"][step - 1] / gross[step - 1]
                                  if gross is not None else None),
            }
            # Judge round 6 and rev-r6 D3: the apartment's first year holds
            # the wait's saving while the wait still saves (year step <= k),
            # split out as year 1's is; after the purchase only the rent
            # option rents, and it saves nothing.
            if left is not None:
                after_saving = (det.wait_central.savings[step - 1] / 12 / _today(spec) ** (step - 1)
                                if k is None or step <= k else 0.0)
                renting["after_move_out"].update(saving=after_saving,
                                                 left_to_live_on=left - after_saving)
        if renting:
            block["renting"] = renting
        insured = record.closing_records[1]
        premium = insured.premium / _today(spec) ** k if insured is not None else 0.0
        block["wait"] = _stretch_at(spec, costs["wait"], k + 1, gross, take_home, premium)
        if take_home is not None:
            block["wait"]["buy_now_money_left"] = (
                (take_home[k] - costs["buy_now"][k] / 12) / _today(spec) ** k)
            # Judge round 7 (J6): the settled year's comparison, renting's
            # room beside buying now's, both the year after the purchase,
            # where renting saves nothing (year 1's left_to_live_on holds
            # only while the wait saves).
            if "rent" in costs:
                block["wait"]["rent_money_left"] = (
                    (take_home[k] - costs["rent"][k] / 12) / _today(spec) ** k)
    return {"binds": stretch_binds(block["buy_now"], block.get("wait")), **block}


def attach_stress_shares(charted: Dict[str, Any], spec: ComparisonSpec,
                         det: ComparisonDeterministicResult, raw: Dict[str, Any]) -> None:
    """Beside a wait, each path's housing share at the lender's minimum
    qualifying rate (`stress_share`: buying now's year 1, the wait's year
    after its purchase), read off the same loads its two warning lines print,
    so the stretch section can state them (round-3 judge, 2026-12-07)."""
    block = charted.get("stretch")
    if not block:
        return
    from .unpriced import qualifying_loads
    buy_now = buy_now_option(spec)
    for load in qualifying_loads(spec, det, raw):
        name = "wait" if load.option == "wait" else ("buy_now" if load.option == buy_now else None)
        if name is not None and block.get(name) is not None:
            block[name]["stress_share"] = _share(load.qualifying_ratio_year1)


def stretch_binds(buy_now: Dict[str, Any], wait: Optional[Dict[str, Any]]) -> bool:
    """True when either path's gross housing share is above its threshold, or
    either path's loan is insured (spec A.4). A null share binds nothing."""
    return any(
        (block["housing_share"] is not None and block["housing_share"] > block["threshold"])
        or block["insured"]
        for block in (buy_now, wait) if block is not None)


def wait_build(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> Optional[Dict[str, Any]]:
    """The run-up on the central line, years 0..k, in today's dollars: the
    pile, the price, the purchase target and what a 20%-down purchase needs
    (20% of the price, its closing costs and the buffer) at the end of each
    year. The year the pile meets the target is the purchase, and `purchase`
    says it: the year, the down payment as a share of the price, and what of
    the pile stays invested (round-2 trials 2026-12-07). When buying later at
    20% down lands later, in k' (spec A.16), the run-up reaches k': the pile
    and price go on as that variant saves, the target stops at k (judge
    round 5)."""
    if spec.wait is None or det.wait_central is None:
        return None
    today = _today(spec)
    central = det.wait_central
    record = central.record
    build = record.build
    later = central.twenty_down[1].build if central.twenty_down is not None else ()
    run_up = later if len(later) > len(build) else build
    out: Dict[str, Any] = {
        "units": DOLLAR_UNITS,
        "years": [row.year for row in run_up],
        "pile": [row.pile / today ** row.year for row in run_up],
        "price": [row.price / today ** row.year for row in run_up],
        "target": [row.target / today ** row.year for row in build],
        "twenty_target": [central.twenty_line[row.year] / today ** row.year for row in run_up],
    }
    k = record.purchase_year
    if k is not None:
        out["purchase"] = {"year": k, "down_share": record.down / record.price,
                           "stays_invested": record.excess / today ** k}
    twenty = det.wait_central.twenty_down
    if k is not None and twenty is not None:
        out["twenty_down"] = _twenty_down_block(spec, det, twenty)
    return out


def _twenty_figures(spec: ComparisonSpec, det: ComparisonDeterministicResult,
                    twenty: Any) -> Dict[str, Any]:
    """The variant's figures, computed once for its block and its line."""
    today = _today(spec)
    total, record = twenty
    k_prime = record.purchase_year
    take_home = take_home_by_year(spec)
    left = None
    if take_home is not None:
        left = (take_home[k_prime] - wait_costs(spec, record)[k_prime] / 12) / today ** k_prime
    priced = det.wait_central.record
    insured, k = priced.closing_records[1], priced.purchase_year
    return {"total": total, "year": k_prime, "k": k, "left": left,
            "premium": (insured.premium if insured is not None else 0.0) / today ** k,
            "premium_tax": (insured.premium_tax if insured is not None else 0.0) / today ** k}


def _twenty_down_block(spec: ComparisonSpec, det: ComparisonDeterministicResult,
                       twenty: Any) -> Dict[str, Any]:
    """Spec A.16: buying later at 20% down, beside the priced wait. Its year
    k' (the first it reaches 20%, k or later), its PV less the priced wait's
    and less buying now's (positive: the variant costs more; judge round 5:
    it can cost less than every ranked option), its money left a month in the year
    after its purchase, and the premium and premium tax the priced wait pays
    at its own year k, which the variant avoids. Its plain line rides
    `ranking` (`twenty_down_line`), outside the series' byte pin."""
    f = _twenty_figures(spec, det, twenty)
    total = f["total"]
    # below every option the run prices; present only when true. The line
    # still comes after the verdict, outside it (the owner's 12-07 card)
    totals = [getattr(det, name).total_pv for name in ("condo", "house", "rent", "wait")
              if getattr(det, name, None) is not None]
    cheapest = {"cheapest": True} if total < min(totals) else {}
    _, within = _twenty_sentence(spec, det, total, f["year"], k=f["k"])
    return {"year": f["year"],
            "within_band": within,
            "pv_vs_wait": total - det.wait_central.result.total_pv,
            "pv_vs_buy_now": total - getattr(det, buy_now_option(spec)).total_pv,
            "money_left": f["left"],
            "premium_avoided": f["premium"],
            "premium_tax_avoided": f["premium_tax"], **cheapest}


# judge12 J6: the one sentence on why buying later's money left each month
# differs: it keeps a share down and the rest of its savings is not put down
WAIT_DOWN_WHY = ", not put down, which is why its money left each month differs"


def wait_down_line(spec: ComparisonSpec, det: ComparisonDeterministicResult,
                   futures: bool = False, monthly: bool = True) -> Optional[str]:
    """Why buying later puts so little down (judge round 8, item 6: 7.41%
    after three years of saving read as a slip): the central purchase takes
    buying now's share of the price, and what the pile holds beyond it stays
    invested. One plain line on `ranking`, outside the series' byte pin;
    None when the central line never buys. With `futures` (a Monte Carlo
    ran, whose paths buy at prices of their own) it says it reads the
    best-guess price (rev-r11 L1)."""
    from .ranking import cap, table_name
    central = det.wait_central
    if central is None or central.record.purchase_year is None:
        return None
    record = central.record
    k = record.purchase_year
    later = cap(table_name(spec, "wait", k))   # judge10 R3
    from .wait import minimum_binds
    share = record.down / record.price
    now = getattr(spec, buy_now_option(spec))
    now_share = None if now.down_payment is None else now.down_payment / now.initial_value
    now_name = table_name(spec, buy_now_option(spec))
    matches = ""
    if share >= 1 - 1e-9:
        head = f"{later} pays the whole price in cash"
    elif now_share is not None and minimum_binds(now_share, record.down, record.price):
        # the lead's item A: buy-now's share of the later price is under the minimum
        head = (f"{later} puts {price_share_percent(share):.2f}% down, Canada's minimum at that "
                f"price ({now_name} puts {price_share_percent(now_share):.2f}%)")
    else:
        # judge11 C4: "Waiting keeps the same 9.23% down"
        head = f"{later} keeps the same {price_share_percent(share):.2f}% down"
        matches = f" as {now_name}"
    stays = _whole(record.excess / _today(spec) ** k)
    if futures:
        # the first letter down, past a name's opening quote (judge10 R3)
        at = next(i for i, ch in enumerate(head) if ch.isalpha())
        head = "On the best-guess price, " + head[:at] + head[at].lower() + head[at + 1:]
    if stays >= 1:
        # judge12 J6: one fixed sentence on why its month differs, never the
        # assistant's own; a cash purchase owes no mortgage, so not there, and
        # only beside a table that shows the money left each month (`monthly`)
        why = WAIT_DOWN_WHY if monthly and share < 1 - 1e-9 else ""
        return f"{head}; the extra {money(stays, None)} stays invested{why}."
    # nothing kept invested: the same share is said against what it matches
    return f"{head}{matches}."


def fhsa_line(spec: ComparisonSpec) -> Optional[str]:
    """The FHSA rollover in plain words (judge round 9, item 5): a renter's
    FHSA money moves to an RRSP tax-free and is taxed on the RRSP withdrawal
    in retirement (rev-r12 B1: the line had the move itself taxed), at the haircut
    the tax line prices, in today's money. The rollover alone, never the
    capital warning's net term, which also carries the taxable share's drag.
    None with no FHSA money or a haircut under a dollar."""
    rc = spec.tax.renter_capital if spec.tax is not None else None
    if spec.rent is None or rc is None:
        return None
    from .config import renter_terminal_for
    from .ranking import table_name
    terminal = renter_terminal_for(spec)
    pv = terminal.haircut / (1 + spec.simulation.discount_rate) ** spec.simulation.years
    if pv < 0.5:
        return None
    # rev-r15 L3: in plain words; judge10 R3: the path as the table names it
    return (f"If you never buy, your FHSA money moves to an RRSP with no tax on the move, but "
            f"you'd pay tax when you take it out in retirement: {money(pv)} in today's money, "
            f"a cost of {table_name(spec, 'rent')}.")


def squeeze_line(spec: ComparisonSpec, det: ComparisonDeterministicResult,
                 shown: Sequence[int]) -> Optional[str]:
    """The tightest year while saving, in plain words (judge round 9, item 6:
    trial D's year 3, $1,356 a month after saving, showed only in the chart):
    the year the wait leaves least after its saving, when that is below what
    buying now leaves that year and the table's own columns (`shown`) miss
    it. Years up to the purchase, where the saving is paid (renting holds the
    same figure there). None otherwise."""
    block = money_left(spec, det)
    if block is None or "wait" not in block or "buy_now" not in block:
        return None
    saving = block["of_which_saving"]
    after = [w - s for w, s in zip(block["wait"], saving)]
    t = min((i for i in range(len(after)) if saving[i] > 0), key=lambda i: after[i], default=None)
    if t is None:
        return None
    left, now = _whole(after[t]), _whole(block["buy_now"][t])
    if t + 1 in shown or left >= now:
        return None
    from .ranking import table_name
    head = f"While saving, year {t + 1} is the tightest: "
    paid = money(_whole(saving[t]), None)
    plan = table_name(spec, buy_now_option(spec))
    if left >= 0:
        return (f"{head}{money(left, None)} a month left after saving {paid}, less than the "
                f"{money(now, None)} {plan} leaves that year.")
    # rev-r12: money short is said as short ("-$480 a month left" read as a figure)
    beside = (f"against {money(-now, None)} short {plan} that year" if now < 0
              else f"while {plan} leaves {money(now, None)} that year")
    return f"{head}you'd be {money(-left, None)} a month short after saving {paid}, {beside}."


def twenty_down_line(spec: ComparisonSpec, det: ComparisonDeterministicResult,
                     futures: bool = False) -> Optional[str]:
    """The 20%-down plan's plain line, or None without the variant. With
    `futures` it says it is priced on the best-guess line (rev-r11 L1)."""
    twenty = det.wait_central.twenty_down if det.wait_central is not None else None
    if twenty is None:
        return None
    f = _twenty_figures(spec, det, twenty)
    line = _twenty_sentence(spec, det, f["total"], f["year"], k=f["k"], left=f["left"],
                            premium=f["premium"], premium_tax=f["premium_tax"])[0]
    # judge10 R6: one more option, beside the verdict and never in it;
    # trial 15 A K2: the year it buys said once, as the plans name theirs
    # ("buying after year k", `ranking.plan_name`), beside the wait's own
    # ("buying a year later … Wait 4 years" read as two different years)
    year, k = f["year"], f["k"]
    more = year - k
    from .ranking import _kind
    kind = _kind(spec, "wait")
    name = (f"buying{kind} with 20% down after year {year}, "
            f"{'a' if more == 1 else _WORDS.get(more, more)} year{'s' if more > 1 else ''} "
            f"after the {k}-year wait" if more
            else f"putting 20% down when you buy{kind} after year {k}")
    head = "One more option worth knowing" + (", on the best-guess price," if futures else "")
    return f"{head} is {name}. {line}"


def down_line(wait_down: Optional[str], twenty_down: Optional[str]) -> Optional[str]:
    """The causes' one line on the down payment (judge11 C4): why buying
    later puts so little down, then the 20%-down plan, when both print;
    else whichever does. The 20%-down plan keeps its "One more option worth
    knowing" lead-in (judge12 J7: cut here, the answer dropped it and the
    plan read as one the verdict weighed)."""
    if wait_down and twenty_down:
        return f"{wait_down} {twenty_down}"
    return wait_down or twenty_down


_WORDS = {1: "one", 2: "two", 3: "three"}


def _twenty_sentence(spec: ComparisonSpec, det: Any, total: float, year: int, *, k: int,
                     left: Optional[float] = None, premium: float = 0.0,
                     premium_tax: float = 0.0) -> tuple:
    """The 20%-down plan as one plain line, which the answer quotes right
    after the verdict and never in it (the owner's 12-07 card; judge round 7,
    the shape rebuild), after the line naming it (`twenty_down_line`): its
    gap to the cheapest asked-for plan over the cheaper side's
    present value (`gap_fraction`, as the verdict measures its margin), the
    band's call, its money left a month after buying, and the premium and
    premium tax it skips. It ranks nothing."""
    from .ranking import table_name
    band = ANCHORS["verdict.tie_band"].value
    ranked = {name: getattr(det, name).total_pv for name in ("condo", "house", "rent", "wait")
              if getattr(det, name, None) is not None}
    best = min(ranked, key=ranked.get)
    gap = abs(total - ranked[best])
    frac = gap_fraction(total, ranked[best])
    within = frac < band
    more = year - k
    cheaper = total < ranked[best]
    # rev-r9 L2: against the wait buying in its own year, the difference is
    # the down payment, so the wait is named by it
    against = table_name(spec, best, k) + (" with less down" if best == "wait" and not more else "")
    # in plain words (rev-r7 S4 i): "tie band" is banned in the answer; past
    # the band the call is "clearly" (judge round 9, item 5: "more than 5%
    # apart" was the band's mechanics, not the call); inside it, the lead's
    # own "about even" (trial 15 A K3: "cheaper than buying now, too close
    # to call" was a second vocabulary beside the table's)
    gap_text = f"{money(gap)} ({share_beside(frac, band)}%)"
    text = (f"That option comes out about even with {against}, {gap_text} "
            f"{'cheaper' if cheaper else 'more'}" if within
            else f"That option costs clearly {'less' if cheaper else 'more'} than {against}, "
                 f"by {gap_text}")
    if left is not None:
        text += f", leaves {money(_whole(left), None)} a month after buying"
    if _whole(premium):
        text += f", and skips the {money(_whole(premium), None)} mortgage insurance"
        if _whole(premium_tax):
            text += f" and {money(_whole(premium_tax), None)} tax on it"
    return text + ".", within


def tied_up(spec: ComparisonSpec, det: ComparisonDeterministicResult) -> Optional[Dict[str, Any]]:
    """Spec A.4, household B's second figure: the money buying now leaves in
    the home at year 0 once any first-time-buyer credit has come back (the
    down payment and the closing costs net of Québec's credit, as its present
    value charges them; rev-r7 S2). It is not the cash needed at closing: that
    is the gross figure, the owned option's financing line and
    `wait_build.target`. And what that same sum grows to by the horizon at
    the renter's return (`renter_terminal_for`'s growth, per dollar), in
    today's dollars."""
    if spec.wait is None or spec.rent is None:
        return None
    option = getattr(det, spec.wait.option)
    cash = option.breakdown["downpayment_pv"] + option.breakdown["purchase_costs_pv"]
    # The renter's blended rate is (V / capital)^(1/H) − 1, so a sum equal to
    # the renter's capital grows to exactly the renter's terminal value; with
    # no renter capital it is the return itself.
    horizon = spec.simulation.years
    growth = (1 + renter_terminal_for(spec).blended_rate) ** horizon
    return {"cash_year0": cash, "grown_at_H": cash * growth / _today(spec) ** horizon}


# Shares of income keep the tenth of a percent every surface prints
# (`share_percent`), a down share the hundredth its financing warning prints
# (`price_share_percent`), path shares four places (one path in 10,000
# is not none), the years' percentiles one place; every other figure is
# whole dollars.
_SHARES = frozenset({"housing_share", "threshold", "stress_share"})
_FRACTIONS = frozenset({"prob_late", "prob_never"})
_YEARS = frozenset({"year_p5", "year_p50", "year_p95"})


def _share(fraction: float) -> float:
    """A fraction carried as `share_percent` prints it (0.418 for 41.8%)."""
    return round(share_percent(fraction) / 100, 3)


def _rounded(node: Any, key: Optional[str] = None) -> Any:
    if isinstance(node, dict):
        out = {k: _rounded(v, k) for k, v in node.items()}
        # rev-r9 L7: a stretch share beside its threshold keeps the decimals
        # that separate it from that line (`share_beside`), as it prints
        line = node.get("threshold")
        share = node.get("housing_share")
        if isinstance(line, float) and isinstance(share, float):
            out["housing_share"] = round(float(share_beside(share, line)) / 100, 5)
        return out
    if isinstance(node, list):
        return [_rounded(v, key) for v in node]
    if isinstance(node, bool) or node is None or isinstance(node, (int, str)):
        return node
    if key in _SHARES:
        return _share(node)
    if key == "down_share":
        return round(price_share_percent(node) / 100, 4)
    if key in _FRACTIONS:
        return round(node, 4)
    if key in _YEARS:
        return round(node, 1)
    return int(round(node))


def series(spec: ComparisonSpec, det: Optional[ComparisonDeterministicResult],
           mc: Any = None) -> Optional[Dict[str, Any]]:
    """The `series` block of the --json document (spec A.10), rounded once
    here so every surface reads the same figures. None — and so no key — on a
    run with neither a wait nor a take-home figure."""
    if spec.wait is None and take_home_by_year(spec) is None:
        return None
    blocks: Dict[str, Any] = {}
    if det is not None:
        blocks["money_left"] = money_left(spec, det)
        blocks["wait_build"] = wait_build(spec, det)
    if mc is not None and getattr(mc, "wait_paths", None) is not None:
        from .wait import wait_at_purchase
        blocks["wait_at_purchase"] = wait_at_purchase(spec, mc.wait_paths)
    if det is not None:
        blocks["stretch"] = stretch(spec, det)
        blocks["tied_up"] = tied_up(spec, det)
    return _rounded({key: block for key, block in blocks.items() if block is not None})
