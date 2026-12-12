"""The wait's own sentences say what is so: a shortfall is never printed as
$0, a refusal labels its dollars and names the saving it ran at, the rate
warning offers only the remedies that exist, and the story refuses a wait
before anything prints."""
from __future__ import annotations

import datetime
import math
import sys

import pytest
import yaml

from hde.config import ConfigValidationError, load_config_dict
from hde.deterministic import compute_deterministic
from hde.input_schema import input_schema
from hde.monte_carlo import run_monte_carlo
from hde.sweep import run_sweep
from hde.wait import (_solved_monthly_saving, _today_factor, central_inputs, central_wait,
                      never_reached_warning)
from tests.test_wait_central import _base, _load, _run, _zero_return
from tests.test_wait_parity import _late_and_never

TODAY = datetime.date(2026, 12, 7)
RICH = {"rent.invested_down_payment": 900_000}


def _purchase_line(raw):
    det = compute_deterministic(load_config_dict(raw))
    [line] = [l for l in det.wait_central.read_back if l.startswith("wait purchase:")]
    return det.wait_central.record, line


def _solved(**over):
    raw = _base(**{"rent.invested_down_payment": 5_000, "wait.monthly_saving": 1_000, **over})
    spec, plan = _load(raw)
    record = central_wait(spec, plan).record
    return _solved_monthly_saving(central_inputs(spec, plan), record.build[3].target,
                                  _today_factor(spec))


# ---------------------------------------------------------------------------
# 1. A shortfall rounds up to the cent, never toward $0
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("less", [0.0, 0.005])
def test_a_pile_short_by_under_a_dollar_says_so_in_cents(less):
    # The saving that just reaches the target at N, less a fraction of a cent
    # a month: the pile is short by cents and the purchase is a year late.
    saving = _solved() - less
    record, line = _purchase_line(_base(**{"rent.invested_down_payment": 5_000,
                                           "wait.monthly_saving": saving}))
    at_n = record.build[3]
    gap = at_n.target - at_n.pile
    assert record.purchase_year == 4 and 0 < gap < 1
    cents = math.ceil(gap * 100) / 100
    assert f"short by ${cents:.2f} (dollars of year 3)" in line, line
    assert "short by $0 " not in line and "short by $0.00" not in line


def test_a_shortfall_of_a_dollar_or_more_prints_whole_dollars():
    record, line = _purchase_line(_base(**{"wait.monthly_saving": 200,
                                           "rent.invested_down_payment": 30_000}))
    at_n = record.build[3]
    assert f"short by ${math.ceil((at_n.target - at_n.pile) * 100) / 100:,.0f} (" in line


# ---------------------------------------------------------------------------
# 3. The never-buy refusal labels its dollars and names its saving
# ---------------------------------------------------------------------------

def _refusal(raw):
    spec, plan = _load(raw)
    with pytest.raises(ConfigValidationError) as caught:
        central_wait(spec, plan)
    return str(caught.value)


def test_the_refusal_labels_nominal_figures_by_their_year():
    message = _refusal(_zero_return(**{"rent.invested_down_payment": 20_000}))
    assert "short by $52,852 (dollars of year 9) at a saving of $0.00 a month." in message


def test_the_refusal_names_the_cost_gap_saving_as_one():
    message = _refusal(_base(**{"rent.invested_down_payment": 0, "wait.monthly_saving": None,
                                "rent.monthly_rent": 3_600}))
    assert "(dollars of year 9) at the cost_gap saving. A saving of $" in message
    assert "a saving of cost_gap" not in message


def test_an_all_cash_refusal_in_real_mode_is_in_todays_dollars_and_covers_the_price():
    message = _refusal(_base(**{"economic": {"mode": "real"}, "house.all_cash": True,
                                "house.down_payment": None, "house.mortgage_rate": None,
                                "house.mortgage_term_years": None,
                                "house.mortgage_rate_compounding": None,
                                "house.mortgage_insurance": None,
                                "rent.invested_down_payment": 20_000,
                                "wait.monthly_saving": 100}))
    assert ("(the price, the buffer and the closing costs: cash needed at closing (before "
            "any first-time-buyer credit))") in message
    assert "down-payment share" not in message
    assert "short by $505,463 (today's dollars) at a saving of $100.00 a month." in message


# ---------------------------------------------------------------------------
# 2. The rate warning offers a ladder only where none is stated
# ---------------------------------------------------------------------------

def test_with_a_ladder_the_rate_warning_asks_only_for_a_stated_rate():
    _spec, _plan, central = _run(_base(**{"wait.years": 2, "wait.monthly_saving": 200,
                                          "rent.invested_down_payment": 40_000,
                                          "house.mortgage_renewal_years": 5,
                                          "house.mortgage_renewal_rates": [0.06]}))
    [warning] = central.warnings
    assert "renewal ladder" not in warning
    assert "State wait.mortgage_rate for the rate you expect then" in warning


def test_without_a_ladder_the_rate_warning_offers_one():
    _spec, _plan, central = _run(_base(**RICH))
    [warning] = central.warnings
    assert "State wait.mortgage_rate, or a renewal ladder on house, for the rate" in warning


# ---------------------------------------------------------------------------
# 4. The schema names both story flags
# ---------------------------------------------------------------------------

def test_the_schema_lists_plots_beside_story():
    note = input_schema()["top_level"]["wait"]["note"]
    assert "--decompose, --story and --plots" in note, note


# ---------------------------------------------------------------------------
# 5. --story and --plots refuse a wait before anything prints
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", ["--story", "--plots"])
@pytest.mark.parametrize("mode", [[], ["--json"], ["-q"]])
def test_the_story_flags_refuse_a_wait_before_any_output(flag, mode, tmp_path, capsys,
                                                       monkeypatch):
    from hde.cli import main
    config = tmp_path / "wait.yaml"
    config.write_text(yaml.safe_dump(_base(**RICH)), encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", *mode,
                                      flag, str(out)])
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (f"Error: {flag} is not drawn beside a wait: block — its acts "
                            f"draw buying now and renting only; the run's own output carries "
                            f"the wait (and --json its series)\n")
    assert not out.exists()


def test_the_story_flags_still_draw_without_a_wait(tmp_path, capsys, monkeypatch):
    from hde.cli import main
    raw = _base(**RICH)
    raw.pop("wait")
    config = tmp_path / "plain.yaml"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", "-q",
                                      "--plots", str(out)])
    assert main() == 0
    assert any(out.iterdir())


# ---------------------------------------------------------------------------
# Survivors
# ---------------------------------------------------------------------------

def test_a_never_buy_share_under_five_percent_is_still_warned():
    spec = load_config_dict(_late_and_never())
    paths = run_monte_carlo(spec).wait_paths
    assert 0 < paths.prob_never < 0.05
    warning = never_reached_warning(spec, paths)
    assert warning is not None and f"in {paths.prob_never:.1%} of the futures" in warning


def test_a_sweep_rows_monte_carlo_block_carries_the_wait():
    raw = _base(**{**RICH, "simulation": {"num_sims": 200, "random_seed": 3,
                                          "value_growth_vol": 0.1}})
    result = run_sweep(raw, "wait.years", [2, 3], monte_carlo=True)
    for row, years in zip(result["rows"], (2, 3)):
        spec = load_config_dict(_base(**{**RICH, "wait.years": years,
                                         "simulation": raw["simulation"]}))
        mc = run_monte_carlo(spec)
        assert row["monte_carlo"]["wait"]["mean"] == pytest.approx(
            float(mc.wait.summary.mean), rel=1e-12)
