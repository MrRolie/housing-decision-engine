"""Québec's refundable first-time-buyer credit, applied as cash in the
purchase year (judge round 6, item 6a, ruled 2026-12-08).

The source (land_transfer_tax.qc.first_time_buyer_credit_max): 100% of the
first $5,000 of duty plus 25% of the next $3,500, at most $5,875; reduced
progressively above a home value of $750,000, nil at $1,000,000, with no
formula for the taper. The engine applies the two tiers up to $750,000 on the
NOMINAL purchase-year price, applies nothing in the taper and says so, and
counts the credit as cash in the purchase year (the advance from October 2026,
or the return): it never joins the down payment."""

from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.land_transfer_tax import quebec_credit
from hde.run import run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
CREDIT = "land_transfer_tax.qc.first_time_buyer_credit_max"


@pytest.mark.parametrize("duty, credit", [(4_000, 4_000), (5_000, 5_000), (6_000, 5_250),
                                          (8_500, 5_875), (9_000, 5_875)])
def test_the_two_tiers(duty, credit):
    assert quebec_credit(duty, 500_000) == (pytest.approx(credit), "applied")


@pytest.mark.parametrize("price, state", [(750_000, "applied"), (750_001, "taper"),
                                          (999_999, "taper"), (1_000_000, "nil"),
                                          (1_400_000, "nil")])
def test_the_price_thresholds(price, state):
    amount, got = quebec_credit(8_000, price)
    assert got == state
    assert (amount > 0) == (state == "applied")


def _example(name):
    return yaml.safe_load((REPO / "examples" / f"{name}.yaml").read_text(encoding="utf-8"))


def _plain(owned="condo", **over):
    """The Montréal first-time-buyer example without its tax block (so the
    flag moves nothing but the credit), and without its Monte Carlo."""
    raw = _example("first_time_buyer_montreal")
    raw.pop("tax", None)
    for key in [k for k in raw.get("sources", {}) if k.startswith("tax.")]:
        raw["sources"].pop(key)
    raw["rent"].pop("invested_down_payment", None)
    raw["rent"]["invested_down_payment"] = raw[owned]["cash_available"]
    for key, value in over.items():
        node = raw
        *path, leaf = key.split(".")
        for part in path:
            node = node[part]
        node[leaf] = value
    return raw


def _run(raw, **kw):
    return run_pipeline(copy.deepcopy(raw), today=TODAY, monte_carlo=kw.pop("mc", False), **kw)


def _flag(raw, value):
    raw = copy.deepcopy(raw)
    raw["condo"]["first_time_buyer"] = value
    return raw


def test_buying_now_counts_the_credit_as_cash_at_year_0_and_not_in_the_down_payment():
    raw = _plain()
    yes, no = _run(_flag(raw, True)), _run(_flag(raw, False))
    record = yes.spec.condo.land_transfer_tax
    assert record.credit == pytest.approx(min(record.total, 5_000))   # $4,860 of duty
    assert record.credit_state == "applied"
    assert yes.spec.condo.down_payment == no.spec.condo.down_payment
    assert no.det.condo.total_pv - yes.det.condo.total_pv == pytest.approx(record.credit)
    assert no.spec.condo.land_transfer_tax.credit == 0.0


def test_the_monte_carlo_moves_every_path_by_the_credit():
    raw = _plain(**{"simulation.num_sims": 200})
    yes, no = _run(_flag(raw, True), mc=True), _run(_flag(raw, False), mc=True)
    credit = yes.spec.condo.land_transfer_tax.credit
    assert credit > 0
    assert (no.mc.condo.pvs - yes.mc.condo.pvs) == pytest.approx([credit] * 200)


def test_outside_montreal_quebec_applies_it_too():
    raw = _plain()
    raw["condo"].pop("municipality")
    raw["sources"].pop("condo.municipality")
    run = _run(_flag(raw, True))
    record = run.spec.condo.land_transfer_tax
    assert [leg.schedule for leg in record.legs] == ["Québec droits sur les mutations immobilières 2026"]
    assert record.credit > 0 and record.credit_state == "applied"


def test_ontario_gets_nothing_from_it():
    raw = _plain()
    raw["province"] = "ON"
    raw["condo"].pop("municipality")
    raw["sources"].pop("condo.municipality")
    raw["condo"].pop("province", None)
    record = _run(_flag(raw, True)).spec.condo.land_transfer_tax
    assert record.credit == 0.0 and record.credit_state is None


