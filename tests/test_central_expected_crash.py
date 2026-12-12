"""The best guess prices a stated crash hazard
(docs/specs/2026-11-04-central-expected-crash.md §6, tests T1 to T23).

Each test reads a public result or rendered output, and its docstring names the
mutation that fails it.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import matplotlib.axes
import numpy as np
import pytest
import yaml

from hde.config import (coherence_warnings, load_config_dict, single_path_run,
                        uncertainty_source_warnings)
from hde.decomposition import CHANNELS
from hde.deterministic import compute_deterministic
from hde.input_schema import _NOTES
from hde.models import PriceShockParams, compute_verdict
from hde.monte_carlo import addressed_streams, expected_crash_path, expected_severity, run_monte_carlo
from hde.pv import pv_single
from hde.serialization import read_back_lines
from hde.story_plots import _cumulative_cost_curves, plot_act4_home_futures
from tests.decomposition_runs import _cli
from tests.test_market_scenario import _valid_prior

ROOT = Path(__file__).resolve().parents[1]
FTB = ROOT / "examples" / "first_time_buyer_montreal.yaml"
THREE = ROOT / "examples" / "rent_vs_condo_vs_house.yaml"
SHOWCASE = ROOT / "examples" / "showcase_demographic_prior.yaml"
ALL_CHANNELS = [c.id for c in CHANNELS]
PANEL = "drop=0.2;year=3;recovery=permanent"


@pytest.fixture(autouse=True)
def _at_the_repo_root(monkeypatch):
    monkeypatch.chdir(ROOT)


def _raw(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _shock(hazard, severity=0.2, vol=0.10):
    return {"annual_hazard": hazard, "severity_mean": severity, "severity_vol": vol}


def _household(years, value_vol, hazard=None, severity=0.2):
    """The spec's households: the first-time buyer plus a 5-year renewal and the
    stated vols, with a crash on the condo when `hazard` is given."""
    raw = _raw(FTB)
    raw["years"] = years
    raw["condo"]["mortgage_renewal_years"] = 5
    raw["condo"]["mortgage_renewal_rates"] = 0.0455
    raw["economic"]["inflation_vol"] = 0.01
    raw["simulation"].update(investment_return_vol=0.10, other_cost_vol=0.01,
                             value_growth_vol=value_vol, rent_escalation_vol=0.23,
                             num_sims=5000, random_seed=42)
    for key in ("condo.mortgage_renewal_years", "condo.mortgage_renewal_rates",
                "economic.inflation_vol", "simulation.investment_return_vol",
                "simulation.other_cost_vol", "simulation.value_growth_vol",
                "simulation.rent_escalation_vol"):
        raw["sources"][key] = "assistant"
    if hazard is not None:
        _wire(raw, "condo", _shock(hazard, severity))
    return raw


def _wire(raw, option, shock):
    raw[option]["price_shock"] = dict(shock)
    if "sources" in raw:
        for sub in shock:
            raw["sources"][f"{option}.price_shock.{sub}"] = "assistant"
    return raw


def _simple(*, hazard=0.1, severity=0.3, vol=0.0, option="house", years=12):
    """An all-cash real-mode house or condo beside a rent: the figures a hand
    sum can state without a mortgage schedule."""
    raw = {"years": years, "discount_rate": 0.03, "rates": "real",
           "economic": {"mode": "real", "inflation_rate": 0.0},
           "rent": {"monthly_rent": 1500, "rent_escalation_rate": 0.0},
           "simulation": {"num_sims": 50, "random_seed": 42}}
    if option == "house":
        raw["house"] = {"initial_value": 400000, "all_cash": True, "value_growth_rate": 0.02,
                        "annual_maintenance_rate": 0.01, "selling_cost_rate": 0.05}
    else:
        raw["condo"] = {"monthly_fee": 300, "fee_escalation_rate": 0.0, "initial_value": 400000,
                        "all_cash": True, "value_growth_rate": 0.02, "selling_cost_rate": 0.05}
    if hazard is not None:
        raw[option]["price_shock"] = _shock(hazard, severity, vol)
    return raw


def _lines(raw, prefix="best guess:"):
    spec = load_config_dict(copy.deepcopy(raw))
    return [line for line in read_back_lines(spec) if line.startswith(prefix)]


def _verdict(raw):
    spec = load_config_dict(raw)
    det = compute_deterministic(spec)
    return compute_verdict(det, run_monte_carlo(spec), years=spec.simulation.years,
                           discount_rate=spec.simulation.discount_rate,
                           single_path=single_path_run(spec))


def _write(tmp_path, raw, name="config.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def _json_run(path, *flags):
    code, out, err = _cli(path, *flags, "--json")
    assert code == 0, err
    return json.loads(out)


# ---------------------------------------------------------------------------
# M's formula
# ---------------------------------------------------------------------------

def test_expected_severity_is_the_clipped_mean():
    """T1. S from the function, and as the read-back prints it, at a mean large
    enough for the clip to matter. *Kills it:* `S = m`, no clip, `d` and `d − σ`
    swapped."""
    def severity(m, vol):
        return expected_severity(PriceShockParams(annual_hazard=0.1, severity_mean=m,
                                                  severity_vol=vol))

    assert severity(0.95, 0.8) == pytest.approx(0.67134, abs=5e-6)
    assert severity(0.6, 0.6) == pytest.approx(0.55038, abs=5e-6)
    # m and σ just past where a guard on either could be widened to.
    assert severity(0.5, 1.5) == pytest.approx(0.30609, abs=5e-6)
    assert severity(0.4, 1.0) == pytest.approx(0.34291, abs=5e-6)
    assert severity(1.0, 0.5) == pytest.approx(0.80259, abs=5e-6)
    (line,) = _lines(_simple(hazard=0.1, severity=0.95, vol=0.8))
    assert "at an expected severity of 67.1%" in line
    assert "expected crash loss of 6.71% a year" in line


def test_sigma_zero_and_severity_zero_are_legal():
    """T2. Both edges through the loader. *Kills it:* dropping either branch, a
    ZeroDivisionError or a math domain error."""
    spec = load_config_dict(_simple(hazard=0.5, severity=0.3, vol=0.0))
    assert expected_severity(spec.house.price_shock) == 0.3
    assert expected_crash_path(spec.house.price_shock, 2) == pytest.approx((0.85, 0.85 ** 2))
    spec = load_config_dict(_simple(hazard=0.5, severity=0.0, vol=0.3))
    assert expected_severity(spec.house.price_shock) == 0.0
    assert expected_crash_path(spec.house.price_shock, 3) == (1.0, 1.0, 1.0)
    assert compute_deterministic(spec).house.total_pv == compute_deterministic(
        load_config_dict(_simple(hazard=None))).house.total_pv


def test_zero_multiplier_prices_a_worthless_home_on_both_sides():
    """T3. h 1, m 1, σ 0 is legal and leaves the home worth nothing. The central
    total is every path's total and the all-frozen run is finite and exact.
    *Kills it:* the frozen step routed through `_drop_step`, a ZeroDivisionError."""
    raw = _raw(THREE)
    raw["simulation"]["num_sims"] = 20
    for option in ("condo", "house"):
        _wire(raw, option, _shock(1.0, 1.0, 0.0))
    spec = load_config_dict(raw)
    det = compute_deterministic(spec)
    frozen = run_monte_carlo(spec, addressed_streams(42), freeze=ALL_CHANNELS)
    for option in ("condo", "house"):
        central = getattr(det, option).total_pv
        assert np.all(np.isfinite(getattr(frozen, option).pvs))
        assert getattr(frozen, option).pvs == pytest.approx(central, rel=1e-12)
    market_only = run_monte_carlo(spec, addressed_streams(42),
                                  freeze=[c.id for c in CHANNELS if c.id != 1])
    for option in ("condo", "house"):
        assert getattr(market_only, option).pvs == pytest.approx(
            getattr(det, option).total_pv, rel=1e-9)


def test_the_futures_mean_agrees_with_the_central_line():
    """T4. Market channel only, so the crash is isolated. *Kills it:* `S = m`
    (14.28 and 13.43 s.e., measured) and exponent t − 1 (10.3 and 6.83 s.e.,
    measured)."""
    raw = _raw(THREE)
    raw["simulation"].update(value_growth_vol=0.04, num_sims=20000, random_seed=42)
    for option in ("condo", "house"):
        _wire(raw, option, _shock(0.15, 0.6, 0.6))
    spec = load_config_dict(raw)
    det = compute_deterministic(spec)
    market_only = run_monte_carlo(spec, addressed_streams(42),
                                  freeze=[c.id for c in CHANNELS if c.id != 1])
    for option in ("condo", "house"):
        pvs = getattr(market_only, option).pvs
        standard_error = pvs.std() / len(pvs) ** 0.5
        assert abs(getattr(det, option).total_pv - pvs.mean()) <= 3 * standard_error, option


def test_hazard_zero_is_the_old_call():
    """T5, with `tests/test_opted_out_goldens.py` unregenerated for every
    hazard-free example. A block at hazard 0 prices what no block prices and prints
    no crash line. Multiplying by 1.0 changes no float, so what this can catch is
    the two gates. *Kills it:* the gate on `appreciation_year1` dropped, since
    `(1 + g) − 1` is not `g`, and the gate on the read-back line dropped."""
    plain = _household(10, 0.04)
    zero = _household(10, 0.04, hazard=0.0)
    without, spelled = (compute_deterministic(load_config_dict(copy.deepcopy(r)))
                        for r in (plain, zero))
    assert spelled.condo.total_pv == without.condo.total_pv
    assert spelled.condo.appreciation_year1 == without.condo.appreciation_year1
    flat = compute_deterministic(load_config_dict(_simple(hazard=None, option="condo")))
    assert flat.condo.appreciation_year1 == 400000 * 0.02
    assert not spelled.condo.appreciation_net_of_crash_loss
    assert _lines(zero) == _lines(plain)
    assert not [line for line in _lines(zero) if "crash" in line]


# ---------------------------------------------------------------------------
# The read-back
# ---------------------------------------------------------------------------

def test_read_back_says_what_is_priced():
    """T6. The whole sentence for a condo and a house. *Kills it:* `no price crash`
    restored, m printed as the loss, `maintenance` on a condo, the cash clause
    omitted."""
    (condo,) = _lines(_simple(hazard=0.02, severity=0.2, vol=0.1, option="condo"))
    assert condo == (
        "best guess: the condo's value carries an expected crash loss of 0.40% a year, from a "
        "crash chance of 2.0% a year (condo.price_shock.annual_hazard) at an expected severity "
        "of 20.0%; that is an average, not a crash in any year; it reaches the sale value, not "
        "affordability or year-1 cash")
    (house,) = _lines(_simple(hazard=0.02, severity=0.2, vol=0.1, option="house"))
    assert house == (
        "best guess: the house's value carries an expected crash loss of 0.40% a year, from a "
        "crash chance of 2.0% a year (house.price_shock.annual_hazard) at an expected severity "
        "of 20.0%; that is an average, not a crash in any year; it reaches the sale value and "
        "maintenance, not affordability or year-1 cash")


def test_a_tiny_loss_never_prints_as_zero():
    """A loss smaller than the printed decimals says so. *Kills it:* a bare
    `{:.2%}`, which prints `0.00%` beside a hazard the config states."""
    (line,) = _lines(_simple(hazard=0.001, severity=0.02, vol=0.0))
    assert "expected crash loss of under 0.01% a year" in line
    (line,) = _lines(_simple(hazard=0.99999, severity=1.0, vol=0.0))
    assert "expected crash loss of over 99.99% a year" in line


def test_tilt_is_ignored_and_both_chances_print(tmp_path):
    """T7. A hand-built prior with a tilt of 2, since every shipped tilt is 1 and
    shipped data could not fail this. The central line equals the same config with
    no prior; the read-back prints the chance M prices and what the futures draw,
    apart. *Kills it:* `crash_hazard(shock, tilt)` in x; one figure for both."""
    prior = tmp_path / "prior.json"
    prior.write_text(json.dumps(_valid_prior(tilt=2.0)), encoding="utf-8")
    plain = _simple(hazard=0.05, severity=0.2, vol=0.1)
    tilted = copy.deepcopy(plain)
    tilted["market_scenario"] = {"path": str(prior), "geography": "MTL_RMR"}
    assert (compute_deterministic(load_config_dict(copy.deepcopy(tilted))).house.total_pv
            == compute_deterministic(load_config_dict(copy.deepcopy(plain))).house.total_pv)
    (line,) = _lines(tilted)
    assert ("expected crash loss of 1.00% a year, from a crash chance of 5.0% a year "
            "(house.price_shock.annual_hazard)") in line
    assert line.endswith(
        "that is an average, not a crash in any year; it reaches the sale value and maintenance, "
        "not affordability or year-1 cash; the futures draw the crash at 10.0% a year "
        "(house.price_shock.annual_hazard × the prior's drawdown_weight_tilt)")
    (no_tilt_line,) = _lines(plain)
    assert "the futures draw" not in no_tilt_line
    prior.write_text(json.dumps(_valid_prior(tilt=1.0)), encoding="utf-8")
    (tilt_of_one,) = _lines(tilted)
    assert "the futures draw" not in tilt_of_one


# ---------------------------------------------------------------------------
# What M reaches
# ---------------------------------------------------------------------------

def test_maintenance_is_reached():
    """T8. The hand sum of rate × value × M(t), discounted. *Kills it:* M dropped
    from maintenance; M(t − 1)."""
    raw = _simple(hazard=0.1, severity=0.3, vol=0.0)
    det = compute_deterministic(load_config_dict(raw))
    x = 1 - 0.1 * 0.3
    hand = sum(pv_single(0.01 * 400000 * 1.02 ** (t - 1) * x ** t, 0.03, t) for t in range(1, 13))
    assert det.house.breakdown["maintenance_pv"] == pytest.approx(hand, rel=1e-12)


@pytest.mark.parametrize("option", ["house", "condo"])
def test_sale_value_is_reached_net_of_selling_costs(option):
    """T9. The terminal term by hand, on each owned option. *Kills it:* M(N − 1);
    M applied after selling costs on a different base."""
    raw = _simple(hazard=0.1, severity=0.3, vol=0.0, option=option)
    det = compute_deterministic(load_config_dict(raw))
    x = 1 - 0.1 * 0.3
    hand = -(400000 * 1.02 ** 12 * x ** 12 * (1 - 0.05)) / 1.03 ** 12
    assert getattr(det, option).breakdown["terminal_equity_pv"] == pytest.approx(hand, rel=1e-12)


@pytest.mark.parametrize("shocked, other", [("house", "condo"), ("condo", "house")])
def test_hazard_on_one_option_moves_that_option(shocked, other):
    """T10. A hazard on one owned option leaves the other and the rent bit-identical.
    *Kills it:* one M for all owned options, either way round."""
    plain = _raw(THREE)
    wired = _wire(copy.deepcopy(plain), shocked, _shock(0.05))
    before, after = (compute_deterministic(load_config_dict(r)) for r in (plain, wired))
    assert getattr(after, other).total_pv == getattr(before, other).total_pv
    assert after.rent.total_pv == before.rent.total_pv
    assert getattr(after, shocked).total_pv != getattr(before, shocked).total_pv


def test_cash_lines_exclude_the_expected_loss():
    """T11. Affordability, ratios, year-1 cash and principal equal the hazard-free
    run on a house, whose maintenance is what a value multiplier could ease.
    *Kills it:* M routed through the public `drop_path`, which lowers the house's
    affordability cost."""
    plain = _raw(THREE)
    plain["income"] = {"annual_income": 90000, "affordability_threshold": 0.20}
    shocked = _wire(copy.deepcopy(plain), "house", _shock(0.2, 0.4))
    before, after = (compute_deterministic(load_config_dict(r)) for r in (plain, shocked))
    assert after.income_report.house_ratios == before.income_report.house_ratios
    assert after.income_report.years_house_exceeds == before.income_report.years_house_exceeds
    assert after.house.cash_year1 == before.house.cash_year1
    assert after.house.principal_year1 == before.house.principal_year1


@pytest.mark.parametrize("option", ["condo", "house"])
def test_public_drop_path_raises_beside_a_hazard(option):
    """T12. *Kills it:* the guard deleted."""
    raw = _simple(hazard=0.05, option=option)
    with pytest.raises(ValueError, match="drop_path is a stated drop"):
        compute_deterministic(load_config_dict(raw), drop_path=tuple([0.9] * 12))


def test_public_drop_path_still_runs_at_hazard_zero(tmp_path):
    """T13. A block at hazard 0 beside `drop_path` runs and equals no block, and
    the panel on such a config still prints rows. *Kills it:* the guard widened to
    any `price_shock`."""
    path = tuple([0.9] * 12)
    zero = compute_deterministic(load_config_dict(_simple(hazard=0.0)), drop_path=path)
    none = compute_deterministic(load_config_dict(_simple(hazard=None)), drop_path=path)
    assert zero.house.total_pv == none.house.total_pv
    doc = _json_run(_write(tmp_path, _simple(hazard=0.0)), "--crash-panel", PANEL)
    assert doc["crash_panel"]["refused"] is None
    assert doc["crash_panel"]["rows"]


def test_crash_panel_refusal_is_unchanged(tmp_path):
    """T14. The panel's own refusal, not the raise beneath it. *Kills it:* the check
    in `check_panel` deleted, so the ValueError surfaces instead."""
    doc = _json_run(_write(tmp_path, _simple(hazard=0.05)), "--crash-panel", PANEL)
    assert doc["crash_panel"]["refused"]["code"] == "hazard_wired"


def test_expected_appreciation_is_the_expected_change(tmp_path):
    """T15. Negative on P1 at 0.20, 0.2; positive with a small hazard; a real-mode
    0% case prints a negative figure rather than nothing. *Kills it:* `g × M(1)`,
    which says +$9,072; `$-8,928`; a gate that hides a negative."""
    def cash_line(raw):
        code, out, err = _cli(_write(tmp_path, raw), "--no-monte-carlo", "--read-back")
        assert code == 0, err
        (line,) = [l.strip() for l in out.splitlines() if l.strip().startswith("Condo:")]
        return line

    line = cash_line(_household(10, 0.04, hazard=0.20))
    assert "expected appreciation −$8,928 (" in line
    assert "net of the expected crash loss" in line
    small = cash_line(_household(10, 0.04, hazard=0.01))
    assert "expected appreciation $8,531 (" in small and "net of the expected crash loss" in small
    flat = _simple(hazard=0.1, severity=0.2, vol=0.0, option="condo")
    flat["condo"]["value_growth_rate"] = 0.0
    assert "expected appreciation −$8,000 (value × real growth, not cash; net of the expected crash loss)" in cash_line(flat)
    plain = cash_line(_household(10, 0.04))
    assert "crash" not in plain


# ---------------------------------------------------------------------------
# The other callers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [
    _household(25, 0.04, hazard=0.05), _raw(SHOWCASE),
], ids=["P2-5", "showcase"])
def test_decompose_identity_holds_at_a_positive_hazard(tmp_path, raw):
    """T16. Not refused, and the all-frozen margin is the verdict's. *Kills it:*
    frozen channel 1 left at `shock = None`, which refuses `identity_failed`."""
    raw = copy.deepcopy(raw)
    raw["simulation"]["num_sims"] = 400
    if "market_scenario" in raw:
        raw["market_scenario"]["path"] = str(ROOT / raw["market_scenario"]["path"])
    doc = _json_run(_write(tmp_path, raw), "--decompose")
    level = doc["decomposition"]["level"]
    assert doc["decomposition"].get("refusal") is None
    assert level["all_frozen_margin"] == pytest.approx(doc["verdict"]["margin_pv"], abs=1e-6)


def test_story_curve_ends_at_the_central_line_under_a_hazard():
    """T17. The reconcile test with a hazard on both options. *Kills it:* M dropped
    from `_owned_financing_flows` or from the maintenance flow, $30,584 off on the
    showcase's condo."""
    raw = _raw(THREE)
    for option in ("condo", "house"):
        _wire(raw, option, _shock(0.08, 0.3))
    spec = load_config_dict(raw)
    det = compute_deterministic(spec)
    curves = _cumulative_cost_curves(spec)
    for option in ("condo", "house"):
        assert curves[option]["net"][-1] == pytest.approx(getattr(det, option).total_pv, rel=1e-9)


