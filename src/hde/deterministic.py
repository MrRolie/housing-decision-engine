"""
Deterministic present value calculations for condo vs house costs.

This module provides functions for computing the present value of
ownership costs using deterministic (fixed) parameters, without
any randomness or Monte Carlo simulation.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .models import (
    CondoParams,
    HouseParams,
    SimulationParams,
    EconomicParams,
    EventConfig,
    RecurringOtherCost,
    ComparisonSpec,
    ComparisonDeterministicResult,
    OptionResult,
    InputError,
    AffordabilityReport,
    RentParams,
    IncomeParams,
    PayDropEvent,
    CONDO_BREAKDOWN_KEYS,
    HOUSE_BREAKDOWN_KEYS,
    RENT_BREAKDOWN_KEYS,
)
from .pv import (
    RenewalSegment,
    pv_single,
    pv_annuity,
    pv_growth_annuity,
    pv_recurring_with_escalation,
    pv_series,
    mortgage_payment,
    outstanding_balance,
    balance_at,
    payment_in_year,
    renewal_schedule,
)
from .tax_treatment import HbpLeg, RenterTerminal, TaxParams, hbp_repayment_leg, renter_terminal


def _effective_growth_rate(base_rate: float, econ: EconomicParams) -> float:
    """
    Combine user growth/escalation with inflation when operating in nominal mode.
    """
    if econ.mode == "nominal":
        return (1 + base_rate) * (1 + econ.inflation_rate) - 1
    return base_rate


def renter_terminal_for(spec: ComparisonSpec) -> Optional[RenterTerminal]:
    """The renter's capital at the horizon under the spec's `tax:` block (or
    untaxed without one) — the ONE computation the deterministic engine, the
    capital-spread warning and the `tax:` read-back line all read, so no surface
    can quote a return the engine did not use (2026-09-05). None without a rent
    option."""
    if spec.rent is None:
        return None
    r_inv = _effective_growth_rate(spec.rent.investment_return_rate, spec.economic)
    return renter_terminal(spec.rent.invested_down_payment, r_inv, spec.simulation.years,
                           spec.economic.mode, spec.economic.inflation_rate, spec.tax)


def hbp_leg_for(spec: ComparisonSpec, option_name: str) -> Optional[HbpLeg]:
    """The Home Buyers' Plan repayment leg for one owned option — priced at the
    renter's return, so the RRSP it rebuilds earns what the renter's does. None
    unless the block has an HBP and the option is a financed first-time purchase."""
    option = getattr(spec, option_name)
    tax = spec.tax
    if (tax is None or tax.hbp is None or option is None or not option.first_time_buyer
            or option.all_cash or spec.rent is None):
        return None
    r_inv = _effective_growth_rate(spec.rent.investment_return_rate, spec.economic)
    return hbp_repayment_leg(tax.hbp, r_inv, spec.simulation.discount_rate, spec.simulation.years,
                             spec.economic.mode, spec.economic.inflation_rate)


def hbp_repayment_pv_for(spec: ComparisonSpec, option_name: str) -> float:
    """`hbp_repayment_pv` for one owned option: the leg's net, 0.0 without one."""
    leg = hbp_leg_for(spec, option_name)
    return leg.net_pv if leg is not None else 0.0


def _require_valued_growth(effective_growth: float, label: str) -> None:
    """
    Reject an appreciation factor <= 0 before valuing terminal equity.

    ``value_N = initial_value * (1 + g) ** years``: when ``1 + g < 0`` the power
    flips sign by the parity of ``years``, producing garbage terminal equity
    (config validation rejects value_growth_rate <= -1; this is the defense for
    directly-constructed params that bypass config).
    """
    if 1 + effective_growth <= 0:
        raise ValueError(
            f"{label} value_growth_rate implies a non-positive appreciation factor "
            f"(1+g={1 + effective_growth:.4f}); growth <= -100% cannot be valued")


def _check_drop_path(drop_path: Optional[Sequence[float]], years: int) -> None:
    """A crash panel's multiplier carries one entry per year of the run."""
    if drop_path is not None and len(drop_path) != years:
        raise ValueError(
            f"drop_path has {len(drop_path)} entries for a {years}-year run")


def _loan_balance(loan: float, mortgage_rate: float, mortgage_term_years: int, year: int,
                  payment: float, segments: Optional[List[RenewalSegment]]) -> float:
    """The balance owed at the end of `year`: on the renewal ladder when the
    option has one, on the single-rate schedule otherwise. The one split the
    PV leg and the crash panel's underwater years both read."""
    if segments is None:
        return outstanding_balance(loan, mortgage_rate, mortgage_term_years, year, payment)
    return balance_at(segments, mortgage_term_years, loan, year)


def owned_balance(params, year: int) -> float:
    """The balance one owned option owes at the end of `year`, by exactly the
    split `_financing_pv` prices at the sale; 0.0 all-cash or without a
    mortgage block."""
    if getattr(params, "all_cash", False):
        return 0.0
    if (params.down_payment is None or params.mortgage_rate is None
            or params.mortgage_term_years is None):
        return 0.0
    loan = params.initial_value - params.down_payment + params.financed_purchase_costs
    payment = mortgage_payment(loan, params.mortgage_rate, params.mortgage_term_years)
    return _loan_balance(loan, params.mortgage_rate, params.mortgage_term_years, year,
                         payment, renewal_segments_for(params))


