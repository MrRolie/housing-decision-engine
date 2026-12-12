"""Every option the verdict ranks gets the same read-back: the wait has its
row in the affordability summary (central and Monte Carlo, each path at its
own purchase year), its line in year-1 cash, and its loan under the
qualifying rate; and any option whose housing cost runs past the take-home
pay is warned, with or without a wait."""
from __future__ import annotations

import datetime

import numpy as np
import pytest

from hde.config import load_config_dict
from hde.deterministic import _annual_costs_for_option, compute_deterministic
from hde.monte_carlo import run_monte_carlo
from hde.pv import mortgage_payment
from hde.run import document, run_pipeline
from hde.serialization import affordability_lines, det_to_dict, mc_to_dict, year1_cash_lines
from hde.series import money_left_warnings, wait_costs
from hde.unpriced import UNPRICED_LINE_CAP, qualifying_loads, unpriced_warnings
from tests.test_wait_central import _base

TODAY = datetime.date(2026, 12, 7)
GROSS = {"income": {"annual_income": 120_000}}


def _det(raw):
    spec = load_config_dict(raw)
    return spec, compute_deterministic(spec)


# ---------------------------------------------------------------------------
# The affordability summary
# ---------------------------------------------------------------------------

def test_the_waits_ratios_are_the_renters_then_the_owners_with_its_own_loan():
    spec, det = _det(_base(**GROSS))
    rpt, record = det.income_report, det.wait_central.record
    k = record.purchase_year
    sim, econ = spec.simulation, spec.economic
    rent = _annual_costs_for_option("rent", spec.rent, sim, econ)
    own = _annual_costs_for_option("house", spec.house, sim, econ)
    buy_now_loan = mortgage_payment(spec.house.initial_value - spec.house.down_payment
                                    + spec.house.financed_purchase_costs,
                                    spec.house.mortgage_rate, 25)
    assert rpt.wait_purchase_year == k == 3
    for t in range(k):
        assert rpt.wait_ratios[t] == rent[t] / rpt.annual_incomes[t]
    assert rpt.wait_ratios[k] == pytest.approx(
        (own[k] - buy_now_loan + record.loan_payments[0]) / rpt.annual_incomes[k], rel=1e-12)
    assert record.loan_payments[0] != pytest.approx(buy_now_loan, rel=1e-3)
    assert rpt.years_wait_exceeds == [t + 1 for t, r in enumerate(rpt.wait_ratios)
                                      if r > rpt.threshold]


def test_the_summary_and_the_document_carry_the_wait_row():
    spec, det = _det(_base(**{"income": {"annual_income": 90_000}}))
    rpt = det.income_report
    assert rpt.years_wait_exceeds            # the row has something to say
    line = affordability_lines(rpt)[-1]
    assert line == (f"Wait: max ratio {max(rpt.wait_ratios):.1%}  years exceeding: "
                    f"{rpt.years_wait_exceeds} (renting through year 3, then owning)")
    block = det_to_dict(det)["affordability"]["wait"]
    assert block == {"ratios": rpt.wait_ratios, "years_exceeding": rpt.years_wait_exceeds,
                     "purchase_year": 3}


def test_a_run_with_no_wait_keeps_its_affordability_shape():
    spec, det = _det(_base(**{**GROSS, "wait": None}))
    assert det.income_report.wait_ratios is None
    assert "wait" not in det_to_dict(det)["affordability"]
    assert not any(line.startswith("Wait") for line in affordability_lines(det.income_report))
    mc = run_monte_carlo(spec)
    assert mc.affordability_mc.prob_wait_exceeds is None
    assert "prob_wait_exceeds" not in mc_to_dict(mc)["affordability_mc"]


def _late_and_never():
    """Renting never breaches (24% against 25%); owning breaches every year
    after any purchase. Most paths buy at years 3–9, a few never do."""
    raw = _base(**{"years": 10, "rent.monthly_rent": 1_000, "rent.invested_down_payment": 30_000,
                   "wait.monthly_saving": 700,
                   "income": {"annual_income": 50_000, "affordability_threshold": 0.25}})
    raw["simulation"] = {"num_sims": 300, "random_seed": 7, "value_growth_vol": 0.15}
    return raw


