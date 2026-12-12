"""rev-r11's should-fix lines: S1 (the 20%-down line where the minimum is
already 20%; "-$368", never "$-368"), S3 (plain leaf words), L1 (the
down-payment lines under Monte Carlo), L3 (the typed-effective floor and the
"no appreciation" label)."""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde.money import money
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _tight(**house):
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    raw["house"].update(house)
    return raw


def _ranking(raw, **kw):
    kw.setdefault("monte_carlo", False)
    return run_document(copy.deepcopy(raw), today=TODAY, **kw)["ranking"]


@pytest.mark.parametrize("value, places, text", [
    (-368.2, 0, "-$368"), (368.2, 0, "$368"), (-0.2, 0, "$0"), (-0.004, 2, "$0.00"),
    (-1234.5, 2, "-$1,234.50"), (1234, None, "$1,234"), (-1234, None, "-$1,234"),
])
def test_a_negative_figure_puts_its_sign_before_the_dollar(value, places, text):
    assert money(value, places) == text


# The dollar figures still formatted in place: each one never negative (a
# spread, a threshold, a budget, a standard error, a year's cash outlay, a
# saving the loader refuses below 0) or signed by its own helper
# (`signed_dollars` builds "-$" itself).
_UNSIGNED = ("${text", "${ceiled_figure(", "${floored_figure(", "${_ceiled_threshold(",
             "${_dollars(plan.monthly_saving)", "${level.se:", "${r.cash_year1:",
             "${det.wait.cash_year1:")


def test_every_dollar_figure_goes_through_money():
    """Every `${x:,…}` in the engine's f-strings printed "$-368" for a
    negative x, and every `${x:>12,.0f}` "$    -303,797" in the text
    report's tables; they all go through `money` now, but for the figures
    named in `_UNSIGNED`."""
    pattern = re.compile(r"\$\{[^{}]*")
    offenders = [f"{path.name}:{i}: {m.group(0)}"
                 for path in sorted((REPO / "src" / "hde").glob("*.py")) if path.name != "money.py"
                 for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
                 for m in pattern.finditer(line)
                 if not m.group(0).startswith(_UNSIGNED)]
    assert offenders == []


def test_the_text_report_puts_a_negative_present_value_after_its_sign():
    from hde.reporting import format_text_report
    from hde.run import run_pipeline
    result = run_pipeline(_tight(), today=TODAY, monte_carlo=False)
    text = format_text_report(result.det, None, result.spec.simulation, result.spec.economic,
                              spec=result.spec)
    assert re.search(r"terminal_equity_pv: +-\$[\d,]+$", text, re.M), text
    assert not re.search(r"\$ *-\d", text)


def test_no_twenty_down_line_where_the_minimum_already_puts_the_wait_at_twenty():
    """At $1.45 million with $170,000, the year-3 price passes $1.5 million,
    where Canada's minimum is 20%: the wait already puts 20% down, and the
    20%-down line repeated it ("Buy after year 3 with 20% down instead")."""
    raw = _tight(initial_value=1_450_000, cash_available=170_000)
    raw["house"]["other_recurring_costs"] = []
    raw["rent"]["invested_down_payment"] = 170_000
    raw["tax"]["renter_capital"]["tfsa"] = 170_000
    ranking = _ranking(raw)
    assert "20.00% down, Canada's minimum" in ranking["wait_down_line"]
    assert ranking.get("twenty_down_line") is None


def test_the_twenty_down_line_stays_where_the_wait_puts_less_than_twenty():
    assert _ranking(_tight())["twenty_down_line"] is not None


# --- S3: plain words for every key a break-even or sweep accepts -------------

@pytest.mark.parametrize("key, words", [
    ("wait.years", "how long you wait"),
    ("house.mortgage_term_years", "the house's amortization"),
    ("condo.mortgage_renewal_years", "the condo's term to each renewal"),
    ("house.financed_purchase_costs", "the house's financed closing costs"),
    ("condo.reserve_initial_balance", "the condo's reserve-fund balance today"),
    ("condo.reserve_contribution_rate", "the condo's share of fees set aside"),
    ("income.monthly_take_home", "the take-home pay"),
    ("rent.move_out_year", "the year you move out"),
    ("simulation.num_sims", "the number of simulated paths"),
    ("tax.hbp_withdrawal", "the Home Buyers' Plan withdrawal"),
    ("tax.fhsa", "the FHSA"),
    ("tax.marginal_rate", "the marginal tax rate"),
    ("tax.retirement_marginal_rate", "the tax rate in retirement"),
    ("economic.inflation_rate", "the inflation rate"),
    ("years", "how many years you compare"),
    ("wait.buffer", "the cash kept back when buying later"),
    ("wait.monthly_saving", "what you save while you wait"),
    ("simulation.rent_escalation_vol", "the volatility of rent escalation"),
])
def test_each_key_reads_in_plain_words(key, words):
    from hde.sweep import _plain_key
    assert _plain_key(key) == words


def test_no_leaf_word_is_a_bare_identifier():
    """Every key with a default break-even bracket, and every whole-number
    key, reads without an underscore or a bare schema leaf ("num sims",
    "mortgage term years", "the wait's horizon")."""
    from hde.break_even import _MONEY_KEYS, RATE_BRACKETS
    from hde.input_schema import input_schema
    from hde.sweep import INT_KEYS, _plain_key

    def leaves(node, path):
        for name, child in node.items():
            if isinstance(child, dict) and ("note" in child or "required" in child):
                yield ".".join(path + [name])
            if isinstance(child, dict):
                yield from leaves(child, path + [name])

    keys = {k.replace("top_level.", "") for k in leaves(input_schema(), [])}
    keys = sorted(k for k in keys if k.rsplit(".", 1)[-1] in RATE_BRACKETS
                  or k.rsplit(".", 1)[-1] in _MONEY_KEYS or k in INT_KEYS)
    stale = [(k, _plain_key(k)) for k in keys
             if "_" in _plain_key(k) or _plain_key(k).endswith(("years", "sims", "horizon"))]
    assert stale == []


