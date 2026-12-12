"""Rent now, buy later through the run: every warning the wait raises and
every read-back line it carries reaches the run's output — the warnings
channel (and `on_warning`), both read-back blocks and the document."""
from __future__ import annotations

import datetime

import pytest

from hde.deterministic import _annual_costs_for_option
from hde.run import document, run_pipeline
from tests.test_wait_central import H, TAXED, _base
from tests.test_wait_mc import _uncertain

TODAY = datetime.date(2026, 12, 6)
RICH = {"rent.invested_down_payment": 900_000}


def _run(raw, monte_carlo=False):
    heard = []
    result = run_pipeline(raw, today=TODAY, monte_carlo=monte_carlo, on_warning=heard.append)
    assert heard == result.warnings
    return result


def _reaches_every_channel(result, warning):
    assert warning in result.warnings
    assert f"[warning] {warning}" in result.read_back
    assert f"[warning] {warning}" in result.read_back_short
    assert warning in document(result)["warnings"]


def _wait_lines(result):
    return [w for w in result.warnings if w.startswith("wait:")]


# ---------------------------------------------------------------------------
# The warnings
# ---------------------------------------------------------------------------

def test_the_rate_warning_reaches_every_channel():
    result = _run(_base(**RICH))
    (rate,) = result.det.wait_central.warnings
    assert "today's quote" in rate
    _reaches_every_channel(result, rate)


def test_paths_that_never_buy_are_warned_from_the_monte_carlo():
    raw = _uncertain(**{"rent.invested_down_payment": 20_000, "wait.monthly_saving": 600,
                        "simulation": {"value_growth_vol": 0.2, "num_sims": 300}})
    result = _run(raw, monte_carlo=True)
    share = result.mc.wait_paths.prob_never
    assert share > 0
    (never,) = [w for w in _wait_lines(result) if "never covers" in w]
    assert f"{share:.1%}" in never
    _reaches_every_channel(result, never)
    # the central line alone has no futures to count
    assert not any("never covers" in w for w in _wait_lines(_run(raw)))


def test_a_saving_beyond_the_room_is_warned():
    raw = _base(**{"wait.monthly_saving": 5_000, "income": {"monthly_take_home": 4_000}})
    (beyond,) = [w for w in _wait_lines(_run(raw)) if "planned saving" in w]
    assert "$5,000 a month is more than the $2,000 a month left after renting in year 1" in beyond
    roomy = _base(**{"wait.monthly_saving": 5_000, "income": {"monthly_take_home": 9_000}})
    assert not any("planned saving" in w for w in _wait_lines(_run(roomy)))


def test_the_waits_affordability_breach_is_the_renters_ratio_then_the_owners():
    """A gross where renting stays just under the threshold (30% against 32%)
    and owning goes over it: the wait breaches exactly in the years after its
    purchase."""
    result = _run(_base(**{"income": {"annual_income": 80_000}}))
    k = result.det.wait_central.record.purchase_year
    rpt = result.det.income_report
    assert rpt.years_rent_exceeds == [] and max(rpt.rent_ratios) > 0.295
    (breach,) = [w for w in result.warnings
                 if w.startswith("affordability: wait housing cost exceeds")]
    assert f"in years {list(range(k + 1, H + 1))} " in breach
    assert f"through the purchase in year {k}" in breach
    _reaches_every_channel(result, breach)


def test_the_waits_ratio_before_the_purchase_is_the_renters():
    """Below a gross where renting breaches every year: the wait breaches in
    every year too, through k on the renter's own ratio."""
    result = _run(_base(**{"income": {"annual_income": 60_000}}))
    rpt = result.det.income_report
    (breach,) = [w for w in result.warnings
                 if w.startswith("affordability: wait housing cost exceeds")]
    assert f"in years {list(range(1, H + 1))} " in breach
    rent_costs = _annual_costs_for_option("rent", result.spec.rent, result.spec.simulation,
                                          result.spec.economic)
    assert rpt.rent_ratios[0] == pytest.approx(rent_costs[0] / rpt.annual_incomes[0])


