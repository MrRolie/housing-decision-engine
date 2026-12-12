"""A rate typed as a percent is refused, never priced (2026-12-07).

`house.mortgage_rate: 5` loaded and priced a 500% loan (1125% effective), with
nothing but the echo in its warnings to say so. Every rate-valued key (a
schema key named `*_rate` / `*_rates`, and the rate of a list entry) now
refuses a value of 1 or more, naming the key and how to type it; a reserve
contribution, a fraction where 1 (all of the fee) is meaningful, refuses only
above 1. rev-r4 (same day): -1 (-100%) or less is refused the same way, an
owned mortgage rate below 0 as the wait's is, a rate's volatility typed as a
percent, and a null that is not the key left out.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml

from hde.config import ConfigValidationError, load_config_dict
from hde.input_schema import input_schema

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = sorted(str(p.relative_to(REPO)) for p in (REPO / "examples").glob("*.yaml"))


def _raw(rel="examples/mortgage_house_vs_rent.yaml"):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _rate_keys():
    """Every rate-valued key the printed schema names: its leaf ends in _rate
    or _rates and its value is a number (or a list of numbers)."""
    keys = []
    for section, block in input_schema().items():
        for key in block:
            if key.endswith(("_rate", "_rates")) and not (section == "top_level"
                                                       and key == "renewal_rates"):
                keys.append((section, key))
    return keys


RATE_KEYS = _rate_keys()


def test_the_schema_names_the_rates_the_lead_listed():
    named = {f"{s}.{k}" for s, k in RATE_KEYS}
    for key in ("house.mortgage_rate", "house.mortgage_renewal_rates", "house.value_growth_rate",
                "economic.inflation_rate", "top_level.discount_rate",
                "rent.investment_return_rate", "tax.marginal_rate",
                "tax.retirement_marginal_rate", "wait.mortgage_rate"):
        assert key in named, key


def _set(raw, section, key, value):
    raw = copy.deepcopy(raw)
    if section == "top_level":
        raw[key] = value
    else:
        raw.setdefault(section, {})[key] = value
    return raw


@pytest.mark.parametrize("section, key", RATE_KEYS)
def test_a_percent_typed_rate_is_refused_naming_the_key(section, key):
    dotted = key if section == "top_level" else f"{section}.{key}"
    value = 5 if key.endswith("_rate") else [5]
    with pytest.raises(ConfigValidationError) as err:
        load_config_dict(_set(_raw(), section, key, value))
    text = str(err.value)
    assert dotted in text and "type 4.5% as 0.045" in text, text


@pytest.mark.parametrize("value", [1, 1.0, 4.5, 100])
def test_one_or_more_is_refused(value):
    with pytest.raises(ConfigValidationError, match=r"house\.mortgage_rate"):
        load_config_dict(_set(_raw(), "house", "mortgage_rate", value))


def test_a_ladder_names_the_entry_typed_as_a_percent():
    with pytest.raises(ConfigValidationError, match=r"house\.mortgage_renewal_rates\[1\]"):
        load_config_dict(_set(_set(_raw(), "house", "mortgage_renewal_years", 5),
                              "house", "mortgage_renewal_rates", [0.05, 5]))


def test_a_cost_line_s_escalation_is_a_rate_too():
    raw = _raw("examples/mortgage_house_vs_rent.yaml")
    raw["house"]["other_recurring_costs"][0]["escalation_rate"] = 3
    with pytest.raises(ConfigValidationError,
                       match=r"house\.other_recurring_costs\[0\]\.escalation_rate"):
        load_config_dict(raw)


def test_a_maintenance_curve_rate_is_a_rate_too():
    raw = _raw("examples/mortgage_house_vs_rent.yaml")
    raw["house"].pop("annual_maintenance_rate", None)
    raw["house"]["maintenance_curve"] = [{"year": 1, "rate": 1.5}]
    with pytest.raises(ConfigValidationError, match=r"house\.maintenance_curve\[0\]\.rate"):
        load_config_dict(raw)


@pytest.mark.parametrize("section, key, value", [
    ("house", "mortgage_rate", 0.99),          # absurd, but a decimal: not this guard's
    ("house", "value_growth_rate", -0.05),     # a falling market is legal
    ("rent", "rent_escalation_rate", -0.02),
    ("top_level", "discount_rate", 0.0),
    ("house", "value_growth_rate", -0.99),     # rev-r4: only -1 (-100%) or less is a percent
    ("economic", "inflation_rate", -0.5),
])
def test_a_decimal_below_one_is_not_this_guard_s(section, key, value):
    raw = _set(_raw(), section, key, value)
    if raw.get("sources"):
        raw["sources"].pop(key if section == "top_level" else f"{section}.{key}", None)
    try:
        load_config_dict(raw)
    except ConfigValidationError as err:
        assert "type 4.5% as 0.045" not in str(err), str(err)


def test_a_whole_reserve_contribution_is_a_fraction_not_a_percent():
    raw = _raw("examples/rent_vs_condo_vs_house.yaml")
    raw["condo"]["reserve_contribution_rate"] = 1.0
    load_config_dict(raw)
    raw["condo"]["reserve_contribution_rate"] = 1.5
    with pytest.raises(ConfigValidationError, match=r"condo\.reserve_contribution_rate"):
        load_config_dict(raw)


@pytest.mark.parametrize("rel", EXAMPLES)
def test_every_shipped_example_still_loads(rel):
    load_config_dict(_raw(rel))


# --- rev-r4 (2026-12-07): a negative percent, exactly 1, a volatility, a null --------------

def _dotted(section, key):
    return key if section == "top_level" else f"{section}.{key}"


def _exempt_reserve(key):
    return key == "reserve_contribution_rate"


@pytest.mark.parametrize("section, key", RATE_KEYS)
def test_exactly_one_is_refused_for_every_rate_but_the_reserve(section, key):
    """rev-r4: widening the whole-allowed set by two keys passed every test;
    exactly 1 is pinned on each rate key the schema names."""
    value = 1 if key.endswith("_rate") else [1]
    raw = _set(_raw("examples/rent_vs_condo_vs_house.yaml"), section, key, value)
    if _exempt_reserve(key):
        load_config_dict(raw)
        return
    with pytest.raises(ConfigValidationError) as err:
        load_config_dict(raw)
    assert _dotted(section, key) in str(err.value) and "type 4.5% as 0.045" in str(err.value)


@pytest.mark.parametrize("value", [-1, -2, -5])
@pytest.mark.parametrize("section, key", RATE_KEYS)
def test_a_negative_percent_is_refused_like_a_positive_one(section, key, value):
    """rev-r4 D1: house.mortgage_rate -5 priced (its semi-annual conversion
    squared the sign away), income_growth_rate -2 priced, inflation_rate -1
    died dividing by zero. Every rate refuses -1 (-100%) or less."""
    typed = value if key.endswith("_rate") else [value]
    raw = _set(_raw("examples/rent_vs_condo_vs_house.yaml"), section, key, typed)
    with pytest.raises(ConfigValidationError) as err:
        load_config_dict(raw)
    assert _dotted(section, key) in str(err.value) and "type 4.5% as 0.045" in str(err.value)


def test_a_cost_lines_negative_percent_escalation_is_refused():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"]["other_recurring_costs"][0]["escalation_rate"] = -2
    with pytest.raises(ConfigValidationError,
                       match=r"house\.other_recurring_costs\[0\]\.escalation_rate=-2"):
        load_config_dict(raw)


@pytest.mark.parametrize("option, rel", [("condo", "examples/first_time_buyer_montreal.yaml"),
                                         ("house", "examples/wait_then_buy_tight.yaml")])
def test_an_owned_mortgage_rate_below_zero_is_refused_as_the_waits_is(option, rel):
    raw = _set(_raw(rel), option, "mortgage_rate", -0.01)
    with pytest.raises(ConfigValidationError, match=rf"{option}\.mortgage_rate must be >= 0"):
        load_config_dict(raw)
    load_config_dict(_set(_raw(rel), option, "mortgage_rate", 0.0))


RATE_VOLS = [("economic", "inflation_vol"), ("simulation", "investment_return_vol"),
             ("simulation", "rent_escalation_vol"), ("simulation", "value_growth_vol")]


@pytest.mark.parametrize("value", [1, 2, 15])
@pytest.mark.parametrize("section, key", RATE_VOLS)
def test_a_rates_volatility_typed_as_a_percent_is_refused(section, key, value):
    """rev-r4: value_growth_vol 15 loaded as a 1,500% volatility. The vol of
    a rate is a decimal; the vols of a lognormal cost shock (fees,
    maintenance, other costs, events) are left out: a sigma of 1 or more
    there is a modelling choice, and the decomposition fixtures use one."""
    raw = _set(_raw("examples/rent_vs_condo_vs_house.yaml"), section, key, value)
    with pytest.raises(ConfigValidationError) as err:
        load_config_dict(raw)
    assert f"{section}.{key}={value}" in str(err.value) and "type 15% as 0.15" in str(err.value)
    load_config_dict(_set(_raw("examples/rent_vs_condo_vs_house.yaml"), section, key, 0.99))


def test_the_vol_keys_guarded_are_the_schemas_rate_vols():
    vols = {(s, k) for s, block in input_schema().items() for k in block if k.endswith("_vol")}
    assert set(RATE_VOLS) <= vols
    assert vols - set(RATE_VOLS) == {("simulation", "condo_fee_vol"),
                                     ("simulation", "house_maintenance_vol"),
                                     ("simulation", "other_cost_vol")}


def test_a_crash_severity_sigma_of_one_or_more_still_loads():
    """rev-r5 low (c): severity_vol is the sigma of a lognormal crash loss,
    like the unguarded cost-shock sigmas, not the volatility of a rate: the
    guard and its comment now agree."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"]["price_shock"] = {"annual_hazard": 0.02, "severity_mean": 0.2, "severity_vol": 1.5}
    spec = load_config_dict(raw)
    assert spec.house.price_shock.severity_vol == 1.5