@pytest.mark.parametrize("hazard, clause", [
    (0.05, "your assumption, before the expected crash loss ($"),
    (0.0, "your assumption ($"),
    (None, "your assumption ($"),
])
def test_act_four_says_its_line_is_before_the_expected_loss(tmp_path, monkeypatch, hazard, clause):
    """Act 4's no-prior line is the no-crash path, so with a hazard its legend says
    so. *Kills it:* the clause always on; the clause never on."""
    labels = []
    real = matplotlib.axes.Axes.plot

    def spy(self, *args, **kwargs):
        labels.append(kwargs.get("label"))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(matplotlib.axes.Axes, "plot", spy)
    spec = load_config_dict(_simple(hazard=hazard, severity=0.2, vol=0.1))
    plot_act4_home_futures(spec, None, "png", tmp_path)
    assert [label for label in labels if label and label.startswith("your assumption")][
        0].startswith(clause)


@pytest.mark.parametrize("years, vol, hazard, best, state", [
    (10, 0.04, 0.20, "rent", "option"),
    (10, 0.04, 0.03, "rent", "tie"),
    # 0.007 before Québec's first-time-buyer credit was counted; now a tie
    (10, 0.068, 0.012, "condo", "disagreement"),
])
def test_verdict_stops_disagreeing_when_the_futures_support_it(years, vol, hazard, best, state):
    """T18. *Kills it:* M = 1 fails the first two; a tie forced on every agreement
    fails the third."""
    verdict = _verdict(_household(years, vol, hazard=hazard))
    assert (verdict.best, verdict.state) == (best, state)


