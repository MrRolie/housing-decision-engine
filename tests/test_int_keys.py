"""rev-r6 D1: a whole-number key outside sweep.INT_KEYS is swept and solved as
a fraction: `--sweep rent.move_out_year=1,…` printed "=300.00%" and
`--break-even rent.move_out_year=1:9` a "bracket 100.00%–900.00%" that never
settled. The class, not the instance: every schema key whose parsed field is
a whole number is in INT_KEYS, enumerated from the schema against the
dataclass each section parses into."""

from __future__ import annotations

import dataclasses
import datetime
import typing
from pathlib import Path

import pytest
import yaml

from hde.input_schema import input_schema
from hde.models import (CondoParams, EconomicParams, HouseParams, IncomeParams, RentParams,
                        SimulationParams)
from hde.sweep import INT_KEYS
from hde.tax_treatment import FhsaPlan, TaxParams
from hde.wait import WaitPlan

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)

_SECTIONS = {"condo": CondoParams, "house": HouseParams, "rent": RentParams,
             "simulation": SimulationParams, "economic": EconomicParams,
             "income": IncomeParams, "tax": TaxParams, "wait": WaitPlan}
_NESTED = {"tax.fhsa": FhsaPlan}


def _whole_fields(cls) -> set:
    hints = typing.get_type_hints(cls)
    out = set()
    for field in dataclasses.fields(cls):
        hint = hints[field.name]
        args = set(typing.get_args(hint)) or {hint}
        if int in args and bool not in args:
            out.add(field.name)
    return out


def _whole_schema_keys() -> set:
    schema = input_schema()
    keys = set()
    for section, cls in _SECTIONS.items():
        keys |= {f"{section}.{k}" for k in schema[section] if k in _whole_fields(cls)}
    for dotted, cls in _NESTED.items():
        keys |= {f"{dotted}.{k}" for k in _whole_fields(cls)}
    if "years" in schema["top_level"]:
        keys.add("years")
    return keys


def test_every_whole_number_key_in_the_schema_is_swept_as_one():
    keys = _whole_schema_keys()
    # the enumeration reaches the keys the bug was about, and the old set
    assert {"rent.move_out_year", "wait.years", "tax.fhsa.years_until_purchase",
            "house.mortgage_term_years"} <= keys
    assert keys - INT_KEYS == set()
    # and nothing else: a rate or a dollar figure swept as a whole number
    # would round its grid (simulation.years is the top-level years' alias)
    assert INT_KEYS - keys == {"simulation.years"}


def _home():
    return yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))


def test_a_move_out_year_sweep_prints_whole_years():
    from hde.run import run_document
    doc = run_document(_home(), today=TODAY, monte_carlo=False,
                       sweeps=["rent.move_out_year=1,2,3"])
    text = repr(doc["sweeps"])
    assert "%" not in "".join(str(r.get("value")) for s in doc["sweeps"] for r in s["rows"])
    assert "300.00%" not in text and "100.00%" not in text
    assert [r["value"] for r in doc["sweeps"][0]["rows"]] == [1, 2, 3]


def test_a_move_out_year_break_even_brackets_whole_years():
    from hde.run import run_document
    doc = run_document(_home(), today=TODAY, monte_carlo=False,
                       break_evens=["rent.move_out_year=1:9"])
    (entry,) = doc["break_evens"]
    text = repr(entry)
    assert "100.00%" not in text and "900.00%" not in text
    assert entry["bracket"] == [1, 9]
