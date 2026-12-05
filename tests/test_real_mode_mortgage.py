"""A mortgage in a real-mode run is warned on every run, income block or not.

The engine never deflates `mortgage_rate` (a contract rate) and prices the
level payment as a constant in REAL dollars, while the lender's payment is
fixed in dollars and moves in real terms whenever prices do. Measured on a
$650k Montréal house, 10 years: the same config moved from rent by $63,848
(nominal) to rent by $159,580 (real), and no line said why. The only warning
fired with an `income` block, and spoke about affordability alone.

What the line claims depends on the sign of `inflation_rate`, so each claim
is checked here against the measured real-minus-nominal PV of the option it
names (2026-12-05): above 0 the real run overstates the financed option's
cost, below 0 it understates it, and at 0 the two modes price it the same.
"""

import datetime
import json

import pytest
import yaml

from hde.config import coherence_warnings, load_config_dict
from hde.deterministic import compute_deterministic
from hde.run import run_document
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
    assert "the house's mortgage cost is overstated" in line
    assert "biases the verdict against the house" in line
    assert "renting" not in line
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
    assert "at inflation_rate 0.0%" in hit[0] and "set inflation_rate" in hit[0]
    out, _ = _run(tmp_path, _cfg(), "--json", "--no-monte-carlo")
    assert "inflation_rate 0.0%" not in _hits(json.loads(out)["warnings"])[0]


# ---- the bias each line names is its own option's, and true at its sign ----

TODAY = datetime.date(2026, 12, 5)


def _owned(mode="real", inflation=0.021, house_financed=False, rates=None):
    """A condo against a house, no rent: no line may say who gains."""
    house = {"initial_value": 650_000, "purchase_costs": 9_000,
             "value_growth_rate": 0.0, "annual_maintenance_rate": 0.01}
    if house_financed:
        house.update(down_payment=130_000, mortgage_rate=0.0429, mortgage_term_years=25)
    else:
        house["all_cash"] = True
    cfg = {
        "years": 10,
        "economic": {"mode": mode, "inflation_rate": inflation},
        "condo": {"initial_value": 500_000, "purchase_costs": 8_000,
                  "value_growth_rate": 0.0, "monthly_fee": 300,
                  "down_payment": 100_000, "mortgage_rate": 0.0429,
                  "mortgage_term_years": 25},
        "house": house,
        "simulation": {"num_sims": 200, "random_seed": 1},
    }
    if rates is not None:
        cfg["rates"] = rates
    return cfg


def _lines(cfg):
    return {w.split(":", 1)[0]: w for w in coherence_warnings(load_config_dict(cfg))
            if FRAGMENT in w}


def _real_minus_nominal(cfg, option):
    """The option's deterministic PV in real mode less the same config's in
    nominal mode: the mortgage pricing is the gap's only source of any size."""
    pv = {}
    for mode in ("real", "nominal"):
        run = dict(cfg, economic=dict(cfg["economic"], mode=mode))
        pv[mode] = run_document(run, today=TODAY, monte_carlo=False)["deterministic"][option]["total_pv"]
    return pv["real"] - pv["nominal"]


def test_without_rent_the_line_names_its_own_option_and_no_winner():
    """Measured 2026-12-05 on this config: the financed condo prices $63,278
    higher in real mode than in nominal mode; the all-cash house $1,046. The
    condo-minus-house gap is -$44,404 real against -$106,636 nominal: the
    real run leans against the condo, and there is no renter to lean toward."""
    lines = _lines(_owned())
    assert set(lines) == {"condo"}
    line = lines["condo"]
    assert "the condo's mortgage cost is overstated" in line
    assert "biases the verdict against the condo" in line
    assert "house" not in line and "renting" not in line
    assert _real_minus_nominal(_owned(), "condo") > 50_000


def test_both_financed_each_line_speaks_for_its_own_option():
    """Both costs are overstated (condo +$63,278, house +$83,307), so no line
    may name a side that gains: each says only what its own error does."""
    lines = _lines(_owned(house_financed=True))
    assert set(lines) == {"condo", "house"}
    for name, other in (("condo", "house"), ("house", "condo")):
        assert f"biases the verdict against the {name}" in lines[name]
        assert other not in lines[name] and "renting" not in lines[name]
        assert _real_minus_nominal(_owned(house_financed=True), name) > 50_000


def test_at_zero_inflation_no_clause_claims_a_bias():
    """At inflation_rate 0 the two modes price the condo to the cent, so the
    line says what the run assumes (prices never rise) and how to state the
    inflation, and nothing about an overstatement or a lean."""
    cfg = _owned(inflation=0.0)
    assert abs(_real_minus_nominal(cfg, "condo")) < 1
    line = _lines(cfg)["condo"]
    assert "as if prices never rise" in line
    assert "if the other rates are net of inflation" in line
    assert "set inflation_rate" in line and "run mode: nominal" in line
    for claim in ("overstated", "understated", "biases", "as if it rose", "against", "toward"):
        assert claim not in line, claim