def test_a_sweep_flip_on_how_long_you_wait_reads_as_waiting():
    """No example flips on wait.years; the sentence is read off a flip as the
    sweep records one."""
    from hde.sweep import lead_changes
    rows = [{"value": 2, "totals": {"house": 100.0, "wait": 120.0}},
            {"value": 4, "totals": {"house": 120.0, "wait": 100.0}}]
    names = {4: {"house": "buying now", "wait": "saving then buying"}}
    (change,) = lead_changes(_tight(), "wait.years", rows, names)
    assert change["plain"] == ("If you wait 4 years rather than 2 years (you said 3 years): "
                               "saving then buying is clearly the cheapest."), change


# --- L1: the wait's down-payment line under Monte Carlo ---------------------

def _min_binding():
    raw = _tight(initial_value=480_000, cash_available=34_300)
    raw["rent"]["invested_down_payment"] = 34_300
    raw["tax"]["renter_capital"]["tfsa"] = 34_300
    return raw


def test_under_monte_carlo_the_down_line_says_it_is_the_best_guess_price():
    raw = _min_binding()
    raw.setdefault("simulation", {}).update(num_sims=200, random_seed=3)
    line = _ranking(raw, monte_carlo=True)["wait_down_line"]
    assert line.startswith("On the best-guess price, saving then buying puts "), line


def test_without_monte_carlo_the_down_line_is_unchanged():
    line = _ranking(_min_binding())["wait_down_line"]
    assert line.startswith('Saving then buying puts '), line


# --- L3: the floor's form, and "no appreciation" in a nominal run -----------

def _effective(rate):
    raw = _tight(mortgage_rate=rate, mortgage_rate_compounding="effective_annual")
    raw["sources"]["house.mortgage_rate_compounding"] = "user"
    return raw


def _stress(raw):
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    return next(w for w in doc["warnings"] if w.startswith("house: unpriced"))


def test_a_floor_under_an_effective_rate_says_it_is_the_floor():
    """On a 3.00% effective contract the test is the 5.25% floor. OSFI's floor
    is a contract rate, and a Canadian fixed contract is quoted semi-annual,
    so on the effective axis it is (1 + 0.0525/2)^2 - 1 = 5.32% (the lead's
    ruling, 2026-12-09); it printed "5.25% effective annual, as typed", then
    "the 5.25% floor, taken as effective annual"."""
    warning = _stress(_effective(0.03))
    assert "(the 5.25% floor (5.32% effective annual), against your contract 3.00%)" \
        in warning, warning


def test_the_lender_line_on_an_effective_floor_says_it_is_the_floor():
    doc = run_document(copy.deepcopy(_effective(0.03)), today=TODAY, monte_carlo=False)
    (line,) = [w for w in doc["warnings"] if w.startswith("lender test: ")]
    assert "the 5.25% floor (5.32% effective annual)" in line, line
    assert "5.25% effective" not in line, line


def test_the_buffer_on_an_effective_rate_keeps_its_figure():
    warning = _stress(_effective(0.045))
    assert "(6.50% effective annual, as typed, against your contract 4.50%)" in warning, warning


def test_a_quoted_contract_keeps_its_figures():
    assert "(6.50% as quoted, against your contract 4.50%)" in _stress(_tight())


def test_omitted_growth_in_a_nominal_run_says_the_inflation_it_carries():
    """A nominal run grows an omitted value_growth_rate at inflation, 2.10%
    (the table's "rise 2.10% a year, just inflation"); the warning said
    0.0% and no appreciation beside it."""
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    (warning,) = [w for w in doc["warnings"] if "no appreciation" in w]
    assert warning.startswith("condo.value_growth_rate=0.0% real (2.10% nominal, just inflation)"
                              " — no appreciation modelled (neutral)"), warning


def test_a_quoted_contract_at_the_floor_is_said_as_quoted():
    assert "(5.25% as quoted, against your contract 3.00%)" in _stress(_tight(mortgage_rate=0.03))


def test_omitted_growth_in_a_real_run_stays_zero():
    from hde.config import coherence_warnings, load_config_dict
    raw = {"years": 10, "economic": {"mode": "real"},
           "condo": {"initial_value": 400_000, "monthly_fee": 300, "all_cash": True,
                     "purchase_costs": 6_000},
           "rent": {"monthly_rent": 1_800}}
    (warning,) = [w for w in coherence_warnings(load_config_dict(raw)) if "no appreciation" in w]
    assert warning.startswith("condo.value_growth_rate=0.0% — no appreciation modelled"), warning


def test_under_monte_carlo_the_twenty_down_line_says_it_is_the_best_guess_price():
    """The 20%-down plan is priced on the best-guess line only (spec A.16:
    never read by the Monte Carlo)."""
    raw = _tight()
    raw.setdefault("simulation", {}).update(num_sims=200, random_seed=3)
    line = _ranking(raw, monte_carlo=True)["twenty_down_line"]
    assert line.startswith("One more option worth knowing, on the best-guess price, is putting "
                           "20% down when you buy after year 3. That option "), line
    assert _ranking(_tight())["twenty_down_line"].startswith(
        "One more option worth knowing is putting 20% down when you buy after year 3. ")