def test_each_future_reads_its_wait_at_its_own_purchase_year():
    spec = load_config_dict(_late_and_never())
    det = compute_deterministic(spec)
    assert max(det.income_report.rent_ratios) < 0.25 < min(det.income_report.wait_ratios[3:])
    mc = run_monte_carlo(spec)
    k = mc.wait_paths.purchase_year
    never = k == -1
    assert never.any() and (k > 3).any()
    assert mc.affordability_mc.prob_rent_exceeds == 0.0
    # a path breaches only once it owns, at its own k+1; a path that never
    # buys is the renter throughout
    assert mc.affordability_mc.prob_wait_exceeds == pytest.approx(
        float(np.mean((k >= 1) & (k < 10))), abs=1e-15)
    assert mc_to_dict(mc)["affordability_mc"]["prob_wait_exceeds"] == \
        mc.affordability_mc.prob_wait_exceeds


def test_the_text_report_prints_the_waits_monte_carlo_row():
    from hde.reporting import format_text_report
    result = run_pipeline(_late_and_never(), today=TODAY, monte_carlo=True)
    spec = result.spec
    text = format_text_report(result.det, result.mc, spec.simulation, spec.economic, spec)
    assert (f"P(wait exceeds threshold): {result.mc.affordability_mc.prob_wait_exceeds:.1%}"
            in text)


# ---------------------------------------------------------------------------
# Year-1 cash
# ---------------------------------------------------------------------------

def test_the_waits_year_one_cash_is_the_renters_plus_the_saving_named_apart():
    spec, det = _det(_base(**{"wait.monthly_saving": 700}))
    assert det.wait.cash_year1 == det.rent.cash_year1 + 8_400
    line = year1_cash_lines(det, spec.economic)[-1]
    assert line == (f"Wait: ${det.wait.cash_year1:>10,.0f}/yr "
                    f"(${det.wait.cash_year1 / 12:,.0f}/mo) — renting's "
                    f"${det.rent.cash_year1:,.0f} plus the $8,400 saved toward the year-3 "
                    f"purchase, which stays the household's own money")
    assert det_to_dict(det)["wait"]["cash_year1"] == det.wait.cash_year1


def test_no_wait_no_wait_cash_line():
    spec, det = _det(_base(**{"wait": None}))
    assert not any(line.startswith("Wait") for line in year1_cash_lines(det, spec.economic))


# ---------------------------------------------------------------------------
# The qualifying rate on the wait's loan
# ---------------------------------------------------------------------------

def test_the_waits_loan_is_tested_at_its_own_purchase():
    raw = _base(**GROSS)
    spec, det = _det(raw)
    record = det.wait_central.record
    k = record.purchase_year
    [load] = [l for l in qualifying_loads(spec, det, raw) if l.option == "wait"]
    # house's rate path, no ladder: today's 5% quote; the rule adds 2 points
    assert (load.contract_quoted, load.qualifying_quoted) == (0.05, pytest.approx(0.07))
    costs = wait_costs(spec, record)
    incomes = det.income_report.annual_incomes
    assert load.own_ratio_year1 == det.income_report.wait_ratios[k]
    stressed = mortgage_payment(record.loan, 0.07, 25)
    assert load.qualifying_ratio_year1 == pytest.approx(
        (costs[k] - record.loan_payments[0] + stressed) / incomes[k], rel=1e-9)
    assert load.insured is True and load.purchase_year == k


def test_the_waits_line_names_its_year_its_rate_and_todays_rule():
    raw = _base(**GROSS)
    spec, det = _det(raw)
    [line] = [w for w in unpriced_warnings(spec, det, raw) if w.startswith("wait:")]
    [load] = [l for l in qualifying_loads(spec, det, raw) if l.option == "wait"]
    own, loaded = (round(100 * load.own_ratio_year1, 1),
                   round(100 * load.qualifying_ratio_year1, 1))
    assert line.startswith(
        f"wait: unpriced — at the minimum qualifying rate a lender would test the wait's loan "
        f"at, opened at the year-3 purchase (7.00% effective annual, as typed, against the 5.00% "
        f"that house's "
        f"rate path holds in "
        f"year 4), year-4 housing cost runs {loaded:.1f}% of income against this run's own "
        f"{own:.1f}% — {loaded - own:.1f} points the run does not show, toward waiting. "
        f"That loan would be insured, so the rate is the federal government's, not OSFI's "
        f"as the rule stands today; the engine does not forecast the rule in year 3 "
        f"[qualifying_rate.buffer, qualifying_rate.floor]. Both ratios")
    assert "your contract" not in line and "year-0" not in line and "year-1 housing" not in line


