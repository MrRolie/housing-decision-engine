"""
What widens a path has one list of key names (`sources.SIM_VOLS`,
`EVENT_WIDENERS`, `DROP_WIDENERS`), read by two readers: the source echo off
the raw config (`uncertainty_keys`) and `config.single_path_run` off the
typed spec. Each uncertainty input is toggled on its own here, on a base that
draws nothing, and the two readers must agree: an input added to one reader
and not the other turns this red.
"""

import copy
import dataclasses

import pytest

from hde.config import load_config_dict, single_path_run
from hde.models import EventConfig, PayDropEvent, SimulationParams
from hde.sources import DROP_WIDENERS, EVENT_HAZARD_ONLY, EVENT_WIDENERS, SIM_VOLS, uncertainty_keys


def _event(**over):
    return {"name": "roof", "base_cost": 10_000, "expected_year": 5, **over}


BASE = {
    "years": 10,
    "province": "QC",
    "house": {"initial_value": 500_000, "value_growth_rate": 0.03,
              "annual_maintenance_rate": 0.01, "all_cash": True,
              "events": [_event()]},
    "condo": {"initial_value": 400_000, "monthly_fee": 350, "value_growth_rate": 0.02,
              "all_cash": True, "events": [_event(name="facade")]},
    "rent": {"monthly_rent": 2_000, "events": [_event(name="move", base_cost=3_000)]},
    "income": {"annual_income": 120_000,
               "pay_drop_events": [{"year": 4, "magnitude": 0.8}]},
}


def _toggles():
    yield "nothing", lambda raw: None
    for key in SIM_VOLS:
        yield f"simulation.{key}", lambda raw, key=key: raw.setdefault("simulation", {}).update({key: 0.1})
    yield "economic.inflation_vol", lambda raw: raw.setdefault("economic", {}).update(
        {"inflation_vol": 0.01})
    for option in ("house", "condo"):
        yield f"{option}.price_shock", lambda raw, option=option: raw[option].update(
            {"price_shock": {"annual_hazard": 0.05, "severity_mean": 0.2}})
    yield "rent.reset_hazard", lambda raw: raw["rent"].update(
        {"reset_hazard": 0.1, "reset_to_monthly_rent": 2_400})
    for option in ("house", "condo", "rent"):
        for key in EVENT_WIDENERS:
            # a hazard key under jitter timing is inert; a zero hazard under
            # hazard timing is refused, so the other keys run under jitter
            for model in (("jitter", "hazard") if key in EVENT_HAZARD_ONLY else ("jitter",)):
                yield (f"{option}.events.{key} ({model})",
                       lambda raw, option=option, key=key, model=model:
                       raw[option]["events"][0].update({key: 0.1, "timing_model": model}))
    for key in DROP_WIDENERS:
        yield f"income.pay_drop_events.{key}", lambda raw, key=key: raw["income"][
            "pay_drop_events"][0].update({key: 0.1})


TOGGLES = dict(_toggles())


@pytest.mark.parametrize("label", list(TOGGLES))
def test_both_readers_agree_on_each_uncertainty_input(label):
    raw = copy.deepcopy(BASE)
    TOGGLES[label](raw)
    spec = load_config_dict(copy.deepcopy(raw))
    keys = uncertainty_keys(raw)
    assert single_path_run(spec) is (not keys), (label, keys)
    # a toggle widens a path unless it is a hazard key under jitter timing
    inert = label == "nothing" or any(
        label.endswith(f".{key} (jitter)") for key in EVENT_HAZARD_ONLY)
    assert bool(keys) is not inert, (label, keys)


# ---------------------------------------------------------------------------
# The one list against the dataclasses it names: the toggles above are built
# from the same tuples both readers read, so a name dropped from a tuple drops
# out of every reader and every toggle at once. Each field of the three
# dataclasses is classed here by hand instead, so a field dropped from a tuple,
# or a field added to a dataclass and left unclassed, turns this red.
# ---------------------------------------------------------------------------

def _fields(cls):
    return {f.name for f in dataclasses.fields(cls)}


def test_every_simulation_volatility_is_on_the_list():
    assert {f for f in _fields(SimulationParams) if f.endswith("_vol")} == set(SIM_VOLS)


# What each event field does to a path: widens it (a draw), or fixes it.
EVENT_FIELDS = {
    "widens": {"timing_std_years", "cost_vol", "hazard_base", "hazard_growth"},
    "widens under hazard timing only": {"hazard_base", "hazard_growth"},
    "fixes": {"name", "base_cost", "expected_year", "min_year", "max_year", "timing_model",
              "hazard_start_year", "cost_distribution"},
}
DROP_FIELDS = {
    "widens": {"year_jitter_std", "magnitude_vol"},
    "fixes": {"year", "magnitude"},
}


def test_every_event_field_is_classed_and_the_wideners_are_the_list():
    assert EVENT_FIELDS["widens"] | EVENT_FIELDS["fixes"] == _fields(EventConfig)
    assert not EVENT_FIELDS["widens"] & EVENT_FIELDS["fixes"]
    assert set(EVENT_WIDENERS) == EVENT_FIELDS["widens"]
    assert set(EVENT_HAZARD_ONLY) == EVENT_FIELDS["widens under hazard timing only"]


def test_every_pay_drop_field_is_classed_and_the_wideners_are_the_list():
    assert DROP_FIELDS["widens"] | DROP_FIELDS["fixes"] == _fields(PayDropEvent)
    assert not DROP_FIELDS["widens"] & DROP_FIELDS["fixes"]
    assert set(DROP_WIDENERS) == DROP_FIELDS["widens"]
