"""A wait reads one minimum-down rule on both buy paths, so a financed wait
needs a premium schedule. Cold trial B (2026-12-07): a run with more than 20%
down was refused until the assistant added `mortgage_insurance: auto`, which
charges nothing there. With a wait, an unset schedule on the bought option is
now `auto` by default, named in the read-back as a default; an explicit
non-auto choice is still refused, and a config without a wait is unchanged."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.config import ConfigValidationError, load_config_dict
from hde.run import run_document, run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
KEY = "house.mortgage_insurance"


def _comfortable(**house):
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_comfortable.yaml")
                         .read_text(encoding="utf-8"))
    del raw["house"]["mortgage_insurance"]
    del raw["sources"]["house.mortgage_insurance"]
    raw["house"].update(house)
    return raw


def _defaults(doc):
    return {e["key"]: e for e in doc["assumptions"]["defaults_applied"]}


def test_an_unset_schedule_on_a_wait_runs_as_auto_and_says_so():
    unset = _comfortable()
    stated = yaml.safe_load((REPO / "examples/wait_then_buy_comfortable.yaml")
                            .read_text(encoding="utf-8"))
    doc = run_document(unset, today=TODAY, monte_carlo=False)
    assert _defaults(doc)[KEY]["formatted"] == "auto"
    assert _defaults(doc)[KEY]["value"] == "auto"
    line = next(l for l in doc["assumptions"]["read_back"] if l.startswith("defaults applied:"))
    assert f"{KEY}=auto" in line
    # The figures are the stated-auto run's own: over 20% down it charges nothing.
    same = run_document(stated, today=TODAY, monte_carlo=False)
    assert doc["deterministic"] == same["deterministic"]
    assert KEY not in _defaults(same)


def test_below_twenty_percent_both_paths_are_insured_by_the_default():
    spec = load_config_dict(_comfortable(cash_available=90000))
    assert spec.house.mortgage_insurance is not None
    assert spec.house.mortgage_insurance.premium > 0
    assert KEY in spec.defaults_applied


@pytest.mark.parametrize("choice", ["none", {"bands": [{"ltv_max": 0.95, "rate": 0.04}],
                                             "premium_tax_rate": 0.08}])
def test_an_explicit_choice_is_kept_and_none_is_still_refused(choice):
    raw = _comfortable(mortgage_insurance=choice)
    if choice == "none":
        raw["sources"][KEY] = "assistant"
        with pytest.raises(ConfigValidationError, match="no premium schedule"):
            load_config_dict(raw)
    else:
        assert KEY not in load_config_dict(raw).defaults_applied


def test_without_a_province_the_wait_is_refused_as_before():
    raw = _comfortable()
    del raw["province"]
    del raw["sources"]["province"]
    del raw["house"]["land_transfer_tax"]
    del raw["sources"]["house.land_transfer_tax"]
    with pytest.raises(ConfigValidationError, match="no premium schedule"):
        load_config_dict(raw)


def test_an_all_cash_purchase_gets_no_schedule():
    raw = _comfortable(all_cash=True)
    for key in ("cash_available", "mortgage_rate", "mortgage_term_years"):
        raw["house"].pop(key)
        raw["sources"].pop(f"house.{key}", None)
    spec = load_config_dict(raw)
    assert KEY not in spec.defaults_applied and spec.house.mortgage_insurance is None


def test_a_config_without_a_wait_is_unchanged():
    raw = _comfortable()
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    before = copy.deepcopy(raw)
    spec = load_config_dict(raw)
    assert raw == before
    assert spec.house.mortgage_insurance is None and KEY not in spec.defaults_applied
    assert not any(KEY in l for l in run_pipeline(raw, today=TODAY,
                                                    monte_carlo=False).read_back)


def test_the_callers_config_is_never_written_to():
    raw = _comfortable()
    before = copy.deepcopy(raw)
    load_config_dict(raw)
    assert raw == before


def test_the_default_is_no_ones_stated_value():
    """The source echo reads the config as stated: a defaulted schedule is
    never listed as a typed value nobody attributed."""
    spec = load_config_dict(_comfortable())
    assert spec.sources.get(KEY) is None
    raw = _comfortable()
    del raw["sources"]
    assert load_config_dict(raw).sources.get(KEY) is None


@pytest.mark.parametrize("option", ["condo", "house"])
def test_with_two_homes_only_the_one_bought_later_is_defaulted(option):
    from hde.config import _wait_insurance_default
    raw = {"province": "QC", "condo": {"initial_value": 1}, "house": {"initial_value": 1},
           "wait": {"years": 3, "option": option}}
    parsed, key = _wait_insurance_default(raw)
    assert key == f"{option}.mortgage_insurance"
    other = "house" if option == "condo" else "condo"
    assert parsed[option]["mortgage_insurance"] == "auto"
    assert "mortgage_insurance" not in parsed[other]
