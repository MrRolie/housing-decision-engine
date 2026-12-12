"""Judge round 9, item 3: the rent warning sat on `rent_escalation_rate`,
which with a move-out year grows only the at-home contribution; the rate that
grows the apartment's rent (`reset_market_escalation_rate`) had no warning,
and its plain flip read "the renter's reset market escalation rate … (the
engine's default)". Below 2.38% a year, trial D's renting is clearly
cheapest, and a continuing Québec lease rises at about inflation."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import yaml

from hde.config import coherence_warnings, load_config_dict
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
KEY = "rent.reset_market_escalation_rate"


def _home():
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    raw["wait"]["years"] = 3
    return raw


def _rent_lines(raw):
    return [w for w in coherence_warnings(load_config_dict(copy.deepcopy(raw)))
            if w.startswith(("apartment rent growth", "rent.rent_escalation_rate"))]


def test_a_defaulted_apartment_rate_is_warned_in_plain_words_with_its_direction():
    (line,) = _rent_lines(_home())
    assert line.startswith("apartment rent growth defaulted to 3.12% a year (1.0% real, FP Canada "
                           "2026 shelter-cost growth; a continuing Québec lease rises at about "
                           "inflation, 2.10% a year, 0.0% real) — it grows the apartment's rent from year 3; "
                           "slower growth favours renting"), line
    assert KEY in line                                   # the key to set, for whoever types it


def test_the_at_home_default_rides_the_apartment_line():
    """With a move-out year the at-home rate grows only the contribution:
    its default is said inside the apartment's line, not as a rent line of
    its own."""
    raw = _home()
    raw["rent"].pop("rent_escalation_rate")
    raw["sources"].pop("rent.rent_escalation_rate", None)
    (line,) = _rent_lines(raw)
    assert line.startswith("apartment rent growth defaulted")
    assert "the at-home contribution grows at the same default" in line
    assert "rent.rent_escalation_rate defaulted" not in line


def test_a_stated_apartment_rate_is_not_warned():
    raw = _home()
    raw["rent"]["reset_market_escalation_rate"] = 0.021
    assert _rent_lines(raw) == []
    raw["rent"].pop("rent_escalation_rate")          # the at-home default keeps its own line
    raw["sources"].pop("rent.rent_escalation_rate", None)
    (line,) = _rent_lines(raw)
    assert line.startswith("rent.rent_escalation_rate defaulted")


def test_a_nominal_runs_rent_default_says_the_rate_its_table_shows():
    """Trial 15 A K4: the warning said "1.0% real … ⇒ 0.0% real" in a nominal
    run whose table showed 3.12%, and the answer converted the lease's zero
    itself ("roughly 2.1% a year, my arithmetic"). A nominal run says both
    rates as quoted, the real figure beside each, as the price-growth line does
    (a real run's line, `test_anchors`)."""
    raw = _home()
    raw["rent"]["reset_market_escalation_rate"] = 0.021
    raw["rent"].pop("rent_escalation_rate")
    raw["sources"].pop("rent.rent_escalation_rate", None)
    assert raw["economic"]["mode"] == "nominal"
    (line,) = _rent_lines(raw)
    assert line == ("rent.rent_escalation_rate defaulted to 3.12% a year (1.0% real, FP Canada "
                    "2026 shelter-cost growth; QC continuing leases ≈ CPI ⇒ 2.10% a year, 0.0% "
                    "real) — set explicitly for your market view"), line


def test_the_quebec_clause_only_for_a_quebec_home():
    raw = _home()
    raw["province"] = "ON"
    raw["condo"]["land_transfer_tax"] = "none"
    raw["condo"]["other_recurring_costs"] = [l for l in raw["condo"]["other_recurring_costs"]
                                             if l["name"] != "school_tax"]
    (line,) = _rent_lines(raw)
    assert line.startswith("apartment rent growth defaulted to 3.12% a year (1.0% real, FP Canada "
                           "2026 shelter-cost growth) — "), line


def test_a_lease_reset_without_a_move_out_keeps_its_own_lines():
    """A reset hazard with no move-out year also wires the market rate, but
    the tenant's own rent is the rent there: no apartment line (reported to
    the lead as left alone)."""
    raw = _home()
    raw["rent"].pop("move_out_year")
    raw["rent"].update(monthly_rent=1500, reset_hazard=0.1)
    raw.pop("wait")
    raw["sources"] = {k: v for k, v in raw["sources"].items()
                      if not k.startswith("wait.") and k != "rent.move_out_year"}
    assert _rent_lines(raw) == []


def test_a_warning_says_the_tables_figure_in_the_tables_form():
    """Trial 15 A: the apartment line said "3.1% a year" where the table said
    3.12%, and the price-growth line "2.1% nominal" where it said 2.10%: one
    formatter (`money.percent`) prints a figure both say."""
    import re

    def check(raw, label, start):
        doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
        (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == label]
        figure = re.search(r"-?\d+\.\d\d%", row["figure"]).group(0)
        (line,) = [w for w in doc["warnings"] if w.startswith(start)]
        assert f"{figure} " in line, (figure, line)
        return figure

    home = _home()
    assert check(home, "Apartment rent increases", "apartment rent growth") == "3.12%"
    flat = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    flat["rent"].pop("rent_escalation_rate", None)
    flat["sources"].pop("rent.rent_escalation_rate", None)
    assert check(flat, "Rent increases", "rent.rent_escalation_rate defaulted") == "3.12%"
    flat["house"].pop("value_growth_rate", None)
    flat["sources"].pop("house.value_growth_rate", None)
    assert check(flat, "House prices", "house.value_growth_rate=") == "2.10%"