# A null some reader already took as the key left out IS the key left out
# (the loader drops it); every other is refused by name rather than dying in
# float() (rev-r4, generalising the invested_down_payment refusal of
# 3b30e8f). The set was measured 2026-12-07 against five examples.
NULL_IS_OMITTED = {"land_transfer_tax", "mortgage_insurance", "municipality", "province",
                   "monthly_take_home", "reset_to_monthly_rent", "option",
                   "move_out_year"}  # its pair's rule, 2026-12-08
BASE_FOR = {"condo": "examples/rent_vs_condo_vs_house.yaml",
            "simulation": "examples/rent_vs_condo_vs_house.yaml",
            "income": "examples/income_shock.yaml",
            "tax": "examples/wait_then_buy_tight.yaml"}


def _outcome(raw):
    try:
        load_config_dict(raw)
        return "loads"
    except ConfigValidationError as err:
        return str(err)


def _schema_leaves():
    schema = input_schema()
    return [(s, k) for s, block in schema.items() for k in block
            if not (s == "top_level" and k in schema)]


@pytest.mark.parametrize("section, key", _schema_leaves())
def test_a_null_is_refused_by_name_or_reads_as_the_key_left_out(section, key):
    rel = BASE_FOR.get(section, "examples/wait_then_buy_tight.yaml")
    raw = _set(_raw(rel), section, key, None)
    (raw.get("sources") or {}).pop(_dotted(section, key), None)
    if key in NULL_IS_OMITTED:
        omitted = copy.deepcopy(raw)
        (omitted if section == "top_level" else omitted[section]).pop(key)
        assert _outcome(raw) == _outcome(omitted)
        return
    with pytest.raises(ConfigValidationError) as err:
        load_config_dict(raw)
    assert f"{_dotted(section, key)} is null" in str(err.value), str(err.value)