def test_no_gross_no_breach_for_the_wait():
    result = _run(_base(**{"income": {"monthly_take_home": 3_000}}))
    assert not any(w.startswith("affordability:") for w in result.warnings)


def test_a_run_with_no_wait_warns_as_before():
    raw = _base(**{"wait": None, "income": {"annual_income": 100_000}})
    result = _run(raw)
    assert not any(w.startswith("wait") or "affordability: wait" in w for w in result.warnings)
    assert not any(line.startswith("wait ") for line in result.read_back)


# ---------------------------------------------------------------------------
# The read-back lines
# ---------------------------------------------------------------------------

def _line(result, start):
    lines = [l for l in result.read_back if l.startswith(start)]
    assert len(lines) == 1, result.read_back
    return lines[0]


def test_the_waits_lines_ride_the_full_block_in_their_place():
    result = _run(_base(**TAXED))
    lines = list(result.det.wait_central.read_back)
    assert len(lines) >= 5
    at = result.read_back.index(lines[0])
    assert result.read_back[at:at + len(lines)] == lines
    other = [i for i, l in enumerate(result.read_back) if " other costs:" in l]
    assert other and max(other) < at
    # the short block counts and names what it leaves out
    assert "wait" in result.read_back_short[-1]
    assert document(result)["assumptions"]["read_back"] == result.read_back


def test_the_cost_gap_line_names_the_years_owning_costs_more():
    result = _run(_base(**RICH))
    spec, k = result.spec, result.det.wait_central.record.purchase_year
    own = _annual_costs_for_option("house", spec.house, spec.simulation, spec.economic)
    rent = _annual_costs_for_option("rent", spec.rent, spec.simulation, spec.economic)
    dearer = [t for t in range(1, k + 1) if own[t - 1] > rent[t - 1]]
    assert dearer == [1, 2, 3]
    assert _line(result, "wait saving:").endswith(
        "(cost_gap) — owning costs more in years 1–3, so there what is left after rent and "
        "the saving is what buying now leaves")


def test_a_cost_gap_of_nothing_says_the_saving_is_zero():
    result = _run(_base(**{"rent.monthly_rent": 4_000, **RICH}))
    assert _line(result, "wait saving:").endswith(
        "— owning costs no more than renting in years 1–3, so the saving is $0")


def test_a_typed_saving_names_no_years():
    result = _run(_base(**{"wait.monthly_saving": 600, **RICH}))
    assert "owning costs" not in _line(result, "wait saving:")


def test_the_purchase_line_names_k_and_the_shortfall_at_n():
    on_time = _run(_base(**RICH))
    assert _line(on_time, "wait purchase:").startswith("wait purchase: year 3, as planned")
    late = _run(_base(**{"wait.monthly_saving": 200, "rent.invested_down_payment": 30_000}))
    record = late.det.wait_central.record
    at_n = record.build[3]
    assert record.purchase_year == 8
    assert _line(late, "wait purchase:") == (
        f"wait purchase: year 8, not year 3 — at year 3 the pile is ${at_n.pile:,.0f} against "
        f"a target of ${at_n.target:,.0f}, short by ${at_n.target - at_n.pile:,.0f} "
        f"(dollars of year 3)")


def test_an_all_cash_purchase_covers_the_price():
    raw = _base(**{"house.all_cash": True, "house.down_payment": None,
                   "house.mortgage_rate": None, "house.mortgage_term_years": None,
                   "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None,
                   "economic.mode": "real", **RICH})
    line = _line(_run(raw), "wait purchase:")
    assert "covers the price, the buffer" in line and "share" not in line
    assert "(today's dollars)" not in line