def _financing_pv(
    initial_value: float,
    down_payment: Optional[float],
    mortgage_rate: Optional[float],
    mortgage_term_years: Optional[int],
    all_cash: bool,
    selling_cost_rate: float,
    value_N: float,
    dr: float,
    n_years: int,
    financed_purchase_costs: float = 0.0,
    renewal_years: Optional[int] = None,
    renewal_rates: Optional[List[float]] = None,
) -> Tuple[float, float, float]:
    """
    (downpayment_pv, mortgage_pv, terminal_equity_pv) for an owned option.
    financed_purchase_costs (a financed mortgage-insurance premium) is added to
    the loan principal: it raises the level payment and the outstanding balance,
    never year-0 cash.

    With `renewal_years` + `renewal_rates` the loan runs the renewal ladder
    (slice 1, docs/specs/2026-09-03-mortgage-renewal-risk.md): the payment is
    re-solved over the remaining amortization at each renewal, so mortgage_pv is
    the sum of the segments' annuities and balance_N comes from the segment
    holding N. Without them the single-rate arithmetic runs unchanged, line for
    line — the ladder is a branch, never a rewrite of the path everyone else is
    already on.

    Fail-loud (strategic Mod 5): direct-construction callers that declare neither
    all_cash nor a complete mortgage block raise here, not compute silent garbage.
    """
    if not all_cash and (
        down_payment is None or mortgage_rate is None or mortgage_term_years is None
    ):
        raise ValueError(
            "owned option requires all_cash=True OR a full mortgage block "
            "(down_payment + mortgage_rate + mortgage_term_years)"
        )
    # Half a ladder prices nothing: a term with no rate has no figure to renew
    # at (none is anchored), a rate with no term has no year to renew in.
    if (renewal_years is None) != (renewal_rates is None):
        raise ValueError(
            "the renewal ladder needs both renewal_years and renewal_rates, got "
            f"renewal_years={renewal_years}, renewal_rates={renewal_rates}"
        )
    if renewal_years is not None and all_cash:
        raise ValueError(
            "an all_cash option has no rate contract to renew (renewal_years="
            f"{renewal_years})"
        )
    if all_cash:
        downpayment_pv = initial_value
        mortgage_pv = 0.0
        balance_N = 0.0
    else:
        # Fail-loud on impossible mortgage blocks that would otherwise compute
        # silent garbage: down_payment > initial_value drives the loan negative,
        # and mortgage_payment() returns 0.0 for non-positive principal.
        if not (0 <= down_payment <= initial_value):
            raise ValueError(
                f"owned option down_payment must be in [0, initial_value], "
                f"got down_payment={down_payment}, initial_value={initial_value}")
        if mortgage_rate < 0:
            raise ValueError(f"owned option mortgage_rate must be >= 0, got {mortgage_rate}")
        if mortgage_term_years <= 0:
            raise ValueError(f"owned option mortgage_term_years must be > 0, got {mortgage_term_years}")
        downpayment_pv = down_payment
        loan = initial_value - down_payment + financed_purchase_costs
        if renewal_years is None:
            payment = mortgage_payment(loan, mortgage_rate, mortgage_term_years)
            mortgage_pv = pv_annuity(payment, dr, min(n_years, mortgage_term_years))
            balance_N = _loan_balance(loan, mortgage_rate, mortgage_term_years, n_years,
                                      payment, None)
        else:
            # Each segment's payments are an annuity valued at the segment's
            # own start and discounted back from there; the horizon truncates
            # the last segment it reaches, exactly as min(N, A) did.
            segments = renewal_schedule(
                loan, [mortgage_rate, *renewal_rates], renewal_years, mortgage_term_years
            )
            mortgage_pv = 0.0
            for segment in segments:
                if segment.start_year > n_years:
                    break
                paid_years = min(segment.end_year, n_years) - segment.start_year + 1
                mortgage_pv += pv_single(
                    pv_annuity(segment.payment, dr, paid_years), dr, segment.start_year - 1
                )
            balance_N = _loan_balance(loan, mortgage_rate, mortgage_term_years, n_years,
                                      0.0, segments)
    equity_N = value_N * (1 - selling_cost_rate) - balance_N
    terminal_equity_pv = -pv_single(equity_N, dr, n_years)
    return downpayment_pv, mortgage_pv, terminal_equity_pv


def renewal_segments_for(params, rates: Optional[Sequence[float]] = None,
                         ) -> Optional[List["RenewalSegment"]]:
    """
    The renewal ladder for one owned option, or None when it declared no
    renewal term (today's single-rate mortgage) or has no mortgage to renew.

    The ONE builder every consumer reads, so the affordability ratio, the story
    curve and the PV leg cannot drift apart by re-deriving it.

    `rates` replaces the option's own effective renewal rates for one Monte
    Carlo path that drew a row of a renewal-rate path file
    (docs/specs/2026-10-01-renewal-rate-path-file.md §4); None prices the
    option's own ladder, which on a file run is the central row.
    """
    if getattr(params, "mortgage_renewal_years", None) is None:
        return None
    if getattr(params, "all_cash", False):
        return None
    if (params.down_payment is None or params.mortgage_rate is None
            or params.mortgage_term_years is None):
        return None
    loan = params.initial_value - params.down_payment + params.financed_purchase_costs
    renewal_rates = params.mortgage_renewal_rates if rates is None else rates
    return renewal_schedule(
        loan, [params.mortgage_rate, *renewal_rates],
        params.mortgage_renewal_years, params.mortgage_term_years,
    )


def mortgage_leg_pv(params, dr: float, n_years: int, laddered: bool = True) -> float:
    """The PV of one owned option's mortgage payments, by exactly the call the
    verdict made — `laddered=False` prices `mortgage_rate` throughout instead.

    A surface comparing the two reads the engine's own arithmetic rather than
    re-deriving it, so the comparison cannot drift from the figure it describes.
    """
    return _financing_pv(
        params.initial_value, params.down_payment, params.mortgage_rate,
        params.mortgage_term_years, params.all_cash, params.selling_cost_rate,
        0.0, dr, n_years, params.financed_purchase_costs,
        **(renewal_args_for(params) if laddered else {}),
    )[1]


