"""
The closing table of one purchase, at any price (2026-12-05).

A purchase pays the user's own closing costs (notary, inspection), the
transfer tax on the price, and — under 20% down — an insurance premium that
rides the loan and a provincial tax on it paid in cash. Every one of those is a
function of the price and of the cash the buyer brings, through schedules that
do not change between prices.

So the loader reads the schedules ONCE, from the option's config, into
`ClosingTerms` (every refusal that does not depend on the price is raised
there), and one pure call prices the closing at any price. It has two modes,
keyword-only:

* `pile=` — the cash the buyer brings; the closing costs are netted out of it
  and the rest is the down payment (a config's `cash_available`);
* `down=` — the down payment is given; the closing costs are computed on the
  loan-to-value it leaves and paid on top (a config's `down_payment`, and a
  later purchase whose down payment is a share of its price).

Neither is lawful only for a purchase with no capital stated: an all-cash
purchase, which still pays its transfer tax, or a config the validator then
refuses by name. Both at once are refused. Today's purchase and a later one
call the same function, so the two can never derive their closing costs two
ways.

The returned figures are what the owned option stores, byte for byte:

* `down` — the down payment (None when no capital is stated: all cash);
* `cash_costs` — the option's `purchase_costs`: the user's own costs, the
  transfer tax and the premium tax, all cash at closing in either mode (with a
  pile, `down + cash_costs` is the whole pile, additions included);
* `financed_premium` — the option's `financed_purchase_costs`: the premium, or
  the user's own financed costs when no schedule is active;
* `records` — `(transfer-tax record, insurance record)`, each None when its
  schedule is inactive (the insurance record is also None when the capital is
  degenerate: another validator refuses that by name).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

from .anchors import MINIMUM_DOWN_FULL_PRICE, MINIMUM_DOWN_FULL_SHARE, MINIMUM_DOWN_TIERS
from .land_transfer_tax import LandTransferTax, TransferTaxSchedule, tax_at
from .mortgage_insurance import MortgageInsurance, PremiumSchedule, insure


@dataclass(frozen=True)
class ClosingTerms:
    """What one owned option's config says about its closing, resolved once."""

    name: str
    # The option's province as stated (on the option, else at the top level) —
    # what the option records; the schedules below already applied it.
    province: Optional[str]
    # The user's own closing costs: dollars, or a fraction of the price (one of
    # the two is stated; the loader refuses both).
    purchase_costs: float
    purchase_costs_rate: Optional[float]
    financed_purchase_costs: float
    first_time_buyer: bool
    all_cash: bool
    mortgage_term_years: Optional[int]
    transfer_tax: Optional[Tuple[TransferTaxSchedule, ...]]
    premium: Optional[PremiumSchedule]


class Closing(NamedTuple):
    down: Optional[float]
    cash_costs: float
    financed_premium: float
    records: Tuple[Optional[LandTransferTax], Optional[MortgageInsurance]]


def minimum_down_payment(price: float) -> float:
    """Canada's minimum down payment on a purchase at `price`, in the dollars
    of the year it is made: 5% of the first $500,000, 10% of the portion above,
    20% of the whole at $1.5 million or more (`down_payment.minimum`)."""
    if price >= MINIMUM_DOWN_FULL_PRICE:
        return MINIMUM_DOWN_FULL_SHARE * price
    total, floor = 0.0, 0.0
    for ceiling, share in MINIMUM_DOWN_TIERS:
        if price > floor:
            total += share * (min(price, ceiling) - floor)
        floor = ceiling
    return total


def closing_at(
    terms: ClosingTerms,
    price: float,
    *,
    pile: Optional[float] = None,
    down: Optional[float] = None,
    additions: float = 0.0,
    nominal_level: float = 1.0,
) -> Closing:
    """
    The closing of one purchase at `price`, in `pile` or `down` mode (module
    docstring); never both. `additions` is cash that joins AFTER the closing
    costs are netted and before the insurance tier is read on the loan that
    remains: a first-time buyer's FHSA refunds and HBP withdrawal.

    `nominal_level` carries `price` into purchase-year dollars (1 except for a
    later purchase in a real-mode run): the Québec first-time-buyer credit's
    $750,000 and $1,000,000 lines read that price.

    Raises `MortgageInsuranceError` when the loan exceeds the schedule's
    maximum insurable loan-to-value.
    """
    if pile is not None and down is not None:
        raise ValueError(
            f"{terms.name}: closing_at takes pile= or down=, not both — a pile has the "
            f"closing costs netted out of it, a down payment has them paid on top")
    stated = (terms.purchase_costs if terms.purchase_costs_rate is None
              else terms.purchase_costs_rate * price)

    tax, transfer = 0.0, None
    if terms.transfer_tax is not None:
        tax, transfer = tax_at(terms.transfer_tax, price,
                               first_time_buyer=terms.first_time_buyer,
                               purchase_costs=stated,
                               nominal_price=price * nominal_level)
    cash_costs = stated + tax

    if pile is not None:
        down = pile - cash_costs
    if terms.premium is None:
        return Closing(None if down is None else down + additions, cash_costs,
                       terms.financed_purchase_costs, (transfer, None))
    down, cash_costs, financed, insurance = insure(
        terms.premium, terms.name,
        initial_value=price,
        down_payment=None if down is None else down + additions,
        cash_available=None if pile is None else pile + additions,
        purchase_costs=cash_costs,
        financed_purchase_costs=terms.financed_purchase_costs,
        mortgage_term_years=terms.mortgage_term_years,
    )
    return Closing(down, cash_costs, financed, (transfer, insurance))