def test_hazard_sweep_and_break_even_see_the_multiplier(tmp_path):
    """T19. Each point re-enters the loader. *Kills it:* M read once from the base
    spec."""
    path = _write(tmp_path, _household(25, 0.04, hazard=0.05))
    doc = _json_run(path, "--no-monte-carlo",
                    "--sweep", "condo.price_shock.annual_hazard=0.01,0.05,0.2")
    rows = doc["sweeps"][0]["rows"]
    assert [row["best"] for row in rows] == ["condo", "condo", "rent"]
    # each $4,860.50 toward the condo (Québec's first-time-buyer credit)
    assert [round(row["margin_pv"]) for row in rows] == [59588, 24192, 61036]
    doc = _json_run(path, "--no-monte-carlo",
                    "--break-even", "condo.price_shock.annual_hazard=0:0.5")
    (entry,) = doc["break_evens"]
    (crossing,) = entry["break_evens"]
    assert crossing["value"] == pytest.approx(0.0826, abs=5e-5)
    assert crossing["tie_band"] == pytest.approx([0.0539, 0.1179], abs=5e-5)


def _firing_warning(raw):
    spec = load_config_dict(copy.deepcopy(raw))
    verdict = _verdict(copy.deepcopy(raw))
    assert verdict.rule == "mc_floor"
    (line,) = uncertainty_source_warnings(spec, compute_deterministic(spec), verdict)
    return line