def test_the_read_back_names_the_credit_and_its_year():
    line = next(l for l in _run(_flag(_plain(), True)).read_back
                if l.startswith("condo purchase costs:"))
    assert ("Québec first-time-buyer credit $4,860, counted as cash in year 0 (paid on the tax "
            "return or as an advance; the source names no end date, so a later purchase assumes "
            f"it still exists) ({CREDIT})") in line
    assert "applied nothing" not in line and "not applied here" not in line


@pytest.mark.parametrize("price, words", [
    (800_000, "no source gives the taper's formula; no credit applied, which leans against buying"),
    (1_000_000, "nil at a price of $1,000,000 or more"),
])
def test_above_750k_nothing_is_applied_and_the_line_says_why(price, words):
    raw = _plain(**{"condo.initial_value": price, "condo.cash_available": price * 0.25})
    run = _run(_flag(raw, True))
    assert run.spec.condo.land_transfer_tax.credit == 0.0
    line = next(l for l in run.read_back if l.startswith("condo purchase costs:"))
    assert words in line and CREDIT in line


def _tight(**over):
    raw = _example("wait_then_buy_tight")
    for key, value in over.items():
        node = raw
        *path, leaf = key.split(".")
        for part in path:
            node = node[part]
        node[leaf] = value
        raw["sources"].setdefault(key, "user")   # rev-r16 B2: a figure the table prints is listed
    return raw


def _house_flag(raw, value):
    raw = copy.deepcopy(raw)
    raw["house"]["first_time_buyer"] = value
    return raw


def test_the_wait_and_the_20_down_plan_take_it_from_their_own_closing():
    raw = _tight()
    yes, no = _run(_house_flag(raw, True)), _run(_house_flag(raw, False))
    wc_yes, wc_no = yes.det.wait_central, no.det.wait_central
    k = wc_yes.record.purchase_year
    assert k == wc_no.record.purchase_year
    credit = wc_yes.record.closing_records[0].credit
    assert credit == pytest.approx(5_875)
    dr = yes.spec.simulation.discount_rate
    assert wc_no.result.total_pv - wc_yes.result.total_pv == pytest.approx(credit / (1 + dr) ** k)
    t_yes, t_no = wc_yes.twenty_down, wc_no.twenty_down
    k2 = t_yes[1].purchase_year
    c2 = t_yes[1].closing_records[0].credit
    assert c2 > 0
    assert t_no[0] - t_yes[0] == pytest.approx(c2 / (1 + dr) ** k2)
    line = next(l for l in yes.read_back if l.startswith("wait first-time-buyer credit:"))
    assert f"counted as cash in year {k}" in line


@pytest.mark.parametrize("first_time", [True, False])
def test_the_target_is_cash_at_closing_and_tied_up_is_what_stays_after_the_credit(first_time):
    """Ruling 2026-12-08: `wait_build.target` is the cash needed at closing,
    before any first-time-buyer credit; `tied_up.cash_year0` is the cash left
    in the home once the credit returns. At year 0 the wait's target is buying
    now's own closing, so the two differ by exactly buying now's credit."""
    from hde.run import run_document
    from hde.series import tied_up
    raw = _house_flag(_tight(), first_time)
    run = _run(raw)
    credit = run.spec.house.land_transfer_tax.credit
    assert (credit > 0) == first_time
    target0 = run.det.wait_central.record.build[0].target
    assert target0 - tied_up(run.spec, run.det)["cash_year0"] == pytest.approx(credit, abs=1e-6)
    series = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["series"]
    printed = series["wait_build"]["target"][0] - series["tied_up"]["cash_year0"]
    assert abs(printed - credit) <= 1                       # each rounded to the dollar


def test_a_wait_whose_price_passes_750k_by_its_year_gets_nothing():
    """The tight house is $650,000 growing 3% nominal: by year 3 it is past
    $710,000; at $730,000 today it is past $750,000 by year 1."""
    raw = _tight(**{"house.initial_value": 730_000})
    run = _run(_house_flag(raw, True))
    assert run.spec.house.land_transfer_tax.credit > 0          # today: under $750k
    record = run.det.wait_central.record.closing_records[0]
    assert record.nominal_price > 750_000
    assert record.credit == 0.0 and record.credit_state == "taper"
    line = next(l for l in run.read_back if l.startswith("wait first-time-buyer credit:"))
    assert "no source gives the taper's formula" in line
    # rev-r7 L4: buying now kept its credit; the wait lost its own, which
    # leans against waiting, not against buying.
    assert line.endswith("no credit applied, which leans against waiting")


