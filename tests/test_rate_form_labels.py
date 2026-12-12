"""rev-r9 S2: a mortgage rate typed effective annual is labelled "effective"
wherever a figure on its axis prints: the break-even,
a sweep's plain lines, the lender sentence and the qualifying-rate warning (typed
+ 2 on the typed axis, so effective when the typed rate is). Before, every
one printed "quoted" while the rates line said "effective annual"."""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _raw(compounding):
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    raw["house"].update(mortgage_rate=0.0455, mortgage_rate_compounding=compounding)
    return raw


@pytest.fixture(scope="module", params=["effective_annual", "semi_annual"])
def run(request):
    doc = run_document(copy.deepcopy(_raw(request.param)), today=TODAY, monte_carlo=False,
                       break_evens=["house.mortgage_rate"],
                       sweeps=["house.mortgage_rate=0.03,0.05,0.07"])
    form = "effective" if request.param == "effective_annual" else "quoted"
    return form, doc


def _labels(text):
    return set(re.findall(r"\d\.\d\d% (quoted|effective)", text))


def test_the_break_even_says_the_typed_form(run):
    form, doc = run
    changes = doc["break_evens"][0]["cheapest_changes"]
    # the lead's words (trial 15 A K3) say the form as the table's row does:
    # "effective" when typed so, once, beside the run's own figure
    said = " effective" if form == "effective" else ""
    assert _labels(changes["sentence"]) == ({"effective"} if said else set())
    assert f"this run's 4.55%{said}: " in changes["sentence"], changes["sentence"]
    (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == "Mortgage rate"]
    assert row["figure"].startswith(f"4.55%{said}"), row


def test_a_sweep_flip_says_the_typed_form(run):
    form, doc = run
    changes = doc["sweeps"][0]["lead_changes"]
    assert changes and all(_labels(c["plain"]) == {form} for c in changes)


def test_the_lender_sentence_says_the_typed_form(run):
    form, doc = run
    (line,) = [w for w in doc["warnings"] if w.startswith("lender test: ")]
    # judge10 R2: "effective" said when typed so; "quoted" is the fine print's
    said = " effective" if form == "effective" else ""
    assert line.startswith(f"lender test: a lender checks you at 6.55%{said}: ")


def test_the_qualifying_warning_says_the_typed_axis(run):
    form, doc = run
    (line,) = [w for w in doc["warnings"] if w.startswith("house: unpriced — at the minimum")]
    axis = "as quoted" if form == "quoted" else "effective annual, as typed"
    assert f"(6.55% {axis}, against your contract 4.55%)" in line


@pytest.mark.parametrize("compounding, typed", [("effective_annual", "effective annual, as typed"),
                                                ("semi_annual", "as quoted")])
def test_a_real_run_names_the_contract_rate_as_typed(compounding, typed):
    raw = _raw(compounding)
    raw.pop("wait")
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    raw["economic"] = {"mode": "real", "inflation_rate": 0.021}
    raw.setdefault("rates", "as_quoted")
    from hde.run import run_pipeline
    warnings = run_pipeline(raw, today=TODAY, monte_carlo=False).warnings
    lines = [w for w in warnings if "is a contract rate and" in w]
    assert lines and all(f"mortgage_rate 4.55% {typed} is a contract rate" in l for l in lines), \
        warnings


def test_the_waits_rate_is_on_its_options_axis():
    from hde.sweep import contract_form
    raw = _raw("effective_annual")
    assert contract_form(raw, "wait.mortgage_rate") == " effective"
    assert contract_form(raw, "house.mortgage_renewal_rates") == " effective"
    assert contract_form(_raw("semi_annual"), "wait.mortgage_rate") == " quoted"
    raw["wait"]["option"] = "house"
    assert contract_form(raw, "wait.mortgage_rate") == " effective"
