"""Buying later at 20% down, beside the priced wait (spec A.16, rulings
2026-12-07: "show both", then "First year it's reachable").

The wait keeps buy-now's down-payment share: that option is priced and it
alone is the verdict's. The same central line, saving the same way, buys at
20% down in the first year k' >= k (k the priced wait's purchase year) whose
pile covers 20% of that year's price, the closing costs and the buffer,
before the horizon; `series.wait_build.twenty_down` states that variant: its
year k', its PV less the priced wait's (positive: the variant costs more),
its money left in the year after its purchase, and the premium and premium
tax the priced wait pays at k, which it avoids. It is central only and
enters nothing else; with no such year the key is absent and nothing else is
said.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import math
from pathlib import Path

import pytest
import yaml

from hde.anchors import ANCHORS
from hde.config import load_config_dict
from hde.run import run_document
from hde.wait import _solved_monthly_saving, _today_factor, at_levels, central_inputs

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
COMFORTABLE = "examples/wait_then_buy_comfortable.yaml"


def _raw(rel=TIGHT):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _doc(raw, **kw):
    return run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, **kw)


def _twenty(doc):
    return (doc.get("series") or {}).get("wait_build", {}).get("twenty_down")


def _with_saving(raw, monthly):
    raw = copy.deepcopy(raw)
    raw["wait"]["monthly_saving"] = monthly
    raw["sources"]["wait.monthly_saving"] = "user"
    return raw


def test_the_tight_household_could_buy_later_at_twenty_down():
    """The tight example's cost-gap saving (about $2,000 a month for three
    years) takes the pile past 20% of the price and the closing costs by year
    3, so the variant is stated."""
    doc = _doc(_raw())
    build = doc["series"]["wait_build"]
    twenty = _twenty(doc)
    assert twenty is not None
    # ruled (b): no total_pv (the wait's plus pv_vs_wait); the year came back
    # with the first-reachable-year ruling, a figure with no other home
    assert set(twenty) == {"year", "pv_vs_wait", "pv_vs_buy_now", "money_left",
                           "premium_avoided", "premium_tax_avoided", "cheapest",
                           "within_band"}  # judge round 6
    # judge round 7: its plain line rides the ranking, outside the series' pin
    assert doc["ranking"]["twenty_down_line"].startswith(
        "One more option worth knowing is putting 20% down when you buy after year 3. ")
    assert build["purchase"]["year"] == twenty["year"] == 3
    assert build["pile"][-1] >= build["twenty_target"][-1]


def _oracle_pair(monthly):
    """The base run and the run whose buy-now puts exactly 20% down: the
    second's priced wait is the first's variant."""
    base = _with_saving(_raw(), monthly)
    oracle = copy.deepcopy(base)
    oracle["house"].pop("cash_available")
    oracle["sources"].pop("house.cash_available")
    oracle["house"]["down_payment"] = 0.2 * oracle["house"]["initial_value"]
    oracle["sources"]["house.down_payment"] = "user"
    return _doc(base), _doc(oracle)


def test_the_variant_is_the_wait_priced_at_a_twenty_percent_share():
    """The oracle is a second run whose buy-now puts exactly 20% down, so its
    priced wait IS the variant: the same pile, the same stated saving (a
    cost-gap saving would move with buy-now's loan), the same year."""
    base, oracle = _oracle_pair(2_000)
    twenty = _twenty(base)
    assert _twenty(oracle) is None  # already 20% down: nothing beside it
    assert (oracle["series"]["wait_build"]["purchase"]["year"]
            == base["series"]["wait_build"]["purchase"]["year"])
    assert twenty["money_left"] == oracle["series"]["stretch"]["wait"]["money_left"]
    # at 20% down the loan is uninsured: no premium, which is what it avoids
    assert oracle["series"]["stretch"]["wait"]["insured"] is False
    assert oracle["series"]["stretch"]["wait"]["premium"] == 0


def test_pv_vs_wait_is_the_variant_less_the_priced_wait():
    """Sign convention (API contract): positive when the variant costs more."""
    base, oracle = _oracle_pair(2_000)
    gap = oracle["deterministic"]["wait"]["total_pv"] - base["deterministic"]["wait"]["total_pv"]
    assert abs(_twenty(base)["pv_vs_wait"] - gap) <= 1 and gap != 0


def test_pv_vs_buy_now_is_the_variant_less_buying_now():
    """Judge round 5 (item 1a): the variant cost less than all three ranked
    options in two trials, and the answer had no figure against buying now
    to say so. The engine subtracts it (same sign rule: positive when the
    variant costs more), from the same oracle run."""
    base, oracle = _oracle_pair(2_000)
    gap = (oracle["deterministic"]["wait"]["total_pv"]
           - base["deterministic"]["house"]["total_pv"])
    twenty = _twenty(base)
    assert abs(twenty["pv_vs_buy_now"] - gap) <= 1 and gap != 0
    # the two differences share the variant: they differ by the wait less buying now
    between = (base["deterministic"]["wait"]["total_pv"]
               - base["deterministic"]["house"]["total_pv"])
    assert abs(twenty["pv_vs_buy_now"] - twenty["pv_vs_wait"] - between) <= 1


def _variant_and_totals(doc):
    totals = {k: v["total_pv"] for k, v in doc["deterministic"].items()
              if isinstance(v, dict) and "total_pv" in v}
    return doc["deterministic"]["wait"]["total_pv"] + _twenty(doc)["pv_vs_wait"], totals


def test_the_variant_never_buys_before_the_priced_wait():
    """rev-r5 D1: with buy-now's share near 20% the cash premium tax buying
    now pays exceeds (0.20 - share) x price, so the 20% target is the LOWER
    one and the variant reached it a year before the priced wait bought
    (year 3 against 4). The owner's text is k' >= k: the search starts at k."""
    raw = _a_shape()
    raw["house"].pop("cash_available"), raw["sources"].pop("house.cash_available")
    raw["house"]["down_payment"] = 129_350
    raw["sources"]["house.down_payment"] = "user"
    raw = _with_saving(raw, 1_884.81)
    doc = _doc(raw)
    k = doc["series"]["wait_build"]["purchase"]["year"]
    assert k == 4
    twenty = _twenty(doc)
    assert twenty is not None and twenty["year"] == k


def test_cheapest_is_flagged_only_when_the_variant_is_below_every_priced_option():
    """Owner direction, judge round 5: when the variant costs less than every
    option the run prices, the answer says so plainly; the engine flags it
    (`cheapest`, present only when true), so no answer compares totals.
    The tight example's variant is below all three (measured); the A shape's
    (0.6% maintenance) is dearer than buying now."""
    doc = _doc(_raw())
    variant, totals = _variant_and_totals(doc)
    assert variant < min(totals.values()) and _twenty(doc)["cheapest"] is True
    doc = _doc(_a_shape())
    variant, totals = _variant_and_totals(doc)
    assert min(totals.values()) < variant < max(totals.values())
    assert "cheapest" not in _twenty(doc)
    # below buying now AND the wait, yet above renting: both differences are
    # negative and it is still not the cheapest, the case the flag exists for
    raw = _raw()
    # $2,200 until the Québec credit (judge round 6) took ~$5,000 off the
    # variant and put it below that rent
    raw["rent"]["monthly_rent"] = 2_150
    doc = _doc(raw)
    variant, totals = _variant_and_totals(doc)
    twenty = _twenty(doc)
    assert twenty["pv_vs_buy_now"] < 0 and twenty["pv_vs_wait"] < 0
    assert totals["rent"] < variant and "cheapest" not in twenty


def test_the_premium_avoided_is_the_priced_wait_s_own():
    doc = _doc(_raw())
    twenty = _twenty(doc)
    assert twenty["premium_avoided"] == doc["series"]["stretch"]["wait"]["premium"] > 0
    rate = ANCHORS["mortgage_insurance.premium_tax_rate.qc"].value
    assert abs(twenty["premium_tax_avoided"] - twenty["premium_avoided"] * rate) <= 1


def test_without_a_take_home_the_money_left_is_null():
    raw = _raw()
    del raw["income"]["monthly_take_home"], raw["sources"]["income.monthly_take_home"]
    twenty = _twenty(_doc(raw))
    assert twenty is not None and twenty["money_left"] is None


def _gate_saving(raw):
    """The stated monthly saving whose pile at N just covers 20% of the year-N
    price, the closing costs at 20% down and the buffer: the gate's edge."""
    spec = load_config_dict(copy.deepcopy(raw))
    plan = spec.wait
    inputs = central_inputs(spec, plan)
    levels = [_today_factor(spec) ** y for y in range(spec.simulation.years + 1)]
    at20 = at_levels(dataclasses.replace(
        inputs, purchase=dataclasses.replace(inputs.purchase, share=0.2)), plan, levels)
    n = plan.years
    price = inputs.owned.value[n]
    close = at20.closing(n, price)
    target = close.down + close.cash_costs + at20.purchase.buffer[n]
    return _solved_monthly_saving(at20, target, _today_factor(spec))


def test_the_variant_buys_in_year_n_exactly_where_the_pile_covers_twenty_percent():
    """Both sides of the year-N edge: a cent above the solved saving buys at
    20% in year N with the priced wait; a few cents below leaves the pile
    dollars short, and the variant buys a year later (the second ruling: it
    was absent there before)."""
    raw = _raw()
    edge = _gate_saving(raw)
    above = _doc(_with_saving(raw, math.ceil(edge * 100) / 100 + 0.01))
    below = _doc(_with_saving(raw, math.floor(edge * 100) / 100 - 0.05))
    assert above["series"]["wait_build"]["purchase"]["year"] == 3 == _twenty(above)["year"]
    assert below["series"]["wait_build"]["purchase"]["year"] == 3
    assert _twenty(below)["year"] == 4


@pytest.mark.parametrize("change", ["twenty_percent", "all_cash", "no_wait"])
def test_the_variant_is_absent_where_it_would_say_nothing(change):
    raw = _raw()
    if change == "twenty_percent":
        raw["house"]["cash_available"] = 200_000
        raw["rent"]["invested_down_payment"] = 200_000
        raw["tax"]["renter_capital"]["tfsa"] = 200_000
    elif change == "all_cash":
        for key in ("cash_available", "mortgage_rate", "mortgage_term_years",
                    "mortgage_insurance"):
            raw["house"].pop(key)
            raw["sources"].pop(f"house.{key}")
        raw["house"]["all_cash"] = True
        raw["sources"]["house.all_cash"] = "user"   # rev-r17 S2
        raw["rent"]["invested_down_payment"] = 800_000
        raw["tax"]["renter_capital"]["tfsa"] = 800_000
    else:
        del raw["wait"]
        raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    doc = _doc(raw)
    assert _twenty(doc) is None
    assert "twenty_down" not in str(doc)


def test_the_variant_enters_nothing_else(monkeypatch):
    """Central only: the verdict, the Monte Carlo, the warnings and their
    notes, and a break-even beside it are what they are without it."""
    import hde.wait as wait_module
    raw = _raw()
    raw.setdefault("simulation", {})["num_sims"] = 200
    with_it = run_document(copy.deepcopy(raw), today=TODAY,
                           break_evens=["house.value_growth_rate"])
    monkeypatch.setattr(wait_module, "_twenty_down", lambda *a, **k: None)
    without = run_document(copy.deepcopy(raw), today=TODAY,
                           break_evens=["house.value_growth_rate"])
    assert _twenty(with_it) is not None and _twenty(without) is None
    with_it["series"]["wait_build"].pop("twenty_down")
    # its plain line rides the ranking after the lead, never a row
    with_it["ranking"].pop("twenty_down_line")
    # judge11 C4: and the down line carries the wait's sentence alone
    with_it["ranking"]["down_line"] = with_it["ranking"]["wait_down_line"]
    # Judge round 5: its one other mark is the break-even's scope, which names
    # the options it ranks beside the variant instead of "every option".
    changes = with_it["break_evens"][0]["cheapest_changes"]
    assert changes["named"] is True
    assert without["break_evens"][0]["cheapest_changes"]["named"] is False
    import json
    # the lead's words name the plans as the table does (trial 15 A K3)
    text = json.dumps(with_it).replace(
        "of the three plans ranked (buying now, renting and saving then buying; the 20%-down "
        "plan is not ranked), ", "of every plan, ")
    assert json.loads(text.replace('"named": true', '"named": false')) == without


def test_the_contract_states_the_sign_the_engine_computes():
    """pv_vs_wait is positive when the variant costs more: the contract says
    so, and the sign follows the two PVs (the variant's read off the oracle
    run)."""
    contract = (REPO / "docs" / "reference" / "API_CONTRACT.md").read_text(encoding="utf-8")
    assert ("`pv_vs_wait` (the variant's present value less the priced wait's: positive when the "
            "variant costs more, negative when it costs less)") in contract
    base, oracle = _oracle_pair(2_000)
    dearer = oracle["deterministic"]["wait"]["total_pv"] > base["deterministic"]["wait"]["total_pv"]
    assert (_twenty(base)["pv_vs_wait"] > 0) is dearer


def test_the_flow_says_one_line_only_when_the_block_is_there():
    """Rule 6 names the variant only behind its own key, so an absent block
    (the gate failed) leaves the answer silent about it: no refusal, no
    warning, no line."""
    from hde import connector_work as work
    answer = work.answer_flow_section("The answer")
    rule6 = next(l for l in answer.splitlines() if l.startswith("6. "))
    # the year it buys (the second ruling) and the sign, since no door
    # serves the contract to the assistant (rev-r4)
    # judge round 5 (item 1b): the variant can cost less than all three
    # ranked options, so every superlative beside it says "of the three"
    # judge round 5 (1c): the line states the variant against buying now and
    # the priced wait, its money left and the premium avoided; rev-r5 H1:
    # its money_left is year k' + 1, said as the year after; the owner's
    # direction: when it is the cheapest plan priced, that is said plainly
    # judge round 6 (ruled): the engine prints the variant's sentence, its
    # gap to the cheapest ranked plan with the tie band's call, and the
    # answer quotes it; within the band of the cheapest it is said too
    # rev-r7 S4 (iii): the engine's sentence states its own scope
    # judge round 7 (J10): one answer quoted it in part 3 and again in part 6
    # the shape rebuild (2026-12-08): the engine's one plain line, after the
    # lead, outside the verdict; absent block, absent key, no line
    # the friend's voice (2026-12-09): in the causes, far from the verdict
    assert rule6.endswith("then ranking.down_line verbatim.")   # judge11 C4: one line
    assert answer.count("down_line") == 1 and "20%" not in answer
    never = _a_shape()
    never["years"] = 4
    assert "twenty_down" not in str(_doc(never))


def _a_shape(raw=None):
    """The tight household budgeting 0.6% maintenance: the cost-gap saving is
    smaller, the pile is about $3,000 short of 20% + closing at year 3, and
    it gets there in year 4 (measured)."""
    raw = copy.deepcopy(raw or _raw())
    raw["house"]["annual_maintenance_rate"] = 0.006
    return raw


def test_the_variant_buys_in_the_first_year_it_reaches_twenty_percent():
    doc = _doc(_a_shape())
    build = doc["series"]["wait_build"]
    assert build["purchase"]["year"] == 3
    twenty = _twenty(doc)
    assert twenty is not None and twenty["year"] == 4
    # the priced wait's premium at ITS year, in today's dollars
    assert twenty["premium_avoided"] == doc["series"]["stretch"]["wait"]["premium"] > 0


def _later_oracle_pair(monthly):
    """For k' > k: the base run with a stated saving, and a run waiting k'
    years whose buy-now puts exactly 20% down with the same saving: that run's
    priced wait is the base's variant (same pile, same saving through k')."""
    base = _with_saving(_a_shape(), monthly)
    k_prime = _twenty(_doc(base))["year"]
    oracle = copy.deepcopy(base)
    oracle["wait"]["years"] = k_prime
    oracle["house"].pop("cash_available")
    oracle["sources"].pop("house.cash_available")
    oracle["house"]["down_payment"] = 0.2 * oracle["house"]["initial_value"]
    oracle["sources"]["house.down_payment"] = "user"
    return _doc(base), _doc(oracle), k_prime


def test_a_later_variant_is_a_longer_wait_priced_at_twenty_percent():
    base, oracle, k_prime = _later_oracle_pair(1_700)
    assert base["series"]["wait_build"]["purchase"]["year"] < k_prime
    assert oracle["series"]["wait_build"]["purchase"]["year"] == k_prime
    twenty = _twenty(base)
    gap = oracle["deterministic"]["wait"]["total_pv"] - base["deterministic"]["wait"]["total_pv"]
    assert abs(twenty["pv_vs_wait"] - gap) <= 1
    assert twenty["money_left"] == oracle["series"]["stretch"]["wait"]["money_left"]
    assert oracle["series"]["stretch"]["wait"]["year"] == k_prime + 1


def test_the_variant_is_absent_when_twenty_percent_is_never_reached():
    """The 0.6%-maintenance household reaches 20% + closing in year 4. With a
    four-year horizon that is no year before the horizon: no year to name,
    no line. A year longer, the line names year 4."""
    raw = _a_shape()
    raw["years"] = 4
    doc = _doc(raw)
    assert doc["series"]["wait_build"]["purchase"]["year"] == 3
    assert _twenty(doc) is None and "twenty_down" not in str(doc)
    raw["years"] = 5
    assert _twenty(_doc(raw))["year"] == 4


def test_the_savings_chart_plots_twenty_down_with_closing_out_to_the_variants_year():
    """Judge round 5 (item 2): the dashed line was 20% of the price alone,
    and the axis stopped at k, so the chart showed the pile crossing "20%"
    a year before the variant could buy. The line is what a 20%-down
    purchase needs (20% of the price, the closing costs at that down payment
    and the buffer), each year's own, and the run-up reaches k'."""
    from hde.charts import chart_specs
    shape = _a_shape()
    shape["wait"]["buffer"] = 2_000          # a cushion the line must carry too
    shape["sources"]["wait.buffer"] = "user"
    doc = _doc(shape)
    build = doc["series"]["wait_build"]
    twenty = _twenty(doc)
    k, k_prime = build["purchase"]["year"], twenty["year"]
    assert (k, k_prime) == (3, 4)
    assert build["years"] == list(range(k_prime + 1))
    assert len(build["target"]) == k + 1           # buying now's share: bought at k
    line = build["twenty_target"]
    assert all(line[t] > 0.2 * build["price"][t] for t in build["years"])
    assert build["pile"][k] < line[k] and build["pile"][k_prime] >= line[k_prime]
    # the variant's own target, read off the oracle run that buys at 20% down
    oracle = copy.deepcopy(shape)
    oracle["house"].pop("cash_available"), oracle["sources"].pop("house.cash_available")
    oracle["house"]["down_payment"] = 0.2 * oracle["house"]["initial_value"]
    oracle["sources"]["house.down_payment"] = "user"
    oracle["wait"]["years"] = k_prime
    other = _doc(oracle)["series"]["wait_build"]
    assert abs(other["target"][k_prime] - line[k_prime]) <= 1
    savings = chart_specs(doc["series"], "house")[1]
    by_label = {l["label"]: l for l in savings["lines"]}
    assert by_label["20% down + closing"]["x"] == build["years"]
    assert by_label["What buying needs"]["x"] == build["years"][:k + 1]
    # without a later variant the axis ends at the purchase, as before
    tight = _doc(_raw())["series"]["wait_build"]
    assert tight["years"][-1] == tight["purchase"]["year"] == 3
    assert tight["pile"][3] >= tight["twenty_target"][3] > 0.2 * tight["price"][3]


def _same(got, want):
    """The engine's sentence against one built from the document's whole-dollar
    totals: the same words, the gap within a dollar of rounding."""
    import re
    money = r"\$([\d,]+)"
    assert re.sub(money, "$X", got) == re.sub(money, "$X", want), (got, want)
    g, w = (int(re.search(money, t).group(1).replace(",", "")) for t in (got, want))
    assert abs(g - w) <= 1, (got, want)


def _expected_sentence(doc, variant, totals):
    """The engine's sentence, from the document's own totals: the gap to the
    cheapest ranked option, over the cheaper side's PV, against the tie band;
    the money left after buying and the premium skipped from the block."""
    band = ANCHORS["verdict.tie_band"].value
    best = min(totals, key=totals.get)
    gap = abs(variant - totals[best])
    cheaper = min(variant, totals[best])
    frac = gap / abs(cheaper)
    k = doc["series"]["wait_build"]["purchase"]["year"]
    names = {"rent": 'renting', "house": 'buying now', "condo": 'buying now',
             "wait": "saving then buying"}
    twenty = _twenty(doc)
    more = twenty["year"] - k
    words = {1: "a", 2: "two", 3: "three"}
    # trial 15 A K2: the year it buys said once, as the plans name theirs
    year = twenty["year"]
    name = (f"buying with 20% down after year {year}, {words.get(more, more)} "
            f"year{'s' if more > 1 else ''} after the {k}-year wait"
            if more else f"putting 20% down when you buy after year {k}")
    head = f"One more option worth knowing is {name}. That option"
    cheaper = variant < totals[best]
    # judge round 9, item 5: "clearly" replaces "more than 5% apart"; trial 15 A
    # K3: inside the band, the lead's "about even"
    text = (f"{head} comes out about even with {names[best]}, ${gap:,.0f} ({frac:.1%}) "
            f"{'cheaper' if cheaper else 'more'}" if frac < band
            else f"{head} costs clearly {'less' if cheaper else 'more'} than {names[best]}, "
                 f"by ${gap:,.0f} ({frac:.1%})")
    if twenty["money_left"] is not None:
        text += f", leaves ${twenty['money_left']:,} a month after buying"
    if twenty["premium_avoided"]:
        text += f", and skips the ${twenty['premium_avoided']:,} mortgage insurance"
        if twenty["premium_tax_avoided"]:
            text += f" and ${twenty['premium_tax_avoided']:,} tax on it"
    return text + ".", frac < band


@pytest.mark.parametrize("shape", ["tight", "a_shape", "rent_2150"])
def test_the_variant_states_its_gap_to_the_cheapest_with_the_tie_band(shape):
    """Judge round 6 (ruling): a plan within the 5% band of the cheapest is
    too close to call with it. The engine prints the sentence (gap, share,
    the option it is against, the band's call); the answer quotes it."""
    raw = {"tight": _raw, "a_shape": _a_shape}.get(shape, _raw)()
    if shape == "rent_2150":
        raw["rent"]["monthly_rent"] = 2_150
    doc = _doc(raw)
    variant, totals = _variant_and_totals(doc)
    want, within = _expected_sentence(doc, variant, totals)
    twenty = _twenty(doc)
    _same(doc["ranking"]["twenty_down_line"], want)
    assert twenty["within_band"] is within


def test_a_variant_outside_the_band_says_so():
    """Far dearer than renting at a low rent: the sentence says the gap is
    outside the band, never too close to call."""
    raw = _raw()
    raw["rent"]["monthly_rent"] = 1_200
    doc = _doc(raw)
    twenty = _twenty(doc)
    variant, totals = _variant_and_totals(doc)
    want, within = _expected_sentence(doc, variant, totals)
    _same(doc["ranking"]["twenty_down_line"], want)
    assert within is False and twenty["within_band"] is False
    assert " clearly " in doc["ranking"]["twenty_down_line"]
    assert "apart" not in doc["ranking"]["twenty_down_line"]


def test_the_gap_is_a_share_of_the_cheaper_side_as_the_verdict_measures_it():
    """The verdict's margin is over the cheapest option's present value; when
    the variant is the cheapest, its own value is the denominator. The
    sentence is the plain line the answer quotes after the verdict (judge
    round 7, the shape rebuild): the plan, its gap to the cheapest asked-for
    plan, the band's call, its money left after buying, the premium skipped.
    The owner's 12-07 card: it never enters the verdict, so it ranks nothing."""
    from types import SimpleNamespace as NS
    from hde.series import _twenty_sentence
    # judge10 R3: the sentence names plans by the table's labels, read off the spec
    SPEC = NS(condo=None, house=NS(), rent=NS(move_out_year=None), wait=NS(option="house"))
    det = NS(condo=None, house=NS(total_pv=120_000.0), rent=NS(total_pv=100_000.0), wait=None)
    assert _twenty_sentence(SPEC, det, 90_000.0, 4, k=3) == (
        "That option costs clearly less than renting, by $10,000 (11.1%).", False)
    assert _twenty_sentence(SPEC, det, 110_000.0, 4, k=3) == (
        "That option costs clearly more than renting, by $10,000 (10.0%).", False)
    # trial 15 A K3: inside the band, the lead's "about even", never "too close to call"
    assert _twenty_sentence(SPEC, det, 104_000.0, 5, k=3, left=1_997.4, premium=16_855.2,
                            premium_tax=1_517.0) == (
        "That option comes out about even with renting, $4,000 (4.0%) more, leaves $1,997 a "
        "month after buying, and skips the $16,855 mortgage insurance and $1,517 tax on it.",
        True)
    assert _twenty_sentence(SPEC, det, 96_000.0, 4, k=3)[0] == (
        "That option comes out about even with renting, $4,000 (4.2%) cheaper.")
    # rev-r10 S3: a gap that one decimal prints as the band prints apart
    # from it, as the verdict's reason does ("(5.0%): too close to call")
    assert _twenty_sentence(SPEC, det, 104_970.0, 4, k=3)[0] == (
        "That option comes out about even with renting, $4,970 (4.97%) more.")
    # the same year as the priced wait: no more years to wait
    assert _twenty_sentence(SPEC, det, 104_000.0, 3, k=3, premium=900.0)[0] == (
        "That option comes out about even with renting, $4,000 (4.0%) more, and skips the $900 "
        "mortgage insurance.")
    # four options ranked: against the cheapest of them, counting no plans
    four = NS(condo=NS(total_pv=115_000.0), house=NS(total_pv=120_000.0),
              rent=NS(total_pv=100_000.0), wait=NS(total_pv=101_000.0))
    assert _twenty_sentence(SPEC, four, 100_500.0, 7, k=3) == (
        "That option comes out about even with renting, $500 (0.5%) more.", True)
    # the priced wait cheapest: named by the year it buys after, not the variant's
    waits = NS(condo=None, house=NS(total_pv=120_000.0), rent=NS(total_pv=101_000.0),
               wait=NS(total_pv=100_000.0))
    assert _twenty_sentence(SPEC, waits, 100_500.0, 4, k=3)[0] == (
        "That option comes out about even with saving then buying, $500 (0.5%) more.")


def test_the_contract_places_a_cheapest_variant_outside_the_verdict():
    """rev-r9 L3: the contract said the answer "says so plainly" when the
    variant is cheapest, against the owner's 12-07 card."""
    contract = (REPO / "docs/reference/API_CONTRACT.md").read_text(encoding="utf-8")
    row = contract[contract.index("`cheapest` (`true`"):][:400]
    assert "says so plainly" not in row
    assert "comes after the verdict, outside it" in row
