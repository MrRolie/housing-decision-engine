"""Rent now, buy later through the loader: the `wait:` block and
`income.monthly_take_home` are config keys, in the input contract, echoed in
their own units."""
from __future__ import annotations

import copy

import pytest

from hde.config import _WAIT_KEYS, ConfigValidationError, load_config_dict
from hde.input_schema import input_schema
from hde.sources import format_source_value
from hde.wait import WaitPlan, load_wait

from tests.test_wait_central import _base


def test_the_loader_serves_the_wait_block():
    raw = _base(**{"wait.years": 4, "wait.monthly_saving": 650, "wait.buffer": 5_000})
    spec = load_config_dict(copy.deepcopy(raw))
    assert isinstance(spec.wait, WaitPlan)
    assert (spec.wait.years, spec.wait.option, spec.wait.monthly_saving, spec.wait.buffer) == (
        4, "house", 650.0, 5_000.0)
    # the plan read inside the loader is the plan read from the YAML as parsed:
    # no option parser has rewritten the block the closing terms come from
    assert spec.wait == load_wait(raw, spec)


def test_a_config_without_the_block_has_no_wait():
    raw = _base(**{"wait": None})
    assert load_config_dict(raw).wait is None


def test_an_unknown_wait_key_gets_the_loaders_did_you_mean():
    with pytest.raises(ConfigValidationError, match="unknown key 'wait.monthly_savings' — "
                                                    "did you mean 'monthly_saving'"):
        load_config_dict(_base(**{"wait.monthly_savings": 500}))


def test_a_wait_refusal_reaches_the_loaders_caller():
    with pytest.raises(ConfigValidationError, match="wait.years=0 is outside 1 to 9"):
        load_config_dict(_base(**{"wait.years": 0}))


# ---------------------------------------------------------------------------
# Take-home pay
# ---------------------------------------------------------------------------

def test_take_home_alone_loads_with_no_gross():
    spec = load_config_dict(_base(**{"income": {"monthly_take_home": 6_200}}))
    assert spec.income.annual_income is None
    assert spec.income.monthly_take_home == 6_200.0


def test_take_home_beside_gross_loads_both():
    spec = load_config_dict(_base(**{"income": {"monthly_take_home": 6_200,
                                                 "annual_income": 110_000}}))
    assert (spec.income.annual_income, spec.income.monthly_take_home) == (110_000.0, 6_200.0)


def test_an_income_block_with_neither_figure_is_refused():
    with pytest.raises(ConfigValidationError, match="annual_income \\(or monthly_take_home"):
        load_config_dict(_base(**{"income": {"income_growth_rate": 0.03}}))


@pytest.mark.parametrize("figure,refused", [(0, True), (-1, True), (1, False)])
def test_take_home_must_be_positive(figure, refused):
    raw = _base(**{"income": {"monthly_take_home": figure}})
    if refused:
        with pytest.raises(ConfigValidationError, match="monthly_take_home must be positive"):
            load_config_dict(raw)
    else:
        load_config_dict(raw)


def test_take_home_alone_cannot_resolve_a_marginal_rate():
    """The brackets read the gross: with take-home only, a tax block whose
    rate reaches money (here a taxable share) types its rate. An all-TFSA
    capital needs none (tests/test_tax_rate_needed.py)."""
    raw = _base(**{"income": {"monthly_take_home": 6_200},
                   "tax": {"renter_capital": {"tfsa": 40_000, "taxable": 20_000}}})
    with pytest.raises(ConfigValidationError, match="income.annual_income is missing"):
        load_config_dict(raw)
    raw["tax"]["marginal_rate"] = 0.3
    assert load_config_dict(raw).tax.marginal_rate == 0.3


# ---------------------------------------------------------------------------
# The input contract and the echo
# ---------------------------------------------------------------------------

def test_the_contract_carries_the_wait_and_take_home():
    schema = input_schema()
    assert set(schema["wait"]) == set(_WAIT_KEYS)
    assert schema["wait"]["years"]["required"] is True
    assert "wait" in schema["top_level"]
    take_home = schema["income"]["monthly_take_home"]
    assert take_home["required"] is False and "money left" in take_home["note"]
    # gross is no longer required on its own: either figure satisfies the block
    gross = schema["income"]["annual_income"]
    assert gross["required"] is False
    assert "annual_income OR monthly_take_home" in gross["required_if"]


@pytest.mark.parametrize("key,value,shown", [
    ("wait.monthly_saving", 650, "$650/mo"),
    ("wait.monthly_saving", "cost_gap", "'cost_gap'"),
    ("wait.buffer", 10_000, "$10,000"),
    ("wait.years", 4, "4"),
    ("wait.mortgage_rate", 0.0459, "4.59%"),
    ("income.monthly_take_home", 6_200, "$6,200/mo"),
])
def test_the_echo_shows_each_wait_figure_in_its_units(key, value, shown):
    assert format_source_value(key, value) == shown


def test_a_declared_wait_figure_is_echoed():
    raw = _base(**{"wait.monthly_saving": 650,
                   "sources": {"wait.monthly_saving": "assistant", "wait.years": "user"}})
    spec = load_config_dict(raw)
    entries = {e.key: e for e in spec.sources.entries}
    assert entries["wait.monthly_saving"].source == "assistant"
    assert entries["wait.years"].source == "user"