def test_frozen_brackets_are_named_in_nominal_mode_only():
    raw = _base(**{"house.land_transfer_tax": "auto", **RICH})
    result = _run(raw)
    record = result.det.wait_central.record
    tax = record.closing_records[0].total
    assert tax > 0
    assert _line(result, "wait transfer tax:") == (
        f"wait transfer tax: ${tax:,.0f} on the year-3 price of ${record.price:,.0f}, by "
        f"today's brackets — the engine does not index them to inflation, which raises the "
        f"tax as prices rise and biases against waiting")
    # no schedule: nothing to name
    assert not any(l.startswith("wait transfer tax:") for l in _run(_base(**RICH)).read_back)
    # real mode prices today's brackets on a real price: nothing frozen
    real = _base(**{"house.land_transfer_tax": "auto", "economic.mode": "real",
                    "house.all_cash": True, "house.down_payment": None,
                    "house.mortgage_rate": None, "house.mortgage_term_years": None,
                    "house.mortgage_insurance": None, "house.mortgage_rate_compounding": None,
                    **RICH})
    assert not any(l.startswith("wait transfer tax:") for l in _run(real).read_back)


def test_the_fhsa_wait_years_are_named():
    # judge round 6 (6b), rev-r9 S1: a stated $0 is said as stated; with
    # none stated the line says how to price the refunds (tests/test_wait_fhsa.py)
    assert TAXED["tax"]["fhsa"]["annual_contribution"] == 0
    assert _line(_run(_base(**TAXED)), "wait FHSA:") == (
        "wait FHSA: the yearly FHSA contribution is stated as $0, so nothing goes into the FHSA "
        "while waiting and no refund is counted")
    for raw in (_base(**RICH),
                _base(**{"tax": {"marginal_rate": 0.4, "renter_capital": {"tfsa": 900_000}},
                         **RICH})):
        assert not any(l.startswith("wait FHSA:") for l in _run(raw).read_back)


# ---------------------------------------------------------------------------
# The doors print the series with each array of numbers on one line
# ---------------------------------------------------------------------------

def test_the_cli_prints_the_series_one_array_to_a_line(tmp_path, capsys, monkeypatch):
    import json
    import sys
    import yaml
    from hde.cli import main
    from hde.run import dumps, run_document
    raw = _base(**{"income": {"monthly_take_home": 6_000}, **RICH})
    config = tmp_path / "wait.yaml"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", "--json"])
    assert main() == 0
    out = capsys.readouterr().out
    doc = json.loads(out)
    years = doc["series"]["money_left"]["years"]
    assert years == list(range(1, H + 1))
    assert f'"years": {json.dumps(years)}' in out
    # every surface prints through the one dump function
    import hde.cli as cli_mod
    expected = run_document(yaml.safe_load(config.read_text(encoding="utf-8")),
                            today=cli_mod.datetime.date.today(), monte_carlo=False)
    assert out == dumps(expected) + "\n"


def test_the_one_dump_reads_back_as_json_reads_it():
    """Tuples, non-string keys and floats go through JSON's own forms first:
    a tuple of numbers is an array on one line, an integer key a string."""
    import json
    from hde.run import dumps
    node = {"a": (1, 2.5, None), 3: {"b": [("x", 1)]}, "f": 1e-7}
    assert json.loads(dumps(node)) == json.loads(json.dumps(node))
    assert '"a": [1, 2.5, null]' in dumps(node)


# ---------------------------------------------------------------------------
# The text report prints the option the verdict ranks
# ---------------------------------------------------------------------------

def test_the_text_report_prints_the_waits_figures():
    from hde.reporting import format_text_report
    raw = _uncertain(**{"rent.invested_down_payment": 900_000})
    result = _run(raw, monte_carlo=True)
    spec, det, mc = result.spec, result.det, result.mc
    text = format_text_report(det, mc, spec.simulation, spec.economic, spec=spec)
    from hde.money import money
    assert f"Wait   total PV:  {money(det.wait.total_pv):>13}" in text
    for key, value in det.wait.breakdown.items():
        assert f"  {key}: {money(value):>13}" in text
    s = mc.wait.summary
    from hde.money import money
    assert f"  Wait: mean {money(s.mean)}  p5 {money(s.p5)}" in text
    assert s.p5 < 0 and "p5 -$" in text           # rev-r11 S1: never "$-514,058"
    assert f"  P(wait cheapest): {mc.prob_wait_cheapest:.1%}" in text
    plain = _run(_base(**{"wait": None, **RICH}))
    assert "Wait" not in format_text_report(plain.det, None, plain.spec.simulation,
                                            plain.spec.economic, spec=plain.spec)
