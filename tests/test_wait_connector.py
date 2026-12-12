"""Rent now, buy later at the connector's caps (spec test 17): the worker
prices a wait whose futures mostly buy late — every path carrying its own
purchase year — at the paths, years, sweep-point, break-even and crash-cell
caps, inside the run limit."""
from __future__ import annotations

import json

import pytest

from hde import connector
from hde.connector_work import Limits, cap_refusal
from tests.test_connector import _call, _settings, _text
from tests.test_wait_central import _base
from tests.test_wait_mc import UNCERTAIN

CAPS = Limits()


def _late_at_the_caps():
    # An income block too: each path then prices the wait's affordability at
    # its own purchase year.
    raw = _base(**{"years": CAPS.years, "rent.invested_down_payment": 20_000,
                   "wait.monthly_saving": 600, "economic.inflation_vol": 0.01,
                   "income": {"annual_income": 100_000, "monthly_take_home": 6_000}})
    raw["simulation"] = {**UNCERTAIN["simulation"], "num_sims": CAPS.num_sims,
                         "value_growth_vol": 0.15}
    return raw


KEYS = ["house.value_growth_rate=0:0.06", "rent.monthly_rent", "wait.monthly_saving=300:2000",
        "house.mortgage_rate", "house.purchase_costs"]
# judge11 S4: beside a 3-point sweep each key is re-solved at every point, so
# the keys a call may ask there are the joint cap's, 3; alone, the 5 of
# judge10 T3
ARGS = {"sweep": ["wait.years=2,3,4"],
        "break_even": KEYS[:CAPS.break_even_solves // (CAPS.sweep_points + 1)],
        "crash_panel": "drop=0.2;year=3;recovery=permanent"}


@pytest.mark.serial
def test_a_wait_that_mostly_buys_late_runs_at_the_caps_inside_the_limit():
    raw = _late_at_the_caps()
    assert cap_refusal(raw, sweeps=ARGS["sweep"], break_evens=ARGS["break_even"],
                       crash_panel=ARGS["crash_panel"], limits=CAPS) is None
    settings = _settings()
    assert settings.timeout_seconds == 30
    result = _call(connector.build_server(settings), "housing_compare",
                   {"config": raw, **ARGS})
    text = _text(result)
    assert result.is_error is False, text[-400:]
    doc = json.loads(text[text.index("\n{\n") + 1:])
    # the fixture is the hard case: most futures buy after N, each at its own k
    assert doc["series"]["wait_at_purchase"]["prob_late"] > 0.5
    assert doc["monte_carlo"]["affordability_mc"]["prob_wait_exceeds"] is not None
    assert len(doc["sweeps"][0]["rows"]) == CAPS.sweep_points
    assert len(doc["break_evens"]) == len(ARGS["break_even"]) == 3
    assert doc["crash_panel"]["refused"]["code"] == "beside_wait"


def test_a_threshold_re_solved_across_a_sweep_reads_no_lead(monkeypatch):
    """S4 (judge11): the lead's cuts (judge11 C1) serve the table's cell,
    which reads the base solve alone; re-solved at each sweep point they
    tripled their cost and the call at the caps passed the run limit."""
    import datetime

    import hde.ranking as ranking
    from hde.break_even import solve_break_even, solve_break_even_across
    raw = _late_at_the_caps()
    raw["simulation"]["num_sims"] = 200
    calls = []
    real = ranking.lead_state
    monkeypatch.setattr(ranking, "lead_state", lambda *a: calls.append(1) or real(*a))
    across = solve_break_even_across(raw, "house.purchase_costs", None, None, "wait.years", [2, 3])
    assert not calls
    assert all("lead_steps" not in row.get("cheapest_changes", {}) for row in across["rows"])
    base = solve_break_even(raw, "house.purchase_costs")
    assert calls and "lead_steps" in base["cheapest_changes"]


def test_keys_beside_a_sweep_share_one_cap_and_alone_keep_five():
    """judge11 S4: at every other cap, 5 keys beside a 3-point sweep ran
    23.6-26.5 s after the fix below and overran 30 s before it; each key is
    re-solved at every sweep point, so the cap counts those solves."""
    raw = _late_at_the_caps()
    sweep = ARGS["sweep"]
    assert CAPS.break_evens == 5 and CAPS.break_even_solves == 15
    assert cap_refusal(raw, break_evens=KEYS, limits=CAPS) is None
    assert cap_refusal(raw, sweeps=sweep, break_evens=KEYS[:3], limits=CAPS) is None
    assert cap_refusal(raw, sweeps=["wait.years=2,3"], break_evens=KEYS, limits=CAPS) is None
    refusal = cap_refusal(raw, sweeps=sweep, break_evens=KEYS[:4], limits=CAPS)
    assert refusal == (
        "Refused by this connector: 4 break-even keys × (3 sweep points + the base run) = 16 solves, "
        "each key re-solved at "
        "every point; the cap here is 15. Split it across calls."), refusal


def test_the_caps_stated_before_a_call_name_the_joint_cap():
    from hde.connector_work import caps_text
    assert ("5 break-even keys (beside a sweep, keys times sweep points plus one at most 15)"
            in caps_text(CAPS)), caps_text(CAPS)
