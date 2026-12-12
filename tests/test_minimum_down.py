"""Canada's minimum down payment (the lead's item A, after judge round 8).

5% of the first $500,000 of the price, 10% of the portion above it, and 20%
of a price of $1.5 million or more (FCAC, "How much you need for a down
payment", Table 1). The engine enforced only the 95% loan-to-value cap, so a
purchase no lender can make was priced and its verdict believed: buying now at
5.06% down on $600,000 (the minimum is 5.83%), and buying later at buying
now's 5.02% share of a year-3 price above $500,000.
"""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.anchors import ANCHORS
from hde.closing import minimum_down_payment
from hde.run import RunRefused, run_document, run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _tight():
    return yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))


def _cash(raw, cash):
    raw["house"]["cash_available"] = cash
    raw["rent"]["invested_down_payment"] = cash
    raw["tax"]["renter_capital"] = {"tfsa": cash}
    return raw


def _no_wait(raw):
    raw.pop("wait")
    raw.pop("sources")
    return raw


# --- the rule, from its source ------------------------------------------------------------

def test_the_rule_is_registered_from_its_source():
    anchor = ANCHORS["down_payment.minimum"]
    assert anchor.url == ("https://www.canada.ca/en/financial-consumer-agency/services/"
                          "mortgages/down-payment.html")
    assert anchor.retrieved_on == "2026-12-08" and anchor.as_of == "2025-10-15"
    for cell in ("$500,000 or less", "5% of the purchase price",
                 "5% of the first $500,000 of the purchase price",
                 "10% for the portion of the purchase price above $500,000",
                 "$1.5 million or more", "20% of the purchase price"):
        assert cell in anchor.quoted, cell


@pytest.mark.parametrize("price, minimum", [
    (400_000, 20_000), (500_000, 25_000), (600_000, 35_000),
    (1_000_000, 75_000), (1_499_999, 25_000 + 99_999.9),
    (1_500_000, 300_000), (2_000_000, 400_000),
])
def test_the_minimum_by_price(price, minimum):
    assert minimum_down_payment(price) == pytest.approx(minimum, abs=1e-6)


# --- buying now below it is refused -------------------------------------------------------

def test_buying_now_under_the_minimum_is_refused_naming_it_and_the_cash():
    """The probe: 5.06% down on $600,000 ran; the minimum is $35,000 (5.83%)."""
    raw = _cash(_no_wait(_tight()), 42_000)
    raw["house"]["initial_value"] = 600_000
    with pytest.raises(RunRefused) as caught:
        run_pipeline(raw, today=TODAY)
    said = str(caught.value)
    assert "under Canada's minimum down payment of $35,000 (5.83% of the $600,000 price" in said, said
    assert "no lender can make this loan" in said
    assert "Raise cash_available by $" in said


def test_the_cash_the_refusal_names_is_the_least_that_runs():
    """The premium tax comes out of the pile and moves with the down payment,
    so the shortfall alone is not the cash it needs: the figure named runs,
    a dollar less is refused."""
    import re
    raw = _cash(_no_wait(_tight()), 42_000)
    raw["house"]["initial_value"] = 600_000
    with pytest.raises(RunRefused) as caught:
        run_pipeline(copy.deepcopy(raw), today=TODAY)
    need = int(re.search(r"\(to \$([\d,]+)\)", str(caught.value)).group(1).replace(",", ""))
    raw["house"]["cash_available"] = need
    run_pipeline(copy.deepcopy(raw), today=TODAY)
    raw["house"]["cash_available"] = need - 1
    with pytest.raises(RunRefused):
        run_pipeline(raw, today=TODAY)


def test_a_typed_down_payment_under_the_minimum_names_the_figure_to_type():
    raw = _cash(_no_wait(_tight()), 80_000)
    raw["house"].update(initial_value=600_000, down_payment=30_000)
    raw["house"].pop("cash_available")
    with pytest.raises(RunRefused) as caught:
        run_pipeline(raw, today=TODAY)
    assert "Raise down_payment to $35,000" in str(caught.value), str(caught.value)