def renewals_priced_inside(params, n_years: int) -> int:
    """How many of an option's renewals this run actually PRICES.

    `_financing_pv` stops at the first segment starting past the horizon, so a
    renewal beyond `n_years` reaches no payment, no balance and no PV. This is
    the ONE answer to "did the ladder reach this run", so no surface can report
    a step the verdict never saw (2026-09-21).
    """
    segments = renewal_segments_for(params)
    if not segments:
        return 0
    return sum(1 for segment in segments[1:] if segment.start_year <= n_years)


def renewal_args_for(params, rates: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """`_financing_pv`'s two renewal keywords for one owned option — empty when
    it declared no renewal term, so the single-rate path is reached by exactly
    the call it always was.

    `rates` overrides the option's own effective renewal rates with one path's
    row of a renewal-rate path file, cut to the option's own columns
    (docs/specs/2026-10-01-renewal-rate-path-file.md §4). None, today's call."""
    if getattr(params, "mortgage_renewal_years", None) is None:
        return {}
    if getattr(params, "all_cash", False):
        return {}
    return {"renewal_years": params.mortgage_renewal_years,
            "renewal_rates": (params.mortgage_renewal_rates if rates is None
                              else list(rates))}


def _maintenance_rate_for_year(house: HouseParams, year: int) -> float:
    """
    Return maintenance rate for a given year using an optional age/condition curve.
    """
    if not house.maintenance_curve:
        return house.annual_maintenance_rate

    # Find surrounding points for interpolation
    points = house.maintenance_curve
    if year <= points[0][0]:
        return points[0][1]
    if year >= points[-1][0]:
        return points[-1][1]

    for (y0, r0), (y1, r1) in zip(points[:-1], points[1:]):
        if y0 <= year <= y1:
            span = y1 - y0
            weight = (year - y0) / span
            return r0 + weight * (r1 - r0)

    return house.annual_maintenance_rate


def _event_year_deterministic(event: EventConfig, years: int) -> int:
    """
    Deterministic placement of events. For hazard-based events, fall back to expected_year.
    """
    year = event.expected_year
    if event.min_year:
        year = max(event.min_year, year)
    if event.max_year is not None:
        year = min(event.max_year, year)
    return max(1, min(year, years))


def _compute_events_pv(
    events: list[EventConfig],
    discount_rate: float,
    years: int,
) -> float:
    """
    Compute PV of one-time events using their expected_year (deterministic).

    Placement is `_event_year_deterministic` (expected_year clamped by
    min_year / max_year and the horizon) — the same rule the owned options,
    the affordability numerator, the story curves and the Monte Carlo use
    (review F3, 2026-09-02: this path ignored min/max_year).
    """
    total_pv = 0.0
    for event in events:
        year = _event_year_deterministic(event, years)
        total_pv += pv_single(event.base_cost, discount_rate, year)
    return total_pv


def _compute_other_recurring_pv(
    other_costs: list[RecurringOtherCost],
    discount_rate: float,
    years: int,
    econ: EconomicParams,
) -> float:
    """
    PV of other recurring costs (rent option): year-t cost = amount × (1+e)^t,
    with e composed with inflation in nominal mode exactly as the condo/house
    loops do (2026-09-01 — rent's other costs previously
    skipped inflation in nominal mode, unlike every other escalating flow).
    """
    total_pv = 0.0
    for cost in other_costs:
        total_pv += pv_recurring_with_escalation(
            cost.annual_amount,
            _effective_growth_rate(cost.escalation_rate, econ),
            discount_rate,
            years
        )
    return total_pv


def _compute_condo_option(
    condo: CondoParams,
    sim: SimulationParams,
    econ: EconomicParams,
    hbp_repayment_pv: float = 0.0,
    drop_path: Optional[Sequence[float]] = None,
    trace: Optional[List[float]] = None,
) -> OptionResult:
    """
    Compute the deterministic OptionResult for a condo.

    `drop_path` is a multiplier m(t), t = 1..years, on the home's value: a crash
    panel row's (`crash_panel.drop_path`) or the option's expected crash loss
    (`monte_carlo.expected_crash_path`). The sale value is multiplied by m(years),
    and nothing else a condo prices reads its value. None: today's call.

    `trace`, when a list is passed, receives each year's undiscounted
    non-financing outlay (fee + other costs + events − the reserve's coverage),
    years 1..N in order — the owner flows a later purchase takes over. The
    accumulations below are untouched by it.

    Preserves the exact year-by-year arithmetic of the original engine:
    per-year fee escalation, reserve accrual, and reserve coverage of events.

    Breakdown keys (CONDO_BREAKDOWN_KEYS):
      - fee_pv:     PV of escalating monthly fees
      - events_pv:  PV of one-time events (GROSS of reserve coverage)
      - other_pv:   PV of other recurring costs
      - reserve_pv: NEGATIVE PV of reserve coverage applied to events (offset)
      - hbp_repayment_pv: the Home Buyers' Plan repayment leg (tax_treatment;
                    0.0 without one) — the caller prices it (`hbp_repayment_pv_for`)

    total_pv = fee_pv + events_pv + other_pv + reserve_pv, which (because
    pv_single is linear) reproduces the original net-of-reserve total exactly.
    """
    discount_rate = sim.discount_rate
    fee_growth = _effective_growth_rate(condo.fee_escalation_rate, econ)
    reserve_growth = _effective_growth_rate(condo.reserve_growth_rate, econ)

    other_cost_growth = [
        _effective_growth_rate(c.escalation_rate, econ)
        for c in condo.other_recurring_costs
    ]

    event_years = {
        e.name: _event_year_deterministic(e, sim.years) for e in condo.events
    }

    condo_fee = condo.monthly_fee * 12
    reserve_balance = condo.reserve_initial_balance
    fee_pv = 0.0
    events_pv = 0.0      # gross of reserve coverage
    other_pv = 0.0
    reserve_pv = 0.0     # accumulated as negative offset

    for year in range(1, sim.years + 1):
        # Base fees and reserve accrual
        condo_fee *= (1 + fee_growth)
        reserve_balance *= (1 + reserve_growth)
        reserve_contribution = condo_fee * condo.reserve_contribution_rate
        reserve_balance += reserve_contribution
        fee_pv += pv_single(condo_fee, discount_rate, year)
        outlay = condo_fee

        # Other recurring costs
        for idx, rec_cost in enumerate(condo.other_recurring_costs):
            rec_growth = other_cost_growth[idx]
            amount = rec_cost.annual_amount * (1 + rec_growth) ** year
            other_pv += pv_single(amount, discount_rate, year)
            outlay += amount

        # Events: record gross cost, and the reserve coverage as a separate offset
        for event in condo.events:
            if event_years[event.name] == year:
                event_cost = event.base_cost
                covered = min(reserve_balance, event_cost)
                reserve_balance -= covered
                events_pv += pv_single(event_cost, discount_rate, year)
                reserve_pv -= pv_single(covered, discount_rate, year)
                outlay += event_cost - covered
        if trace is not None:
            trace.append(outlay)

    condo_value_growth = _effective_growth_rate(condo.value_growth_rate, econ)
    _require_valued_growth(condo_value_growth, "condo")
    value_N = condo.initial_value * (1 + condo_value_growth) ** sim.years
    _check_drop_path(drop_path, sim.years)
    if drop_path is not None:
        value_N *= drop_path[sim.years - 1]
    downpayment_pv, mortgage_pv, terminal_equity_pv = _financing_pv(
        condo.initial_value, condo.down_payment, condo.mortgage_rate,
        condo.mortgage_term_years, condo.all_cash, condo.selling_cost_rate,
        value_N, discount_rate, sim.years, condo.financed_purchase_costs,
        **renewal_args_for(condo),
    )
    total_pv = (fee_pv + events_pv + other_pv + reserve_pv
                + downpayment_pv + mortgage_pv + terminal_equity_pv
                + condo.purchase_costs - condo.purchase_credit + hbp_repayment_pv)
    breakdown = {
        # net of Québec's first-time-buyer credit, cash the same year
        "purchase_costs_pv": condo.purchase_costs - condo.purchase_credit,
        "fee_pv": fee_pv,
        "events_pv": events_pv,
        "other_pv": other_pv,
        "reserve_pv": reserve_pv,
        "downpayment_pv": downpayment_pv,
        "mortgage_pv": mortgage_pv,
        "terminal_equity_pv": terminal_equity_pv,
        "hbp_repayment_pv": hbp_repayment_pv,
    }
    assert set(breakdown.keys()) == CONDO_BREAKDOWN_KEYS
    return OptionResult(total_pv=total_pv, breakdown=breakdown)


def _compute_house_option(
    house: HouseParams,
    sim: SimulationParams,
    econ: EconomicParams,
    hbp_repayment_pv: float = 0.0,
    drop_path: Optional[Sequence[float]] = None,
    trace: Optional[List[float]] = None,
) -> OptionResult:
    """
    Compute the deterministic OptionResult for a house.

    `drop_path` is a multiplier m(t), t = 1..years, on the home's value: a crash
    panel row's or the option's expected crash loss. The sale value is multiplied
    by m(years) and year t's maintenance by m(t), since maintenance is a rate on
    the value the house has that year. None: today's call.

    `trace`, when a list is passed, receives each year's undiscounted
    non-financing outlay (maintenance + other costs + events), years 1..N in
    order — the owner flows a later purchase takes over. The accumulations
    below are untouched by it.

    Preserves the exact year-by-year arithmetic of the original engine:
    value growth, age/condition maintenance curve, events, and other costs.

    Breakdown keys (HOUSE_BREAKDOWN_KEYS):
      - maintenance_pv: PV of maintenance (value * maintenance-rate-for-year)
      - events_pv:      PV of one-time events
      - other_pv:       PV of other recurring costs
    """
    discount_rate = sim.discount_rate
    house_value_growth = _effective_growth_rate(house.value_growth_rate, econ)
    _require_valued_growth(house_value_growth, "house")
    _check_drop_path(drop_path, sim.years)

    other_cost_growth = [
        _effective_growth_rate(c.escalation_rate, econ)
        for c in house.other_recurring_costs
    ]

    event_years = {
        e.name: _event_year_deterministic(e, sim.years) for e in house.events
    }

    house_value = house.initial_value
    maintenance_pv = 0.0
    events_pv = 0.0
    other_pv = 0.0

    for year in range(1, sim.years + 1):
        # Maintenance baseline using age/condition curve
        if year > 1:
            house_value *= (1 + house_value_growth)
        maintenance_rate = _maintenance_rate_for_year(house, year)
        if drop_path is None:
            maint_amount = maintenance_rate * house_value
        else:
            maint_amount = maintenance_rate * (house_value * drop_path[year - 1])
        maintenance_pv += pv_single(maint_amount, discount_rate, year)
        outlay = maint_amount

        # Other recurring costs
        for idx, rec_cost in enumerate(house.other_recurring_costs):
            rec_growth = other_cost_growth[idx]
            amount = rec_cost.annual_amount * (1 + rec_growth) ** year
            other_pv += pv_single(amount, discount_rate, year)
            outlay += amount

        # Events
        for event in house.events:
            if event_years[event.name] == year:
                events_pv += pv_single(event.base_cost, discount_rate, year)
                outlay += event.base_cost
        if trace is not None:
            trace.append(outlay)

    value_N = house.initial_value * (1 + house_value_growth) ** sim.years
    if drop_path is not None:
        value_N *= drop_path[sim.years - 1]
    downpayment_pv, mortgage_pv, terminal_equity_pv = _financing_pv(
        house.initial_value, house.down_payment, house.mortgage_rate,
        house.mortgage_term_years, house.all_cash, house.selling_cost_rate,
        value_N, discount_rate, sim.years, house.financed_purchase_costs,
        **renewal_args_for(house),
    )
    total_pv = (maintenance_pv + events_pv + other_pv
                + downpayment_pv + mortgage_pv + terminal_equity_pv
                + house.purchase_costs - house.purchase_credit + hbp_repayment_pv)
    breakdown = {
        # net of Québec's first-time-buyer credit, cash the same year
        "purchase_costs_pv": house.purchase_costs - house.purchase_credit,
        "maintenance_pv": maintenance_pv,
        "events_pv": events_pv,
        "other_pv": other_pv,
        "downpayment_pv": downpayment_pv,
        "mortgage_pv": mortgage_pv,
        "terminal_equity_pv": terminal_equity_pv,
        "hbp_repayment_pv": hbp_repayment_pv,
    }
    assert set(breakdown.keys()) == HOUSE_BREAKDOWN_KEYS
    return OptionResult(total_pv=total_pv, breakdown=breakdown)


def expected_rent_for(rent: RentParams, years: int, econ: EconomicParams) -> List[float]:
    """The expected rent the central line prices, by year, for a `reset_hazard`
    above 0: `monte_carlo.expected_rent_series` at the config's two rates. A hazard
    with no market figure raises, as `run_monte_carlo` does: pricing no reset for a
    user who stated one is the failure the loader refuses too."""
    from .monte_carlo import expected_rent_series

    if rent.reset_to_monthly_rent is None:
        raise ValueError(
            "rent.reset_hazard is set but rent.reset_to_monthly_rent is None: state the "
            "monthly market rent, or leave reset_hazard at 0.")
    return expected_rent_series(
        rent.monthly_rent * 12, rent.reset_to_monthly_rent * 12,
        [_effective_growth_rate(rent.rent_escalation_rate, econ)] * years,
        [_effective_growth_rate(rent.reset_market_escalation_rate, econ)] * years,
        rent.reset_hazard, years)


def moved_out_rents(rent: RentParams, years: int, econ: EconomicParams) -> List[float]:
    """Year t's rent, t = 1..years, for a household living with family to
    `rent.move_out_year` Y: its own figure (0, or a contribution) on its own
    track through Y, then the apartment's on the market track from Y + 1,
    both tracks escalating from today exactly as `monte_carlo._pv_reset_series`
    prices a reset (docs/specs/2026-12-08-living-with-family.md)."""
    own = _effective_growth_rate(rent.rent_escalation_rate, econ)
    market = _effective_growth_rate(rent.reset_market_escalation_rate, econ)
    return [rent.monthly_rent * 12 * (1 + own) ** year if year < rent.step_year
            else rent.reset_to_monthly_rent * 12 * (1 + market) ** year
            for year in range(1, years + 1)]


def _compute_rent_option(
    rent: RentParams,
    sim: SimulationParams,
    econ: EconomicParams,
    tax: Optional[TaxParams] = None,
) -> OptionResult:
    """
    Compute the deterministic OptionResult for the rent option.

    Breakdown keys (RENT_BREAKDOWN_KEYS):
      - rent_pv:                 PV of escalating rent; with a `reset_hazard` above 0,
                                  of the expected rent (`expected_rent_for`)
      - events_pv:               PV of one-time events (e.g., moving costs)
      - other_pv:                PV of other recurring costs
      - invested_capital_pv:     the renter's invested capital, charged at year 0
                                  (undiscounted) exactly as the buyer's downpayment_pv
                                  is — the outlay half of the capital leg.
      - invested_dp_benefit_pv:  NEGATIVE PV of that capital's terminal value
                                  D(1+r_inv)^N/(1+dr)^N — the return half. Net capital
                                  term = D − D(1+r_inv)^N/(1+dr)^N: zero when the renter
                                  earns exactly the discount rate. (Before 2026-09-02 the
                                  outlay was never charged, biasing every verdict toward
                                  renting by exactly D — found by the user-model evaluation.)
    """
    dr = sim.discount_rate
    rent_escalation = _effective_growth_rate(rent.rent_escalation_rate, econ)

    annual_rent = rent.monthly_rent * 12
    if rent.reset_hazard > 0:
        rent_pv = pv_series(dict(enumerate(expected_rent_for(rent, sim.years, econ), start=1)), dr)
    elif rent.move_out_year is not None:
        rent_pv = pv_series(dict(enumerate(moved_out_rents(rent, sim.years, econ), start=1)), dr)
    else:
        rent_pv = pv_recurring_with_escalation(annual_rent, rent_escalation, dr, sim.years)
    events_pv = _compute_events_pv(rent.events, dr, sim.years)
    other_pv = _compute_other_recurring_pv(rent.other_recurring_costs, dr, sim.years, econ)

    refunds = tax.refunds if tax is not None else 0.0
    if rent.invested_down_payment > 0 or refunds > 0:
        # The renter's return is a REAL input like value_growth_rate: composed
        # with inflation in nominal mode (review F2, 2026-09-02 — it was used as
        # entered, handing the buyer a 2.1% spread in nominal mode).
        r_inv = _effective_growth_rate(rent.investment_return_rate, econ)
        # The capital's terminal value, discounted back to today. Under a `tax:`
        # block (2026-09-05) the taxable share compounds after tax, the FHSA
        # share is haircut for the renter's rollover, and the FHSA refunds join
        # the capital; without one this is D(1 + r_inv)^N exactly as before.
        terminal = renter_terminal(rent.invested_down_payment, r_inv, sim.years,
                                   econ.mode, econ.inflation_rate, tax)
        benefit = terminal.value / ((1 + dr) ** sim.years)
        invested_capital_pv = terminal.capital  # year-0 outlay, undiscounted (D + refunds)
    else:
        benefit = 0.0
        invested_capital_pv = rent.invested_down_payment
    invested_dp_benefit_pv = -benefit  # negative = reduces cost

    total_pv = rent_pv + events_pv + other_pv + invested_capital_pv + invested_dp_benefit_pv
    breakdown = {
        "rent_pv": rent_pv,
        "events_pv": events_pv,
        "other_pv": other_pv,
        "invested_capital_pv": invested_capital_pv,
        "invested_dp_benefit_pv": invested_dp_benefit_pv,
    }
    assert set(breakdown.keys()) == RENT_BREAKDOWN_KEYS
    return OptionResult(total_pv=total_pv, breakdown=breakdown)


def rent_flows(rent: RentParams, sim: SimulationParams, econ: EconomicParams) -> List[float]:
    """The renter's undiscounted outlay by year, 1..N: the rent (the expected
    rent with a `reset_hazard` above 0), the other recurring costs and the
    events at their best-guess years — year by year what `_compute_rent_option`
    prices in closed form, so a purchase made in year k can stop paying them
    after k."""
    rent_escalation = _effective_growth_rate(rent.rent_escalation_rate, econ)
    if rent.reset_hazard > 0:
        rents = list(expected_rent_for(rent, sim.years, econ))
    elif rent.move_out_year is not None:
        rents = moved_out_rents(rent, sim.years, econ)
    else:
        rents = [rent.monthly_rent * 12 * (1 + rent_escalation) ** year
                 for year in range(1, sim.years + 1)]
    growth = [_effective_growth_rate(c.escalation_rate, econ) for c in rent.other_recurring_costs]
    event_years = [_event_year_deterministic(e, sim.years) for e in rent.events]
    flows = []
    for year in range(1, sim.years + 1):
        outlay = rents[year - 1]
        for cost, g in zip(rent.other_recurring_costs, growth):
            outlay += cost.annual_amount * (1 + g) ** year
        for event, fired in zip(rent.events, event_years):
            if fired == year:
                outlay += event.base_cost
        flows.append(outlay)
    return flows


def _compute_income_trajectory(
    income: IncomeParams, years: int, econ: Optional[EconomicParams] = None,
) -> List[float]:
    """
    Year-by-year income. Pay-drop events apply at their year and persist
    (the cut is permanent: income compounds from the post-drop level).
    income_growth_rate is REAL; in nominal mode it is composed with inflation
    exactly as the cost numerator is, so the ratio does not drift on inflation.
    """
    growth = _effective_growth_rate(income.income_growth_rate, econ) if econ is not None else income.income_growth_rate
    trajectory: List[float] = []
    current = income.annual_income
    for t in range(years):
        year = t + 1
        for event in income.pay_drop_events:
            if event.year == year:
                current *= event.magnitude
        trajectory.append(current)
        if t < years - 1:
            current *= (1 + growth)
    return trajectory


def mortgage_payments_by_year(
    params, years: int, renewal_rates: Optional[Sequence[float]] = None,
) -> List[float]:
    """The owned option's mortgage payment in years 1..`years`, undiscounted:
    the level payment, stepped by a renewal ladder (spec §4), 0 once amortized
    and for an all-cash option. The affordability numerator's one home of it,
    which the wait's money left also reads to swap in its own loan."""
    if getattr(params, "all_cash", False) or (
            params.down_payment is None or params.mortgage_rate is None
            or params.mortgage_term_years is None):
        return [0.0] * years
    from .pv import mortgage_payment as _mortgage_payment
    loan = params.initial_value - params.down_payment + params.financed_purchase_costs
    payment = _mortgage_payment(loan, params.mortgage_rate, params.mortgage_term_years)
    term = params.mortgage_term_years
    segments = renewal_segments_for(params, renewal_rates)
    return [payment_in_year(segments, year) if segments is not None
            else (payment if year <= term else 0.0)
            for year in range(1, years + 1)]


def _annual_costs_for_option(
    option_type: str,
    params,
    sim: SimulationParams,
    econ: EconomicParams,
    rent_reset_year: Optional[int] = None,
    event_years: Optional[List[Optional[int]]] = None,
    renewal_rates: Optional[Sequence[float]] = None,
    drop_path: Optional[Sequence[float]] = None,
) -> List[float]:
    """
    Un-discounted annual housing cost by year, used for affordability ratios.

    `drop_path` is a crash panel row's multiplier m(t): it reaches only the
    house's maintenance, a rate on the year's value. None: today's call.

    `renewal_rates` is one Monte Carlo path's row of a renewal-rate path file,
    cut to this option's columns, and steps the payment as that path's PV leg
    does (docs/specs/2026-10-01-renewal-rate-path-file.md §4). None: the
    option's own ladder.

    `event_years` gives the year each of `params.events` fires on one Monte
    Carlo path, in list order (None: it never does). Omitted, each event is at
    its best-guess year.

    Note: these are nominal/undiscounted cash outflows (not PVs); they are
    divided by the year's income to form an affordability ratio.

    `rent_reset_year` is the year a tenancy ends on one Monte Carlo path, from
    `rent.reset_hazard`. From that year on the ratio is computed against the
    MARKET rent rather than this household's. It is None for the deterministic
    report, which draws nothing, and for every path of a run that does not wire
    the channel. A household living with family (`rent.move_out_year` Y) has
    its reset at a known year, Y + 1, on every path and in the report alike.

    Why it has to be here: this function is the one home for the affordability
    cost convention — year 1 carries no escalation, unlike the PV engine's
    series — so a reset applied anywhere else would drift from it. Before
    2026-09-21 the affordability channel read a single cost array for the whole
    run while income varied per path, which made `prob_rent_exceeds` report
    **0.0** on a config where the reset pushed the rent burden from 23.8% to
    70.3% of income against a 32% threshold on 998 of 1,000 paths.
    """
    mortgage = (mortgage_payments_by_year(params, sim.years, renewal_rates)
                if option_type in ("house", "condo") else [0.0] * sim.years)

    # Nominal mode composes inflation into every escalation, exactly as the PV
    # engine does (`econ` was accepted and ignored here,
    # so nominal-mode ratios silently omitted inflation).
    def _g(rate: float) -> float:
        return _effective_growth_rate(rate, econ)

    if option_type == "rent" and params.move_out_year is not None:
        rent_reset_year = params.step_year
    if event_years is None:
        event_years = [_event_year_deterministic(ev, sim.years) for ev in params.events]
    _check_drop_path(drop_path, sim.years)
    costs: List[float] = []
    for t in range(sim.years):
        year = t + 1
        mort_t = mortgage[t]
        ev_cost = sum(
            ev.base_cost for ev, fired in zip(params.events, event_years)
            if fired == year
        )
        other_cost = sum(
            c.annual_amount * ((1 + _g(c.escalation_rate)) ** t)
            for c in params.other_recurring_costs
        )
        if option_type == "condo":
            base = params.monthly_fee * 12 * ((1 + _g(params.fee_escalation_rate)) ** t)
            costs.append(base + ev_cost + other_cost + mort_t)
        elif option_type == "house":
            house_val = params.initial_value * ((1 + _g(params.value_growth_rate)) ** t)
            if drop_path is not None:
                house_val *= drop_path[t]
            maint_rate = _maintenance_rate_for_year(params, year)
            costs.append(house_val * maint_rate + ev_cost + other_cost + mort_t)
        elif option_type == "rent":
            # Both tracks escalate from the same base year, exactly as the two
            # tracks in `monte_carlo._pv_reset_series` do: a reset in year 8
            # lands on year 8's market rent, not today's figure.
            if (rent_reset_year is not None and year >= rent_reset_year
                    and params.reset_to_monthly_rent is not None):
                # The market track, at the market's own rate — see
                # `monte_carlo._pv_reset_series` for why the two differ.
                base = (params.reset_to_monthly_rent * 12
                        * ((1 + _g(params.reset_market_escalation_rate)) ** t))
            else:
                base = params.monthly_rent * 12 * ((1 + _g(params.rent_escalation_rate)) ** t)
            costs.append(base + ev_cost + other_cost)
    return costs


def wait_cost_series(renting: Sequence[float], owning: Sequence[float],
                     own_loan: Sequence[float], record: Any) -> List[float]:
    """The wait's housing cash costs in years 1..H, in the run's dollars: the
    renter's through its purchase year k, then the owned option's costs with
    the year-k loan's payment in place of buying now's own; the renter's
    throughout when it never buys (k None). The one splice, read by the
    central line (`series.wait_costs`) and by each Monte Carlo path with that
    path's own arrays and record."""
    k = record.purchase_year
    costs: List[float] = []
    for year in range(1, len(renting) + 1):
        if k is None or year <= k:
            costs.append(renting[year - 1])
        else:
            paid = record.loan_payments[year - k - 1] if record.loan_payments else 0.0
            costs.append(owning[year - 1] - own_loan[year - 1] + paid)
    return costs


def _compute_affordability_report(
    income: IncomeParams,
    spec: ComparisonSpec,
    drop_path: Optional[Sequence[float]] = None,
) -> AffordabilityReport:
    """
    Build the deterministic affordability report: an income trajectory plus,
    for each present option, the per-year cost/income ratio and the list of
    years where that ratio exceeds the affordability threshold.
    """
    incomes = _compute_income_trajectory(income, spec.simulation.years, spec.economic)
    threshold = income.affordability_threshold

    def ratios_and_exceeds(option_type, params):
        if params is None:
            return None, []
        costs = _annual_costs_for_option(
            option_type, params, spec.simulation, spec.economic,
            drop_path=drop_path if option_type == "house" else None,
        )
        ratios = [
            c / inc if inc > 0 else float("inf")
            for c, inc in zip(costs, incomes)
        ]
        exceeds = [t + 1 for t, r in enumerate(ratios) if r > threshold]
        return ratios, exceeds

    rent_ratios, years_rent = ratios_and_exceeds("rent", spec.rent)
    condo_ratios, years_condo = ratios_and_exceeds("condo", spec.condo)
    house_ratios, years_house = ratios_and_exceeds("house", spec.house)

    return AffordabilityReport(
        annual_incomes=incomes,
        threshold=threshold,
        rent_ratios=rent_ratios,
        condo_ratios=condo_ratios,
        house_ratios=house_ratios,
        years_rent_exceeds=years_rent,
        years_condo_exceeds=years_condo,
        years_house_exceeds=years_house,
    )


def compute_deterministic(
    spec: ComparisonSpec,
    *,
    drop_path: Optional[Sequence[float]] = None,
) -> ComparisonDeterministicResult:
    """
    Run deterministic PV analysis for all options present in the spec.

    Computes a per-option OptionResult (with PV breakdown) for each of condo,
    house, and rent that is present in the spec, plus an affordability report
    if income parameters are provided.

    An owned option with a positive `price_shock.annual_hazard` is priced at its
    own expected crash multiplier (`monte_carlo.expected_crash_path`), on the
    present-value lines only: the sale value and a house's maintenance.
    Affordability and year-1 cash stay crash-free, as the futures' affordability
    does (docs/specs/2026-11-04-central-expected-crash.md §1.4). A rent with a
    positive `reset_hazard` is priced at its expected rent, on `rent_pv` only (§4).

    Args:
        spec: ComparisonSpec bundling simulation/economic params and the
              optional condo/house/rent/income parameter sets.
        drop_path: a crash panel row's multiplier m(t) on the home's value,
              t = 1..years (`crash_panel.drop_path`), applied to both owned
              options (one market). None: the central case as always. Beside a
              positive hazard it raises: a stated drop on top of an expected
              loss is a figure nothing defines.

    Returns:
        ComparisonDeterministicResult with per-option results and an optional
        affordability report.

    Note:
        This function has no side effects and does not print anything.
        Use reporting helpers to generate human-readable output.
    """
    from .monte_carlo import expected_crash_path

    def value_multiplier(params) -> Optional[Sequence[float]]:
        expected = expected_crash_path(params.price_shock, spec.simulation.years)
        if drop_path is None:
            return expected
        if expected is not None:
            raise ValueError(
                "drop_path is a stated drop and an owned option's "
                "price_shock.annual_hazard is positive; the central line prices one "
                "or the other, never both")
        return drop_path

    # Both options are read before either is priced, so a house's hazard raises
    # on a config whose condo has none.
    condo_multiplier = value_multiplier(spec.condo) if spec.condo is not None else None
    house_multiplier = value_multiplier(spec.house) if spec.house is not None else None
    condo_result = (
        _compute_condo_option(spec.condo, spec.simulation, spec.economic,
                              hbp_repayment_pv_for(spec, "condo"), drop_path=condo_multiplier)
        if spec.condo is not None
        else None
    )
    house_result = (
        _compute_house_option(spec.house, spec.simulation, spec.economic,
                              hbp_repayment_pv_for(spec, "house"), drop_path=house_multiplier)
        if spec.house is not None
        else None
    )
    rent_result = (
        _compute_rent_option(spec.rent, spec.simulation, spec.economic, spec.tax)
        if spec.rent is not None
        else None
    )

    income_report = None
    if spec.income is not None and spec.income.annual_income is not None:
        income_report = _compute_affordability_report(spec.income, spec, drop_path)

    # Rent N years, then buy: the central line's wait, ranked with the others.
    wait_central = None
    if spec.wait is not None:
        if drop_path is not None:
            raise InputError(
                "wait: a stated drop path (the crash panel) is not priced beside a wait — "
                "the delayed purchase reads its own central value track")
        from .wait import central_wait
        wait_central = central_wait(spec, spec.wait)
        if income_report is not None:
            from .series import wait_costs
            costs = wait_costs(spec, wait_central.record)
            ratios = [c / inc if inc > 0 else float("inf")
                      for c, inc in zip(costs, income_report.annual_incomes)]
            income_report.wait_ratios = ratios
            income_report.years_wait_exceeds = [
                t + 1 for t, r in enumerate(ratios) if r > income_report.threshold]
            income_report.wait_purchase_year = wait_central.record.purchase_year

    # S4b: a loaded ScenarioPrior stamps its identity on the result payload
    # (its drift enters the Monte Carlo only; real in either mode — nominal
    # mode composes it with inflation like value_growth_rate).
    provenance = None
    if spec.market_scenario is not None:
        from .monte_carlo import _load_prior_if_any
        provenance = _load_prior_if_any(spec).provenance_block()

    # Year-1 cash and principal repaid, per option (see OptionResult).
    for option_type, params, result in (
        ("condo", spec.condo, condo_result), ("house", spec.house, house_result),
        ("rent", spec.rent, rent_result),
    ):
        if result is None:
            continue
        result.cash_year1 = _annual_costs_for_option(
            option_type, params, spec.simulation, spec.economic,
            drop_path=drop_path if option_type == "house" else None)[0]
        result.principal_year1 = _principal_repaid_year1(option_type, params)
        result.appreciation_year1 = (
            _expected_appreciation_year1(params, spec.economic)
            if option_type in ("condo", "house") else 0.0
        )
        result.appreciation_net_of_crash_loss = (
            option_type in ("condo", "house")
            and expected_crash_path(params.price_shock, 1) is not None
        )

    # The wait's year 1 is always a renting year (k >= 1): the renter's cash,
    # plus the saving it sets aside, which stays the household's own money.
    if wait_central is not None and rent_result is not None:
        wait_central.result.cash_year1 = rent_result.cash_year1 + wait_central.savings[0]
        wait_central.result.principal_year1 = 0.0
        wait_central.result.appreciation_year1 = 0.0

    return ComparisonDeterministicResult(
        condo=condo_result,
        house=house_result,
        rent=rent_result,
        income_report=income_report,
        market_scenario=provenance,
        wait=wait_central.result if wait_central is not None else None,
        wait_central=wait_central,
    )


def _expected_appreciation_year1(params, econ: EconomicParams) -> float:
    """The expected change in an owned option's value over year 1. With a positive
    hazard that is V₀((1+g)·M(1) − 1), which can be negative; `V₀·g·M(1)` is not it.
    The other branch stays because `(1 + g) − 1` is not `g` in floating point."""
    from .monte_carlo import expected_crash_path

    growth = _effective_growth_rate(params.value_growth_rate, econ)
    expected = expected_crash_path(params.price_shock, 1)
    if expected is None:
        return params.initial_value * growth
    return params.initial_value * ((1 + growth) * expected[0] - 1)


def _principal_repaid_year1(option_type: str, params) -> float:
    """Principal repaid in year 1 of a level-payment mortgage: payment − loan × rate
    (0 for rent, all-cash, or no mortgage block)."""
    if option_type not in ("house", "condo") or getattr(params, "all_cash", False):
        return 0.0
    if (params.down_payment is None or params.mortgage_rate is None
            or params.mortgage_term_years is None):
        return 0.0
    loan = params.initial_value - params.down_payment + params.financed_purchase_costs
    return mortgage_payment(loan, params.mortgage_rate, params.mortgage_term_years) - loan * params.mortgage_rate