def test_a_stated_wait_rate_is_the_contract_named():
    raw = _base(**{**GROSS, "wait.mortgage_rate": 0.045})
    spec, det = _det(raw)
    [load] = [l for l in qualifying_loads(spec, det, raw) if l.option == "wait"]
    assert load.contract_quoted == 0.045 and load.qualifying_quoted == pytest.approx(0.065)
    assert load.contract_source == "wait.mortgage_rate, as stated"


def test_the_waits_renewal_is_named_at_its_own_year():
    raw = _base(**{**GROSS, "years": 12, "house.mortgage_renewal_years": 5,
                   "house.mortgage_renewal_rates": [0.05]})
    spec, det = _det(raw)
    k = det.wait_central.record.purchase_year
    [load] = [l for l in qualifying_loads(spec, det, raw) if l.option == "wait"]
    assert load.first_renewal_year == k + 6
    [line] = [w for w in unpriced_warnings(spec, det, raw) if w.startswith("wait:")]
    assert f"The figure tests the year-{k} purchase, not the renewal this run prices at year " \
           f"{k + 6}:" in line


def test_no_wait_line_without_a_loan_or_an_income():
    cash = _base(**{**GROSS, "house.all_cash": True, "house.down_payment": None,
                    "house.mortgage_rate": None, "house.mortgage_term_years": None,
                    "house.mortgage_rate_compounding": None, "house.mortgage_insurance": None,
                    "rent.invested_down_payment": 900_000})
    spec, det = _det(cash)
    assert not [l for l in qualifying_loads(spec, det, cash) if l.option == "wait"]
    bare = _base()
    spec, det = _det(bare)
    assert qualifying_loads(spec, det, bare) == []


def test_the_cap_holds_both_owned_loans_and_the_waits():
    raw = _base(**{**GROSS, "wait.option": "house",
                   "condo": {"initial_value": 400_000, "monthly_fee": 400,
                             "down_payment": 80_000, "mortgage_rate": 0.05,
                             "mortgage_term_years": 25}})
    spec, det = _det(raw)
    loads = qualifying_loads(spec, det, raw)
    assert sorted(l.option for l in loads) == ["condo", "house", "wait"]
    assert len(loads) == UNPRICED_LINE_CAP == 3


# ---------------------------------------------------------------------------
# Money left below zero, every option (ruled 2026-12-07)
# ---------------------------------------------------------------------------

def _shortfall(spec, name, year):
    """By hand: the option's monthly cost less the take-home, in today's
    dollars. The configs type a 0% pay growth in nominal mode, so the
    take-home stays flat in the run's dollars."""
    sim, econ = spec.simulation, spec.economic
    cost = _annual_costs_for_option(name, getattr(spec, name), sim, econ)[year - 1]
    return round((cost / 12 - spec.income.monthly_take_home) / 1.02 ** (year - 1))


def test_every_option_short_of_take_home_is_warned_without_a_wait():
    condo = {"initial_value": 400_000, "monthly_fee": 400, "down_payment": 80_000,
             "mortgage_rate": 0.05, "mortgage_term_years": 25}
    raw = _base(**{"wait": None, "condo": condo,
                   "income": {"monthly_take_home": 1_500, "income_growth_rate": 0.0}})
    result = run_pipeline(raw, today=TODAY, monte_carlo=False)
    spec = result.spec
    lines = [w for w in result.warnings if w.startswith("money left:")]
    assert lines == [
        f"money left: {name} housing cost exceeds take-home pay by "
        f"${_shortfall(spec, name, 1):,} a month in year 1 (today's dollars)"
        for name in ("condo", "house", "rent")]
    assert "money left: rent housing cost exceeds take-home pay by $500 " in lines[2]
    assert f"[warning] {lines[0]}" in result.read_back
    assert lines[0] in document(result)["warnings"]


def test_each_option_is_warned_at_its_own_first_short_year():
    # $2,500 a month, flat in the run's dollars. Owning runs short from year 1;
    # the rent, rising 3% a year, first passes it in year 9, by
    # (2,000 × 1.03⁸ − 2,500) / 1.02⁸ = $29 in today's dollars; the wait, from
    # the year after its purchase.
    raw = _base(**{"income": {"monthly_take_home": 2_500, "income_growth_rate": 0.0}})
    result = run_pipeline(raw, today=TODAY, monte_carlo=False)
    lines = [w for w in result.warnings if w.startswith("money left:")]
    assert [l.split(" housing")[0] for l in lines] == [
        "money left: house", "money left: rent", "money left: wait"]
    assert lines[1] == ("money left: rent housing cost exceeds take-home pay by $29 a month "
                        "in year 9 (today's dollars)")
    assert round((2_000 * 1.03 ** 8 - 2_500) / 1.02 ** 8) == 29
    k = result.det.wait_central.record.purchase_year
    costs = wait_costs(result.spec, result.det.wait_central.record)
    short = round((costs[k] / 12 - 2_500) / 1.02 ** k)
    assert lines[2] == (f"money left: wait housing cost exceeds take-home pay by ${short:,} a "
                        f"month in year {k + 1} (today's dollars) — owning, after the "
                        f"year-{k} purchase")