def test_in_real_mode_the_threshold_reads_the_nominal_price():
    """Real mode carries prices in today's dollars; the $750,000 line is in
    dollars of the purchase year, so a later price is inflated to it first
    (a financed wait runs nominal only, so the real-mode carry is pinned at
    the two functions it passes through)."""
    from hde.closing import closing_at
    from hde.config import closing_inputs
    from hde.wait import _nominal_levels
    raw = _plain()
    raw["economic"] = {"mode": "real", "inflation_rate": 0.021}
    spec = _run(_flag(raw, True)).spec
    assert _nominal_levels(spec, 3) == pytest.approx([1.0, 1.021, 1.021 ** 2, 1.021 ** 3])
    nominal = _run(_flag(_plain(), True)).spec
    assert _nominal_levels(nominal, 3) == (1.0, 1.0, 1.0, 1.0)
    terms = closing_inputs(_flag(raw, True)["condo"], "condo", raw.get("province"))[0]
    under = closing_at(terms, 740_000, down=148_000).records[0]
    over = closing_at(terms, 740_000, down=148_000, nominal_level=1.021 ** 3).records[0]
    assert under.credit_state == "applied" and under.nominal_price == 740_000
    assert over.credit_state == "taper" and over.credit == 0.0
    assert over.nominal_price == pytest.approx(740_000 * 1.021 ** 3)


def test_a_house_bought_now_counts_it_too_on_both_lines():
    raw = _tight()
    raw["simulation"] = {"num_sims": 100, "random_seed": 7}
    yes, no = _run(_house_flag(raw, True), mc=True), _run(_house_flag(raw, False), mc=True)
    credit = yes.spec.house.land_transfer_tax.credit
    duty = yes.spec.house.land_transfer_tax.total                        # about $7,860
    assert 5_000 < duty < 8_500
    assert credit == pytest.approx(5_000 + 0.25 * (duty - 5_000))
    assert no.det.house.total_pv - yes.det.house.total_pv == pytest.approx(credit)
    assert (no.mc.house.pvs - yes.mc.house.pvs) == pytest.approx([credit] * 100)


def _real_all_cash(move_out=None):
    """The tight household buying all cash in a real-mode run (a financed
    wait is nominal only): $740,000 today, 3% a year as quoted."""
    raw = _tight()
    house = raw["house"]
    for key in ("mortgage_rate", "mortgage_term_years", "mortgage_insurance", "cash_available"):
        house.pop(key)
        raw["sources"].pop(f"house.{key}", None)
    house.update(all_cash=True, initial_value=740_000, value_growth_rate=0.03)
    raw["sources"]["house.all_cash"] = "user"   # rev-r17 S2: a switch that prints a row is listed
    raw["rent"].update(invested_down_payment=800_000)
    raw["tax"]["renter_capital"]["tfsa"] = 800_000
    raw["economic"] = {"mode": "real", "inflation_rate": 0.021}
    raw["sources"]["economic.inflation_rate"] = "assistant"
    raw["wait"] = {"years": 2, "monthly_saving": 1_000}
    raw["sources"]["wait.monthly_saving"] = "user"   # rev-r16 B2: a figure the table prints is listed
    if move_out is not None:
        raw["rent"].update(monthly_rent=0, move_out_year=move_out, reset_to_monthly_rent=2_000)
        raw["sources"]["rent.move_out_year"] = "user"
        raw["sources"]["rent.reset_to_monthly_rent"] = "user"
    return raw


@pytest.mark.parametrize("move_out", [None, 1])
def test_a_real_mode_all_cash_wait_reads_its_nominal_price(move_out):
    """$740,000 grown 3% a year (quoted) is past $750,000 by year 2 in that
    year's dollars, though the run carries it in today's; the wait gets
    nothing, buying now the full two tiers. Runs at home too (rev-r6)."""
    run = _run(_house_flag(_real_all_cash(move_out), True), mc=True)
    assert run.spec.house.land_transfer_tax.credit_state == "applied"
    record = run.det.wait_central.record
    transfer = record.closing_records[0]
    assert record.purchase_year == 2
    assert transfer.nominal_price == pytest.approx(740_000 * 1.03 ** 2, rel=1e-9)
    assert transfer.credit_state == "taper" and transfer.credit == 0.0