def test_decisiveness_warning_names_what_the_line_carries():
    """T20. With a hazard the line carries it; without one the same bytes as ever,
    a block at hazard 0 included. *Kills it:* either branch's text swapped; the gate
    widened to a block at hazard 0."""
    carried = _firing_warning(_household(10, 0.04, hazard=0.05))
    assert ("the best-guess line, which itself carries the expected loss from "
            "condo.price_shock, says ") in carried
    assert "the deterministic line alone" not in carried
    plain = _firing_warning(_household(10, 0.04))
    assert "the deterministic line alone says " in plain and "carries" not in plain
    zero = _firing_warning(_household(10, 0.04, hazard=0.0))
    assert "the deterministic line alone says " in zero and "carries" not in zero


def _no_futures_warnings(tmp_path, raw):
    code, out, err = _cli(_write(tmp_path, raw), "--no-monte-carlo", "--json")
    assert code == 0, err
    return [w for w in json.loads(out)["warnings"] if w.startswith("decisiveness rests on")]


def test_a_hazard_you_typed_is_named_when_no_futures_run(tmp_path):
    """The best-guess line reads a hazard, so it can carry a decisive margin with no
    Monte Carlo. Fires for an assistant-typed crash hazard and reset hazard; not for
    a stated one, a hazard of 0, or a vol the line does not read. *Kills it:* the gate
    left at `mc_floor` (the two firing cases); the filter dropped (the vol case)."""
    typed = _household(10, 0.04, hazard=0.2, severity=0.4)
    (line,) = _no_futures_warnings(tmp_path, typed)
    assert "condo.price_shock.annual_hazard=20.0% (assistant)" in line
    assert "simulation.value_growth_vol" not in line
    assert ("the best-guess line, which itself carries the expected loss from "
            "condo.price_shock, says rent by ") in line and "decisive under the 5% band" in line
    assert "not decisive" not in line
    reset = _household(10, 0.04)
    reset["rent"].update(reset_hazard=0.1, reset_to_monthly_rent=2300)
    reset["sources"].update({"rent.reset_hazard": "assistant",
                             "rent.reset_to_monthly_rent": "assistant"})
    (line,) = _no_futures_warnings(tmp_path, reset)
    assert "rent.reset_hazard=10.0% (assistant)" in line and "expected rent" in line
    stated = copy.deepcopy(typed)
    for sub in ("annual_hazard", "severity_mean", "severity_vol"):
        stated["sources"][f"condo.price_shock.{sub}"] = "user"
    assert _no_futures_warnings(tmp_path, stated) == []
    assert _no_futures_warnings(tmp_path, _household(10, 0.04)) == []
    assert _no_futures_warnings(tmp_path, _household(10, 0.04, hazard=0.0)) == []