def test_no_take_home_no_money_left_warning():
    spec, det = _det(_base(**GROSS))
    assert money_left_warnings(spec, det) == []


# ---------------------------------------------------------------------------
# The sweep and threshold surfaces read the same row
# ---------------------------------------------------------------------------

def test_a_sweep_states_the_waits_affordability_once_or_at_each_point():
    from hde.sweep import parse_sweep, run_sweep, sweep_lines
    raw = _base(**{"income": {"annual_income": 90_000}})
    spec, det = _det(raw)
    wait = (f"wait max {max(det.income_report.wait_ratios):.1%} breaches years "
            f"{det.income_report.years_wait_exceeds}")
    # the discount rate moves no cost: the wait's row holds at every point
    head = sweep_lines(run_sweep(raw, *parse_sweep("discount_rate=0.03,0.04")))[0]
    assert f"; {wait} at every point" in head
    # the price moves it: each point states its own
    rows = sweep_lines(run_sweep(raw, *parse_sweep("house.initial_value=480000,520000")))
    assert "wait max" not in rows[0]
    assert all("; wait max " in row for row in rows[1:3])


def test_a_thresholds_affordability_names_the_wait():
    """Beside a wait the threshold is where the cheapest of every option
    changes (round-2 trials 2026-12-07); what each point that sentence quotes
    costs against income is priced there, the wait included, and printed by
    both doors: the text block and the read-back."""
    from hde import break_even as be
    from hde.sweep import affordability_of
    raw = _base(**{"income": {"annual_income": 90_000}})
    key = "house.value_growth_rate"
    result = be.solve_break_even(raw, key, 0.0, 0.06)
    changes = result["cheapest_changes"]
    # trial 15 A K3: the sentence is the lead's, and each point it prices is
    # one it says (`lead_points`), the wait's ratios included
    points = changes["lead_points"]
    assert points, changes["sentence"]
    lines = be._affordability_lines(key, changes)
    assert lines[0].startswith("affordability at the nearest change each way (highest"), lines
    assert any("wait " in line and "yr(s) over" in line for line in lines[1:]), lines
    labels = [line.split(":")[0].strip() for line in lines[1:]]
    for point, per in zip(points, changes["affordability"]["sides"]):
        assert point["label"] in labels or "every quoted point" in " ".join(lines), (point, labels)
        fresh = affordability_of(compute_deterministic(be.load_at(raw, key, point["value"])))
        assert per["wait"]["max_ratio"] == pytest.approx(fresh["wait"]["max_ratio"])
    first = points[0]
    fresh = affordability_of(compute_deterministic(be.load_at(raw, key, first["value"])))
    (first_line,) = [l for l in lines if l.strip().startswith(f"{first['label']}:")]
    assert f"wait {fresh['wait']['max_ratio']:.1%} " in first_line, (first_line, fresh["wait"])
    text = be.format_break_even(result).splitlines()
    assert all(f"  {line}" in text for line in lines), (lines, text)
    (base_line,) = [l for l in be.read_back_block(result) if l.startswith(f"break-even {key}: ")]
    assert f"; affordability {first['label']}: " in base_line and "wait " in base_line, base_line
    # Each `across` row carries its own flips' figures on its one line; the
    # row re-solving the base config still collapses to `(= base)`.
    result["across"] = [be.solve_break_even_across(raw, key, 0.0, 0.06, "wait.years", [1, 3])]
    read_back = be.read_back_block(result)
    (row1,) = [l for l in read_back if l.startswith(f"break-even {key} at wait.years=1: ")]
    assert "affordability at the flip " in row1 and "wait " in row1, row1
    assert f"break-even {key} at wait.years=3: (= base)" in read_back, read_back
    (text_row1,) = [l for l in be.format_break_even(result).splitlines()
                    if l.strip().startswith("wait.years=1: ")]
    assert "at the flip " in text_row1 and "wait " in text_row1, text_row1


