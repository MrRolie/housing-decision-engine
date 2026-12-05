"""A mortgage in a real-mode run is warned on every run, income block or not.

The engine never deflates `mortgage_rate` (a contract rate) and prices the
level payment as a constant in REAL dollars, while the lender's payment is
fixed in dollars and falls in real terms as prices rise. Measured on a $650k
Montréal house, 10 years: the same config moved from rent by $63,848
(nominal) to rent by $159,580 (real), and no line said why. The only warning
fired with an `income` block, and spoke about affordability alone.
"""

import json

import yaml

from tests.cli_pin import run_cli

FRAGMENT = "the lender's payment is fixed in dollars"


def _cfg(mode="real", all_cash=False, income=False):
    house = {
        "initial_value": 650_000, "purchase_costs": 9_000,
        "value_growth_rate": 0.0, "annual_maintenance_rate": 0.01,
    }
    if all_cash:
        house["all_cash"] = True
    else:
        house.update(down_payment=80_000, mortgage_rate=0.0429, mortgage_term_years=25)
    cfg = {
        "years": 10,
        "economic": {"mode": mode, "inflation_rate": 0.021},
        "house": house,
        "rent": {"monthly_rent": 2000, "rent_escalation_rate": 0.01,
                 "invested_down_payment": 80_000 if not all_cash else 650_000},
        "simulation": {"num_sims": 200, "random_seed": 1},
    }
    if income:
        cfg["income"] = {"annual_income": 150_000}
    return cfg


def _run(tmp_path, cfg, *flags):
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    code, out, err = run_cli([str(path), *flags])
    assert code == 0, err
    return out, err


def _hits(lines):
    return [w for w in lines if FRAGMENT in w]


def test_real_mode_mortgage_without_income_is_warned_in_json_and_read_back(tmp_path):
    out, _ = _run(tmp_path, _cfg(), "--json", "--no-monte-carlo")
    doc = json.loads(out)
    hit = _hits(doc["warnings"])
    assert len(hit) == 1, doc["warnings"]
    line = hit[0]
    assert line.startswith("house: ")
    assert "4.29% as quoted" in line
    assert "as if it rose with inflation" in line
    assert "overstated" in line and "toward renting" in line
    assert "mode: nominal with the quoted rate" in line
    assert f"[warning] {line}" in doc["assumptions"]["read_back"]
    assert f"[warning] {line}" in doc["assumptions"]["read_back_short"]

    text, _ = _run(tmp_path, _cfg(), "--read-back", "--no-monte-carlo")
    assert f"[warning] {line}" in text.splitlines()


def test_with_income_the_mortgage_and_affordability_are_one_line(tmp_path):
    out, _ = _run(tmp_path, _cfg(income=True), "--json", "--no-monte-carlo")
    warnings = json.loads(out)["warnings"]
    hit = _hits(warnings)
    assert len(hit) == 1, warnings
    assert "affordability" in hit[0] and "GDS/TDS" in hit[0]
    assert not [w for w in warnings if w.startswith("affordability: house ratios use")]


def test_all_cash_real_mode_is_silent(tmp_path):
    out, _ = _run(tmp_path, _cfg(all_cash=True), "--json", "--no-monte-carlo")
    assert _hits(json.loads(out)["warnings"]) == []


def test_nominal_mode_mortgage_is_silent(tmp_path):
    out, _ = _run(tmp_path, _cfg(mode="nominal"), "--json", "--no-monte-carlo")
    assert _hits(json.loads(out)["warnings"]) == []


def test_at_zero_inflation_the_remedy_also_names_inflation_rate(tmp_path):
    """Measured 2026-12-05: at `inflation_rate: 0` the same config prices the
    same margin in real and in nominal mode, so "run mode: nominal" alone
    moves nothing there; the line must also ask for an inflation rate."""
    cfg = _cfg()
    cfg["economic"]["inflation_rate"] = 0.0
    out, _ = _run(tmp_path, cfg, "--json", "--no-monte-carlo")
    hit = _hits(json.loads(out)["warnings"])
    assert len(hit) == 1
    assert "inflation_rate is 0.0%" in hit[0]
    out, _ = _run(tmp_path, _cfg(), "--json", "--no-monte-carlo")
    assert "inflation_rate is 0.0%" not in _hits(json.loads(out)["warnings"])[0]