def test_the_tight_example_states_cash_at_closing_and_money_in_the_home_apart():
    """rev-r7 S2 (ruling 2026-12-08): the cash needed at closing is the gross
    financing line, $70,000 ($57,507 down and $12,493 of costs); tied_up is
    the money in the home once Québec's $5,715 credit comes back, $64,285;
    the flow quotes it with that label, never as cash at closing."""
    from hde.connector_work import answer_flow_section
    from hde.run import run_document
    doc = run_document(_tight(), today=TODAY, monte_carlo=False)
    financing = next(l for l in doc["assumptions"]["read_back"]
                     if l.startswith("house financing:"))
    assert financing.startswith("house financing: cash available $70,000 − purchase_costs "
                                "$12,493 (premium tax $2,133 included) = down payment $57,507")
    assert doc["series"]["tied_up"]["cash_year0"] == 70_000 - 5_715
    # the shape rebuild (2026-12-08) dropped tied_up from the answer: the
    # table carries the plans, and no rule calls any figure cash at closing;
    # the friend's voice (2026-12-09) names one thing paid at closing, the
    # premium's tax, which the insurance warning itself says is
    answer = answer_flow_section("The answer")
    assert "tied_up" not in answer and "cash at closing" not in answer
    assert answer.count("closing") == 1 and "its tax paid at closing" in answer
    (insured,) = [w for w in doc["warnings"] if "mortgage-insurance line" in w]
    assert "of provincial tax on the premium paid in cash at closing" in insured


TAPER_WARNING = ("20%-down plan: it buys in year 6 at $816,697; no credit applied in the "
                 "$750k–$1M taper; leans against the 20%-down plan")


@pytest.mark.parametrize("saving, warned", [(1_000, True), (None, False)])
def test_a_20_down_plan_buying_in_the_taper_is_warned(saving, warned):
    """rev-r7 S3: at $680,000 and $1,000 a month the wait buys in year 3
    with its credit, but the 20%-down plan buys in year 6 at $816,697, inside
    the taper, and gets none; a warning says so, so it reaches the user. With
    cost_gap it buys in year 3 at $745,221, credit applied: no warning."""
    over = {"house.initial_value": 680_000}
    if saving is not None:
        over["wait.monthly_saving"] = saving
    run = _run(_house_flag(_tight(**over), True))
    variant = run.det.wait_central.twenty_down[1].closing_records[0]
    assert variant.credit_state == ("taper" if warned else "applied")
    assert (TAPER_WARNING in run.warnings) is warned
    assert not any(w.startswith("20%-down plan:") for w in run.warnings) or warned


def test_no_taper_warning_without_the_flag():
    run = _run(_house_flag(_tight(**{"house.initial_value": 680_000,
                                     "wait.monthly_saving": 1_000}), False))
    assert run.det.wait_central.twenty_down[1].closing_records[0].credit_state is None
    assert not any(w.startswith("20%-down plan:") for w in run.warnings)


def test_the_credit_tiers_run_on_the_purchase_years_duty_in_real_mode_too():
    """rev-r7 L1: a real-mode run carries the duty in today's dollars, but the
    tiers ($5,000, then 25% of $3,500) are purchase-year dollars. Run on the
    real duty they gave more than the $5,875 maximum once converted to the
    purchase year. The tiers now run on the purchase year's duty and the
    credit comes back to today's dollars. At the $5,875 cap real and nominal
    give the same credit in today's dollars (pinned here); below it, any
    gap is the duty's own (real mode indexes the brackets), carried through
    the tiers (the mid-tier test below)."""
    real = _house_flag(_real_all_cash(), True)
    real["house"]["initial_value"] = 700_000
    nominal = copy.deepcopy(real)
    nominal["economic"]["mode"] = "nominal"
    r, n = (_run(raw).det.wait_central.record for raw in (real, nominal))
    k = r.purchase_year
    assert k == n.purchase_year == 2
    cr, cn = r.closing_records[0], n.closing_records[0]
    assert cr.credit_state == cn.credit_state == "applied"
    assert cn.credit == pytest.approx(5_875)                     # the maximum, nominal
    level = 1.021 ** k
    assert cr.credit * level <= 5_875 + 1e-9
    assert cr.credit == pytest.approx(cn.credit / level, rel=1e-12)


def test_a_mid_tier_credit_in_real_mode_is_the_tiers_on_the_purchase_years_duty():
    """At $650,000 ($689,585 in year 2) the duty sits between the tiers in
    both dollars, so running the tiers on today's duty gives another figure:
    the credit is the tiers on the duty times the year's level, divided back."""
    raw = _house_flag(_real_all_cash(), True)
    raw["house"]["initial_value"] = 650_000
    record = _run(raw).det.wait_central.record
    transfer = record.closing_records[0]
    level = 1.021 ** record.purchase_year
    duty = transfer.total
    assert 5_000 < duty < duty * level < 8_500                  # mid-tier either way
    want = (5_000 + 0.25 * (duty * level - 5_000)) / level
    assert transfer.credit == pytest.approx(want, rel=1e-12)
