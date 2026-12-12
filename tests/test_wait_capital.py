"""The renter's starting capital beside a wait (round-3 judge, 2026-12-07).

The wait's pile starts from `rent.invested_down_payment`, which defaults to 0
unless typed or derived from `tax.renter_capital`. Left unset, a household
holding its down payment in cash started the wait from nothing, and the
refusal quoted a monthly saving it would never need. Beside a wait an unset
capital is refused, naming the like-for-like figure; a typed 0 (a household
saving from nothing) stays legal, and a config without a wait is unchanged.
"""
from __future__ import annotations

import pytest

from hde.config import ConfigValidationError, load_config_dict
from tests.test_wait_central import _base, _run

NO_CAPITAL = {"rent.invested_down_payment": None, "house.down_payment": 120_000}


def test_an_unset_capital_beside_a_wait_is_refused_with_the_like_for_like_figure():
    with pytest.raises(ConfigValidationError) as caught:
        _run(_base(**NO_CAPITAL))
    message = str(caught.value)
    assert "rent.invested_down_payment" in message and "tax.renter_capital" in message
    # Like-for-like is the buyer's total year-0 cash (the schema's definition):
    # the $120,000 down plus the $5,000 of closing costs.
    assert "takes $125,000 of cash at year 0, $120,000 down plus $5,000" in message, message
    assert "pile" not in message and "a month" not in message, message


def test_a_typed_zero_capital_stays_legal():
    """A household saving from nothing types 0: the guard is silent, and the
    run is what it was (here the pile's own refusal, at that down payment;
    at a smaller one, a loaded run)."""
    with pytest.raises(ConfigValidationError, match="best-guess pile never covers"):
        _run(_base(**{**NO_CAPITAL, "rent.invested_down_payment": 0}))
    spec, plan, _central = _run(_base(**{"rent.invested_down_payment": 0}))
    assert spec.rent.invested_down_payment == 0 and plan is not None


def test_a_capital_derived_from_renter_capital_stays_legal():
    raw = _base(**{**NO_CAPITAL, "tax": {"renter_capital": {"tfsa": 120_000},
                                         "marginal_rate": 0.3}})
    spec, _plan, _central = _run(raw)
    assert spec.rent.invested_down_payment == 120_000


def test_without_a_wait_an_unset_capital_still_loads():
    spec = load_config_dict(_base(**{**NO_CAPITAL, "wait": None}))
    assert spec.wait is None and spec.rent.invested_down_payment == 0


@pytest.mark.parametrize("example", ["examples/wait_then_buy_tight.yaml",
                                     "examples/mortgage_house_vs_rent.yaml"])
def test_a_null_renter_pile_is_a_config_error_not_a_crash(example):
    """rev-r3 (pre-existing): `invested_down_payment: null` reached float()
    and surfaced as a TypeError's text; it is one config line now."""
    from pathlib import Path
    import yaml
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent / example).read_text())
    raw["rent"]["invested_down_payment"] = None
    with pytest.raises(ConfigValidationError, match=r"^rent\.invested_down_payment is null"):
        load_config_dict(raw)