def test_a_stressed_run_that_buys_in_another_year_prints_no_wait_line(monkeypatch):
    """Two purchases in different years are not one test. No stressed rate
    moves k today (the pile's target holds no rate), so the move is forced."""
    import dataclasses

    from hde import deterministic
    raw = _base(**GROSS)
    spec, det = _det(raw)
    real = deterministic.compute_deterministic

    def later(spec, **kw):
        out = real(spec, **kw)
        moved = dataclasses.replace(out.wait_central.record, purchase_year=4)
        out.wait_central = dataclasses.replace(out.wait_central, record=moved)
        return out

    monkeypatch.setattr(deterministic, "compute_deterministic", later)
    assert [l.option for l in qualifying_loads(spec, det, raw)] == ["house"]


def test_without_a_stated_rate_the_contract_is_the_rung_in_force_at_the_purchase():
    # Renewing every 2 years: year 4 sits on the second rung, 6%.
    raw = _base(**{**GROSS, "house.mortgage_renewal_years": 2,
                   "house.mortgage_renewal_rates": [0.06]})
    spec, det = _det(raw)
    assert det.wait_central.record.opening_rate == pytest.approx(0.06)
    [load] = [l for l in qualifying_loads(spec, det, raw) if l.option == "wait"]
    assert (load.contract_quoted, load.qualifying_quoted) == (0.06, pytest.approx(0.08))
    assert load.contract_source == "that house's rate path holds in year 4"


# ---------------------------------------------------------------------------
# Review of 27aac43..0df00c5: the wait's row beside its breach, the qualifying
# line's years, and the loan payment read in the right year
# ---------------------------------------------------------------------------

LADDER = {"house.mortgage_renewal_years": 5, "house.mortgage_renewal_rates": [0.06, 0.04]}


def _read_back(raw):
    return run_pipeline(raw, today=TODAY, monte_carlo=False)


def test_a_breaching_waits_row_is_left_to_its_warning_and_a_clear_one_stays():
    """One fact once: the wait's affordability row goes when its breach is a
    warning above it, as every other option's does, and stays otherwise."""
    breach = _read_back(_base(**{"income": {"annual_income": 90_000}}))
    assert any(w.startswith("affordability: wait housing cost exceeds") for w in breach.warnings)
    assert not any("max ratio" in line and "then owning" in line for line in breach.read_back)
    clear = _read_back(_base(**{"income": {"annual_income": 400_000}}))
    assert not any(w.startswith("affordability: wait") for w in clear.warnings)
    (row,) = [line for line in clear.read_back if "then owning" in line]
    assert row.startswith("Wait: max ratio ") and row.endswith(
        "(renting through year 3, then owning)")


def test_the_waits_qualifying_line_names_the_purchase_and_the_rate_path_year():
    result = _read_back(_base(**{"income": {"annual_income": 90_000}}))
    (line,) = [w for w in result.warnings if w.startswith("wait: unpriced")]
    assert "loan at, opened at the year-3 purchase (" in line
    assert "against the 5.00% that house's rate path holds in year 4)" in line
    assert "opened in year" not in line


def test_the_waits_ratios_read_each_years_own_loan_payment_across_a_renewal():
    """Renewing every 5 years at 6% then 4%: the year-3 loan's payment steps
    at its own renewal in year 9, so year 8 still pays the opening payment."""
    spec, det = _det(_base(**{"income": {"annual_income": 90_000}, **LADDER}))
    rpt, record = det.income_report, det.wait_central.record
    k = record.purchase_year
    assert k == 3 and record.loan_payments[4] != record.loan_payments[5]
    # year 8 (index 7) pays the opening payment, year 9 the renewed one
    assert rpt.wait_ratios[7] == pytest.approx(0.4215, abs=5e-5)
    assert rpt.wait_ratios[8] == pytest.approx(0.4388, abs=5e-5)


def test_a_purchase_on_a_renewal_year_is_tested_at_the_next_terms_rate():
    """Wait 5 years, renewing every 5: the loan opens in year 6, where the
    ladder's second rate (6%) is in force, so the test rate is 8%."""
    result = _read_back(_base(**{"income": {"annual_income": 90_000}, "wait.years": 5,
                                 **LADDER}))
    (line,) = [w for w in result.warnings if w.startswith("wait: unpriced")]
    # rev-r9 S2: this config types its rates effective annual
    assert ("(8.00% effective annual, as typed, against the 6.00% that house's rate path holds "
            "in year 6)") in line
    assert "runs 58.0% of income" in line