@pytest.mark.parametrize("path", [("house", "price_shock", "severity_vol"),
                                  ("tax", "renter_capital", "tfsa"),
                                  ("house", "other_recurring_costs", 0, "annual_amount")])
def test_a_nested_null_is_refused_by_name(path):
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"]["price_shock"] = {"annual_hazard": 0.02, "severity_mean": 0.2,
                                   "severity_vol": 0.1}
    node = raw
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = None
    dotted = ".".join(str(p) for p in path).replace(".0.", "[0].")
    with pytest.raises(ConfigValidationError, match=re.escape(f"{dotted} is null")):
        load_config_dict(raw)


def test_the_renters_pile_keeps_its_own_hint():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["rent"]["invested_down_payment"] = None
    with pytest.raises(ConfigValidationError, match=re.escape(
            "rent.invested_down_payment is null: type the renter's pile today (0 for a "
            "household starting from nothing), or leave the key out")):
        load_config_dict(raw)


@pytest.mark.parametrize("key, value", [("condo_fee_vol", 4.0), ("house_maintenance_vol", 1.5),
                                        ("other_cost_vol", 1.0)])
def test_a_cost_shocks_sigma_of_one_or_more_still_loads(key, value):
    """The decomposition fixtures run condo fees at a sigma of 4 to 6 on
    purpose; a lognormal cost shock is not a rate."""
    load_config_dict(_set(_raw("examples/rent_vs_condo_vs_house.yaml"), "simulation", key, value))


@pytest.mark.parametrize("section, key", [("house", "land_transfer_tax"),
                                          ("income", "monthly_take_home")])
def test_a_null_left_out_still_takes_its_source_declaration(section, key):
    """rev-r5 low (a): dropping the null before parsing also dropped it from
    the source echo, so a config declaring a source for its null key was
    refused ("not a value this config states"); before the drop it loaded and
    echoed the declaration. The echo reads the config as stated again."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw[section][key] = None
    raw["sources"][f"{section}.{key}"] = "user"
    spec = load_config_dict(raw)
    entry = spec.sources.get(f"{section}.{key}")
    assert entry is not None and entry.value is None and entry.source == "user"


def test_an_events_null_max_year_reads_as_the_key_left_out():
    """rev-r5 low (d): `max_year: null` on an event was the key left out
    before nulls were refused by name (the parser reads None as no bound);
    it is again, and the caller's mapping is left as typed."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    event = {"name": "roof", "base_cost": 15_000, "expected_year": 8,
             "timing_std_years": 2, "min_year": 3}
    omitted = copy.deepcopy(raw)
    omitted["house"]["events"] = [dict(event)]
    raw["house"]["events"] = [dict(event, max_year=None)]
    typed = copy.deepcopy(raw)
    spec = load_config_dict(raw)
    assert raw == typed
    assert spec.house.events == load_config_dict(omitted).house.events
    assert spec.house.events[0].max_year is None