def test_the_contract_says_the_warning_fires_with_no_futures():
    """The warning fires under `margin_band` on the hazards the best-guess line reads
    (the test above), so the contract may not say it fires only under `mc_floor`, nor
    that it closes on the deterministic line alone when a hazard moves that line.
    *Kills it:* `fires only under the mc_floor verdict rule` restored in the API
    contract; the architecture's `margin_band` sentence or its best-guess close dropped."""
    def flat(path):
        return " ".join((ROOT / path).read_text(encoding="utf-8").split())
    contract = flat("docs/reference/API_CONTRACT.md")
    assert "fires only under the `mc_floor`" not in contract
    assert ("and under `margin_band` (`--no-monte-carlo` among them) only on what the "
            "best-guess line reads") in contract
    assert "`the best-guess line, which itself carries the expected loss from" in contract
    architecture = flat("docs/reference/ARCHITECTURE.md")
    assert ("Under `margin_band` (`--no-monte-carlo` among them) only the inputs the "
            "best-guess line reads are named") in architecture
    assert ("the warning closes with what the best-guess line says, naming the hazard it "
            "carries when one is positive") in architecture


def test_neutral_growth_warning_names_the_expected_loss():
    """T21. Only on the option with the hazard. *Kills it:* the clause applied to
    the option with no hazard."""
    raw = _raw(THREE)
    for option in ("condo", "house"):
        raw[option]["value_growth_rate"] = 0.0
    _wire(raw, "house", _shock(0.05))
    spec = load_config_dict(raw)
    warnings = [w for w in coherence_warnings(spec) if "no appreciation modelled" in w]
    (condo,) = [w for w in warnings if w.startswith("condo.")]
    (house,) = [w for w in warnings if w.startswith("house.")]
    assert "expected crash loss" not in condo
    assert ("though the best guess still carries the expected crash loss" in house)