def test_the_zero_inflation_remedy_follows_the_rates_convention():
    """As quoted, figures net of inflation must also be declared real, or a
    stated inflation would deflate them a second time; under `rates: real`
    (whose real-mode inflation_rate defaults to 0) they already are."""
    quoted = _lines(_owned(inflation=0.0))["condo"]
    assert "declare rates: real" in quoted
    declared = _owned(rates="real")
    del declared["economic"]["inflation_rate"]
    assert load_config_dict(declared).economic.inflation_rate == 0.0
    line = _lines(declared)["condo"]
    assert "as if prices never rise" in line and "declare rates: real" not in line


def _ratios(cfg, mode):
    run = dict(cfg, economic=dict(cfg["economic"], mode=mode))
    return compute_deterministic(load_config_dict(run)).income_report.condo_ratios


def _with_income(inflation):
    cfg = _owned(inflation=inflation)
    cfg["income"] = {"annual_income": 120_000, "income_growth_rate": 0.0}
    return cfg


# Any word that says which way the affordability ratio errs. Its sign moves
# with income growth and the year (recheck of 6464527, 2026-12-05: at +2.1%
# the real run's year-10 ratio read 32.58% against the lender's 27.69%, the
# opposite of the "can hide a breach" the clause then printed), so the clause
# makes no direction claim at all.
DIRECTION_WORDS = ("understate", "overstate", "hide", "show a breach", "breach",
                   "higher", "lower")


def test_at_zero_inflation_the_affordability_clause_names_the_payment_only():
    """At 0% the two modes print the same ratio every year (25.10% here), so
    the clause names the payment and claims no error."""
    cfg = _with_income(0.0)
    assert _ratios(cfg, "real") == pytest.approx(_ratios(cfg, "nominal"))
    line = _lines(cfg)["condo"]
    assert "affordability: the ratios use the level payment" in line
    assert "not the lender's dollar payment" not in line
    for claim in DIRECTION_WORDS + ("biases", "GDS/TDS"):
        assert claim not in line, claim


@pytest.mark.parametrize("inflation", [0.021, -0.01])
def test_off_zero_the_affordability_clause_says_whose_payment_and_no_direction(inflation):
    """Off 0% the real run's ratios are not the lender's (they part by year
    10 at either sign), and which way they err is not the clause's to say."""
    cfg = _with_income(inflation)
    assert abs(_ratios(cfg, "real")[-1] - _ratios(cfg, "nominal")[-1]) > 0.01
    clause = _lines(cfg)["condo"].split("affordability:", 1)[1]
    assert "in real mode they divide a payment that is not the lender's dollar payment" in clause
    assert "for the lender's GDS/TDS ratio run mode: nominal with the quoted rate" in clause
    for word in DIRECTION_WORDS:
        assert word not in clause, word


def test_a_tiny_negative_inflation_prints_no_negative_zero():
    line = _lines(_owned(inflation=-0.00001))["condo"]
    assert "the condo's mortgage cost is understated" in line
    assert "-0.0%" not in line


def test_below_zero_inflation_the_cost_is_understated_and_leans_toward_the_option():
    """A negative inflation_rate loads. Measured 2026-12-05 at -1%: the condo
    prices $35,036 LOWER in real mode than in nominal mode, so the real run
    leans toward the condo (condo-minus-house -$20,347 real, +$14,104 nominal)."""
    cfg = _owned(inflation=-0.01)
    assert _real_minus_nominal(cfg, "condo") < -30_000
    line = _lines(cfg)["condo"]
    assert "the condo's mortgage cost is understated" in line
    assert "biases the verdict toward the condo" in line
    assert "overstated" not in line and "as if it rose" not in line


def test_a_single_option_run_names_no_verdict_to_bias():
    """With one option priced there is nothing to compare, so the line says
    the cost is overstated and stops there."""
    cfg = _owned()
    del cfg["house"]
    line = _lines(cfg)["condo"]
    assert "the condo's mortgage cost is overstated" in line
    assert "verdict" not in line


def test_a_down_payment_of_the_whole_price_has_no_loan_to_warn_about():
    """`down_payment == initial_value` loads with a mortgage_rate and a term,
    and the loan is 0: there is no lender's payment for the line to describe."""
    cfg = _owned()
    cfg["condo"]["down_payment"] = cfg["condo"]["initial_value"]
    spec = load_config_dict(cfg)
    assert spec.condo.mortgage_rate is not None
    assert _lines(cfg) == {}