def test_a_dollar_short_is_short():
    raw = _cash(_no_wait(_tight()), 80_000)
    raw["house"].update(initial_value=600_000, down_payment=34_999)
    raw["house"].pop("cash_available")
    with pytest.raises(RunRefused) as caught:
        run_pipeline(raw, today=TODAY)
    assert "Raise down_payment to $35,000" in str(caught.value), str(caught.value)


def test_a_shortfall_under_a_dollar_prints_cents():
    """rev-r11 B1's edge read "down payment $54,753 ... is under Canada's
    minimum down payment of $54,753": two figures equal as printed."""
    raw = _cash(_no_wait(_tight()), 80_000)
    raw["house"].update(initial_value=600_000, down_payment=34_999.50)
    raw["house"].pop("cash_available")
    with pytest.raises(RunRefused) as caught:
        run_pipeline(raw, today=TODAY)
    assert ("down payment $34,999.50 (5.83% of the $600,000 price) is under Canada's "
            "minimum down payment of $35,000.00") in str(caught.value), str(caught.value)


def test_at_the_minimum_buying_now_runs():
    raw = _cash(_no_wait(_tight()), 80_000)
    raw["house"].update(initial_value=600_000, down_payment=35_000)
    raw["house"].pop("cash_available")
    run_pipeline(raw, today=TODAY)                      # no refusal


def test_an_all_cash_purchase_has_no_minimum_to_meet():
    raw = _cash(_no_wait(_tight()), 700_000)
    house = raw["house"]
    for key in ("cash_available", "mortgage_rate", "mortgage_term_years", "mortgage_insurance"):
        house.pop(key, None)
    house.update(initial_value=600_000, all_cash=True)
    raw.pop("income", None)
    run_pipeline(raw, today=TODAY)


# --- buying later puts down at least the minimum at its own price --------------------------

def _late_doc():
    """The probe: at $495,000 with $34,600, buying now puts 5.02% down, and
    by year 3 the price is past $500,000, where 5.02% is under the minimum."""
    raw = _cash(_tight(), 34_600)
    raw["house"]["initial_value"] = 495_000
    return run_pipeline(raw, today=TODAY), run_document(copy.deepcopy(raw), today=TODAY,
                                                         monte_carlo=False)


def test_buying_later_puts_down_the_minimum_at_its_year_k_price():
    run, doc = _late_doc()
    purchase = doc["series"]["wait_build"]["purchase"]
    k = purchase["year"]
    inflation = run.spec.economic.inflation_rate
    price = doc["series"]["wait_build"]["price"][k] * (1 + inflation) ** k   # that year's dollars
    now_share = run.spec.house.down_payment / run.spec.house.initial_value
    assert price > 500_000 and now_share < minimum_down_payment(price) / price
    assert purchase["down_share"] == pytest.approx(minimum_down_payment(price) / price, abs=1e-4)
    assert purchase["down_share"] > round(now_share, 4)


def test_the_read_back_and_the_down_line_say_the_minimum_binds():
    run, doc = _late_doc()
    purchase = doc["series"]["wait_build"]["purchase"]
    (line,) = [l for l in run.read_back if l.startswith("wait purchase:")]
    assert line.startswith("wait purchase: year 3, as planned — the pile covers Canada's minimum "
                           "down payment at that price, the buffer"), line
    assert "buying now's down-payment share" not in line
    down = doc["ranking"]["wait_down_line"]
    assert down.startswith(f"Saving then buying puts {100 * purchase['down_share']:.2f}% down, "
                           "Canada's minimum at that price (buying now puts "), down
    assert "keeps the same" not in down


def test_where_the_minimum_does_not_bind_nothing_changes():
    doc = run_document(_tight(), today=TODAY, monte_carlo=False)
    assert doc["ranking"]["wait_down_line"].startswith("Saving then buying keeps the same ")
    run = run_pipeline(_tight(), today=TODAY)
    (line,) = [l for l in run.read_back if l.startswith("wait purchase:")]
    assert "minimum down payment" not in line