def test_annual_vol_note_states_the_root_h_consequence():
    """T22. The schema note and the skill line carry the qualifier. *Kills it:* the
    qualifier dropped; the consequence stated unconditionally."""
    note = " ".join(_NOTES["simulation"]["value_growth_vol"][1].split())
    skill = " ".join((ROOT / ".claude/skills/hde/references/gates.md").read_text().split())
    for text in (note, skill):
        assert "under the default lognormal model, for this channel's own spread" in text
        assert "figure × √H" in text
        assert "sd(H-year change)/√H" in text
        assert "1 + vol·z" in text


def test_the_skill_routes_a_crash_by_what_is_stated():
    """A stated drop goes to the panel, a stated chance to `price_shock`, and the
    low-hazard split is named where the assistant reads a disagreement. *Kills it:*
    `never answer from the hazard channel` restored; the sentence removed; the split
    stated as holding at any low hazard, which 3% over 25 years is not."""
    gates = " ".join((ROOT / ".claude/skills/hde/references/gates.md").read_text().split())
    assert "never answer from the hazard channel" not in gates
    assert "a stated drop of a stated size" in gates
    assert 'annual chance ("a 5% chance a year") → `price_shock`' in gates
    assert "at a low hazard most futures have no crash" not in gates
    assert ("the share of futures with no crash in the run is (1 − hazard)^years with no "
            "prior tilt. When that is above one half") in gates
    assert "At 3% over 25 years it is 46.7%: most futures there have a crash." in gates
    assert "the mean disagrees only because" not in gates


def test_showcase_central_winner_is_rent():
    """T23. The public showcase's winner flips, and that is the intended output; the
    committed story says the same. *Kills it:* reverting any of the above; a stale
    story."""
    verdict = _verdict(_raw(SHOWCASE))
    assert (verdict.best, verdict.state) == ("rent", "tie")
    assert round(verdict.margin_pv) == 4740
    story = (ROOT / "docs" / "story" / "STORY.md").read_text(encoding="utf-8")
    assert "$4,135" not in story and "$4,740" in story
