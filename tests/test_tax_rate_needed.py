"""The marginal rate is asked for only where it reaches the money (round-3
judge, 2026-12-07).

The rate reads three things: the taxable share and the FHSA refunds (the
drag, `after_tax_factor`), the refunds themselves (`fhsa_plan`), and the
FHSA share's rollover haircut, through `retirement_marginal_rate`, which
defaults to it. A TFSA or RRSP share is sheltered and never reads it. A
config whose renter capital all sits there was refused for want of a rate
no figure uses; it now loads, prints that no rate was needed, and every
figure matches the same config run at any typed rate.
"""
from __future__ import annotations

import datetime

import pytest

from hde.config import ConfigValidationError, load_config_dict
from hde.deterministic import compute_deterministic
from hde.run import run_document
from tests.test_wait_central import _base, _run

TODAY = datetime.date(2026, 12, 7)


def _cfg(capital, wait=True, **tax):
    raw = _base(**{"tax": {"renter_capital": capital, **tax}})
    if not wait:
        del raw["wait"]
    return raw


def _totals(raw):
    det = compute_deterministic(load_config_dict(raw))
    return {name: getattr(det, name).total_pv for name in ("house", "rent")}


def test_an_all_sheltered_capital_loads_without_a_rate_and_matches_any_rate():
    shares = {"tfsa": 40_000, "rrsp": 20_000}  # a wait refuses RRSP money (no HBP)
    bare = _totals(_cfg(shares, wait=False))
    for rate in (0.2, 0.5):
        assert _totals(_cfg(shares, wait=False, marginal_rate=rate)) == pytest.approx(bare, abs=1e-6)
    capital = {"tfsa": 60_000}
    _spec, _plan, central = _run(_cfg(capital))
    _spec, _plan, typed = _run(_cfg(capital, marginal_rate=0.5))
    assert central.result.total_pv == pytest.approx(typed.result.total_pv, abs=1e-6)


def test_the_read_back_says_no_rate_was_needed():
    doc = run_document(_cfg({"tfsa": 60_000}), today=TODAY, monte_carlo=False)
    tax = doc["assumptions"]["tax"]
    assert tax["marginal_rate"] is None and tax["marginal_rate_source"] == "unneeded"
    assert tax["retirement_marginal_rate"] is None
    lines = [l for l in _strings(doc) if l.startswith("tax: ")]
    assert lines and all(l.startswith("tax: no marginal rate needed") for l in lines), lines
    assert not any("0.00%" in l or "taxable share" in l for l in lines), lines


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


@pytest.mark.parametrize("capital, tax", [
    ({"tfsa": 40_000, "taxable": 20_000}, {}),
    ({"tfsa": 40_000, "fhsa": 20_000}, {}),
])
def test_a_share_the_rate_reaches_still_asks_for_it(capital, tax):
    with pytest.raises(ConfigValidationError, match="no marginal_rate typed and none resolvable"):
        load_config_dict(_cfg(capital, **tax))


def test_an_fhsa_share_with_its_retirement_rate_typed_needs_no_marginal_rate():
    spec = load_config_dict(_cfg({"tfsa": 40_000, "fhsa": 20_000}, retirement_marginal_rate=0.3))
    assert spec.tax.marginal_rate_source == "unneeded"
    assert spec.tax.retirement_marginal_rate == 0.3


def test_an_fhsa_block_still_asks_for_the_rate():
    raw = _cfg({"tfsa": 60_000}, fhsa={"balance": 0, "annual_contribution": 8_000,
                                        "years_until_purchase": 3})
    raw["house"]["first_time_buyer"] = True
    with pytest.raises(ConfigValidationError, match="no marginal_rate typed and none resolvable"):
        load_config_dict(raw)


def test_the_monte_carlo_matches_any_rate_too():
    """The Monte Carlo reads the rate in its after-tax factor; on empty
    shares it multiplies nothing, so the seeded futures match a typed rate."""
    capital = {"tfsa": 60_000}
    bare = run_document(_cfg(capital), today=TODAY)
    typed = run_document(_cfg(capital, marginal_rate=0.5), today=TODAY)
    for part in ("deterministic", "monte_carlo", "verdict", "series"):
        assert bare[part] == typed[part], part


def test_an_fhsa_rollover_at_a_typed_retirement_rate_is_said_truly():
    """The haircut on an FHSA share is charged at the typed retirement rate,
    so the line says the CURRENT rate taxes nothing, never that nothing is
    taxed."""
    doc = run_document(_cfg({"tfsa": 40_000, "fhsa": 20_000}, retirement_marginal_rate=0.3),
                       today=TODAY, monte_carlo=False)
    lines = [l for l in _strings(doc) if l.startswith("tax: ")]
    assert lines and all(l.startswith(
        "tax: no marginal rate needed — nothing in this run is taxed at the current marginal rate")
        for l in lines), lines
    assert any("in retirement: 30.00% retirement marginal rate (as typed)" in l for l in lines), lines
    assert not any("capital is taxed" in l for l in lines), lines
