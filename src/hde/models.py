"""
Domain models for the condo vs house cost analysis engine.

This module defines all the dataclasses used to represent parameters,
configurations, and results throughout the simulation.
"""

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict, FrozenSet, List, Literal, Mapping, Optional, Tuple

import numpy as np
import numpy.typing as npt

from .money import money
from .anchors import ANCHORS
from .land_transfer_tax import LandTransferTax
from .mortgage_insurance import MortgageInsurance
from .pv import pv_to_monthly_savings
from .rate_paths import LoadedRatePaths
from .rates import ConvertedRate
from .sources import SourceEcho
from .tax_treatment import TaxParams

if TYPE_CHECKING:
    from .wait import WaitPlan


@dataclass
class RecurringOtherCost:
    """
    Represents a recurring cost beyond base fees/maintenance.
    
    Examples: property insurance, property taxes, landscaping service, etc.
    
    Attributes:
        name: Descriptive name for the cost
        annual_amount: Annual cost in year 1 (base year)
        escalation_rate: Annual growth rate (0.0 = no growth)
    """
    name: str
    annual_amount: float
    escalation_rate: float = 0.0
    # Optional deterministic real escalation; stochastic piece lives in SimulationParams.other_cost_vol


@dataclass
class MarketScenario:
    """
    S4b Slot 1 — reference to a demoflow ScenarioPrior artifact (demoflow spec §7(a)).

    Attributes:
        path: Path to the ScenarioPrior JSON file (whole-of-grid; loading filters
            rows to ``geography``).
        geography: Exact Geography string value to consume, e.g. "MTL_RMR".
    """
    path: str
    geography: str


@dataclass
class PriceShockParams:
    """
    S4b Slot 3 — price-drawdown channel parameters (default-off).

    The channel fires per year with probability
    ``annual_hazard × drawdown_weight_tilt(current band row)`` (tilt comes from
    the loaded ScenarioPrior; 1.0 = neutral when no prior is loaded).
    """
    annual_hazard: float = 0.0      # P(price drawdown begins this year)
    # TREB 1989–96: −27.6% nominal peak-trough (≈ −39.4% real); channel default-off
    severity_mean: float = ANCHORS["price_shock.severity_mean"].value
    # calibrated dispersion, not independently sourced — see anchors.py rationale
    severity_vol: float = ANCHORS["price_shock.severity_vol"].value


class InputError(Exception):
    """Fail-loud refusal of a semantically invalid engine input (e.g. composing
    a REAL-terms ScenarioPrior into a nominal-mode run)."""
    pass


@dataclass
class EventConfig:
    """
    Configuration for a one-time event (e.g., roof replacement, HVAC, special assessment).
    
    Supports both deterministic (expected_year) and stochastic timing (timing_std_years)
    as well as hazard-based timing models.
    
    Attributes:
        name: Descriptive name for the event
        base_cost: Expected cost of the event
        expected_year: The "typical" year when the event occurs (deterministic baseline)
        timing_std_years: Standard deviation for timing jitter in Monte Carlo (0.0 = no jitter)
        min_year: Earliest year the event can occur (default: 1)
        max_year: Latest year the event can occur (None = analysis horizon)
        cost_vol: Volatility for cost in Monte Carlo (std dev of normal shock, 0.0 = no randomness)
        timing_model: "jitter" (default) or "hazard"
        hazard_base: Base annual hazard (probability of occurrence) starting at hazard_start_year
        hazard_growth: Additional hazard added per year after hazard_start_year
        hazard_start_year: Year when hazard-based timing begins
        cost_distribution: Distribution used for cost shocks ("lognormal" default to avoid negatives)
    """
    name: str
    base_cost: float
    expected_year: int
    timing_std_years: float = 0.0
    min_year: int = 1
    max_year: Optional[int] = None
    cost_vol: float = 0.0
    timing_model: Literal["jitter", "hazard"] = "jitter"
    hazard_base: float = 0.0  # Annual hazard at hazard_start_year
    hazard_growth: float = 0.0  # Incremental hazard per year after hazard_start_year
    hazard_start_year: int = 1
    cost_distribution: Literal["normal", "lognormal"] = "lognormal"

    def fire_window(self, years: int) -> Tuple[int, int]:
        """The first and last year of the window the futures fire this event
        in: its stated window inside the horizon, and for hazard timing no
        earlier than the hazard's start. Empty when the first year is past the
        last."""
        first = max(1, self.min_year)
        if self.timing_model == "hazard":
            first = max(first, self.hazard_start_year)
        last = years if self.max_year is None else min(self.max_year, years)
        return first, last

    def hazard_schedule(self, years: int) -> List[Tuple[int, float]]:
        """(year, annual hazard clamped to [0, 1]) for every year of the fire
        window: the one schedule the futures draw from and the read-back and
        the loader read. Each year's hazard is summed in decimal from the
        figures as typed, so 0.1 + 0.3 × 3 is 1, not the float 1 − 2⁻⁵³."""
        start = max(1, self.hazard_start_year)
        first, last = self.fire_window(years)
        base, growth = (Decimal(repr(float(self.hazard_base))),
                        Decimal(repr(float(self.hazard_growth))))
        return [(t, float(min(max(base + growth * max(0, t - start), Decimal(0)), Decimal(1))))
                for t in range(first, last + 1)]

    def hazard_fire_facts(self, years: int) -> Tuple[float, Optional[int]]:
        """(the probability the event fires within the horizon, the first year
        by which that probability reaches one half — None when it never does),
        from `hazard_schedule`. The probability is exactly 0 or 1 only when the
        schedule makes it so, not when a float loses the difference."""
        schedule = self.hazard_schedule(years)
        survive = 1.0
        half: Optional[int] = None
        for year, hazard in schedule:
            survive *= 1.0 - hazard
            if half is None and 1.0 - survive >= 0.5:
                half = year
        p = 1.0 - survive
        if p >= 1.0 and all(hazard < 1.0 for _, hazard in schedule):
            p = math.nextafter(1.0, 0.0)
        elif p <= 0.0 and any(hazard > 0.0 for _, hazard in schedule):
            p = math.nextafter(0.0, 1.0)
        return p, half

    def fire_years(self, years: int) -> FrozenSet[int]:
        """For hazard timing, every year in which some future fires this event."""
        out: set = set()
        for year, hazard in self.hazard_schedule(years):
            if hazard > 0:
                out.add(year)
            if hazard >= 1.0:
                break
        return frozenset(out)


@dataclass
class CondoParams:
    """
    Parameters for condo ownership costs.
    
    Attributes:
        monthly_fee: Base monthly condo/HOA fee
        fee_escalation_rate: Annual growth rate for fees (0.0 = level fees)
        events: List of one-time events (e.g., special assessments)
        other_recurring_costs: Additional recurring costs beyond the monthly fee
        reserve_contribution_rate: Fraction of annual fees set aside for reserves each year
        reserve_initial_balance: Starting reserve balance
        reserve_growth_rate: Deterministic growth on reserves
    """
    monthly_fee: float
    # FP Canada 2026 PAG shelter 3.1% nominal ≈ 1.0% real is the upper reference; 0.0 = fees track inflation
    fee_escalation_rate: float = ANCHORS["condo.fee_escalation_rate"].value
    events: List[EventConfig] = field(default_factory=list)
    other_recurring_costs: List[RecurringOtherCost] = field(default_factory=list)
    reserve_contribution_rate: float = 0.0  # Fraction of annual fees set aside each year
    reserve_initial_balance: float = 0.0
    reserve_growth_rate: float = 0.0  # Deterministic annual growth on reserve balance
    # --- S4a: condo as an owned, appreciating asset + capital structure ---
    initial_value: float = 0.0
    # neutral, uncited — no defensible universal real appreciation default (anchors.py)
    value_growth_rate: float = ANCHORS["condo.value_growth_rate"].value
    down_payment: Optional[float] = None
    # The cash pile the buyer brings, when stated instead of down_payment: the
    # loader nets purchase_costs out of it into down_payment (financed costs
    # ride the loan and are never netted). Kept on the params so the assumption
    # echo can show the netting rather than only its result.
    cash_available: Optional[float] = None
    mortgage_rate: Optional[float] = None  # the EFFECTIVE annual rate the level payment uses
    mortgage_term_years: Optional[int] = None
    # The rate as the config quoted it and the compounding it was quoted with
    # (2026-09-08): the loader converts a semi-annual quote once, (1 + r/2)^2 − 1,
    # into `mortgage_rate`; None when no rate was typed (a directly built spec).
    mortgage_rate_quoted: Optional[float] = None
    mortgage_rate_compounding: str = "semi_annual"
    all_cash: bool = False
    # WOWA 2026: seller-side commissions ≈ 4–5% + notary/discharge ⇒ 5% all-in
    selling_cost_rate: float = ANCHORS["condo.house.selling_cost_rate"].value
    purchase_costs: float = 0.0  # $ paid at purchase (closing costs), year 0, outside the affordability ratio
    financed_purchase_costs: float = 0.0  # $ rolled into the loan principal (e.g. a financed mortgage-insurance premium)
    # --- Round 7: the insured mortgage, derived in the loader ---
    # `province` picks the provincial tax on the premium (stated on the option,
    # else the top-level default — an Ottawa-vs-Gatineau config prices two
    # provinces at once). `mortgage_insurance` is what the loader derived: the
    # tier, the financed premium and the cash tax. When it is present the
    # premium is already inside financed_purchase_costs, so nothing downstream
    # changes; the assumption echo reads the record to say what was computed.
    province: Optional[str] = None
    # The city stated beside it (`montreal` / `toronto`, normalised lower). The
    # transfer-tax schedule reads it; it also places the option in a province
    # when no `province` is stated (land_transfer_tax.option_province).
    municipality: Optional[str] = None
    mortgage_insurance: Optional[MortgageInsurance] = None
    # What the loader derived from the transfer-tax schedule. The dollars are
    # already inside `purchase_costs` (and so already netted out of
    # `cash_available`), so nothing downstream prices it again; this record is
    # the read-back's evidence — which schedules charged, and what a
    # first-time-buyer rebate took off.
    land_transfer_tax: Optional[LandTransferTax] = None
    # The user's assertion that they qualify as a first-time buyer (2026-09-05):
    # the transfer-tax rebate reads the raw flag itself; this copy is what the
    # `tax:` block's FHSA refunds and Home Buyers' Plan withdrawal attach to.
    first_time_buyer: bool = False

    @property
    def purchase_credit(self) -> float:
        """Québec's first-time-buyer credit, cash in year 0 (the transfer-tax
        record's; 0 where it is not in play). It is not in `purchase_costs`:
        it never joins the down payment."""
        return self.land_transfer_tax.credit if self.land_transfer_tax is not None else 0.0

    # --- S4b Slot 3: price-drawdown channel (default None = off) ---
    price_shock: Optional[PriceShockParams] = None
    # --- The renewal ladder (slice 1, docs/specs/2026-09-03-mortgage-renewal-risk.md) ---
    # The RATE contract's length in years — the Canadian "term", not
    # `mortgage_term_years`, which is the amortization. None keeps today's
    # behaviour: one rate held for the whole amortization, and a warning says so.
    mortgage_renewal_years: Optional[int] = None
    # The EFFECTIVE annual rate charged at each renewal, in order. The user's
    # own figures: there is no anchor and no forward curve behind them, and a
    # short list carries its LAST rate forward.
    mortgage_renewal_rates: Optional[List[float]] = None
    # Those rates as the config quoted them, before the compounding conversion
    # `mortgage_rate` gets — a renewal rate is the same class of contract rate,
    # so it is converted the same way and the read-back shows both figures.
    mortgage_renewal_rates_quoted: Optional[List[float]] = None


@dataclass
class HouseParams:
    """
    Parameters for house ownership costs.
    
    Attributes:
        initial_value: House value at year 0 (used for maintenance calculation)
        value_growth_rate: Annual growth rate of house value (for maintenance calculation)
        annual_maintenance_rate: Annual maintenance as a fraction of house value
        events: List of one-time events (e.g., roof, HVAC, plumbing)
        other_recurring_costs: Additional recurring costs beyond maintenance
        maintenance_curve: Optional (year, rate) points for age/condition curve; interpolated annually
    """
    initial_value: float
    # neutral, uncited — no defensible universal real appreciation default (anchors.py)
    value_growth_rate: float = ANCHORS["house.value_growth_rate"].value
    # neutral, uncited — 0.0 = no maintenance modelled; the echo + a warning say so (anchors.py)
    annual_maintenance_rate: float = ANCHORS["house.annual_maintenance_rate"].value
    events: List[EventConfig] = field(default_factory=list)
    other_recurring_costs: List[RecurringOtherCost] = field(default_factory=list)
    maintenance_curve: List[Tuple[int, float]] = field(default_factory=list)  # (year, rate) pairs sorted by year
    # --- S4a capital structure (net-wealth model) ---
    down_payment: Optional[float] = None
    # The cash pile the buyer brings, when stated instead of down_payment: the
    # loader nets purchase_costs out of it into down_payment (financed costs
    # ride the loan and are never netted). Kept on the params so the assumption
    # echo can show the netting rather than only its result.
    cash_available: Optional[float] = None
    mortgage_rate: Optional[float] = None  # the EFFECTIVE annual rate the level payment uses
    mortgage_term_years: Optional[int] = None
    # The rate as the config quoted it and the compounding it was quoted with
    # (2026-09-08): the loader converts a semi-annual quote once, (1 + r/2)^2 − 1,
    # into `mortgage_rate`; None when no rate was typed (a directly built spec).
    mortgage_rate_quoted: Optional[float] = None
    mortgage_rate_compounding: str = "semi_annual"
    all_cash: bool = False
    # WOWA 2026: seller-side commissions ≈ 4–5% + notary/discharge ⇒ 5% all-in
    selling_cost_rate: float = ANCHORS["condo.house.selling_cost_rate"].value
    purchase_costs: float = 0.0  # $ paid at purchase (closing costs), year 0, outside the affordability ratio
    financed_purchase_costs: float = 0.0  # $ rolled into the loan principal (e.g. a financed mortgage-insurance premium)
    # --- Round 7: the insured mortgage, derived in the loader ---
    # `province` picks the provincial tax on the premium (stated on the option,
    # else the top-level default — an Ottawa-vs-Gatineau config prices two
    # provinces at once). `mortgage_insurance` is what the loader derived: the
    # tier, the financed premium and the cash tax. When it is present the
    # premium is already inside financed_purchase_costs, so nothing downstream
    # changes; the assumption echo reads the record to say what was computed.
    province: Optional[str] = None
    # The city stated beside it (`montreal` / `toronto`, normalised lower). The
    # transfer-tax schedule reads it; it also places the option in a province
    # when no `province` is stated (land_transfer_tax.option_province).
    municipality: Optional[str] = None
    mortgage_insurance: Optional[MortgageInsurance] = None
    # What the loader derived from the transfer-tax schedule. The dollars are
    # already inside `purchase_costs` (and so already netted out of
    # `cash_available`), so nothing downstream prices it again; this record is
    # the read-back's evidence — which schedules charged, and what a
    # first-time-buyer rebate took off.
    land_transfer_tax: Optional[LandTransferTax] = None
    # The user's assertion that they qualify as a first-time buyer (2026-09-05):
    # the transfer-tax rebate reads the raw flag itself; this copy is what the
    # `tax:` block's FHSA refunds and Home Buyers' Plan withdrawal attach to.
    first_time_buyer: bool = False

    @property
    def purchase_credit(self) -> float:
        """Québec's first-time-buyer credit, cash in year 0 (the transfer-tax
        record's; 0 where it is not in play). It is not in `purchase_costs`:
        it never joins the down payment."""
        return self.land_transfer_tax.credit if self.land_transfer_tax is not None else 0.0

    # --- S4b Slot 3: price-drawdown channel (default None = off) ---
    price_shock: Optional[PriceShockParams] = None
    # --- The renewal ladder (slice 1, docs/specs/2026-09-03-mortgage-renewal-risk.md) ---
    # The RATE contract's length in years — the Canadian "term", not
    # `mortgage_term_years`, which is the amortization. None keeps today's
    # behaviour: one rate held for the whole amortization, and a warning says so.
    mortgage_renewal_years: Optional[int] = None
    # The EFFECTIVE annual rate charged at each renewal, in order. The user's
    # own figures: there is no anchor and no forward curve behind them, and a
    # short list carries its LAST rate forward.
    mortgage_renewal_rates: Optional[List[float]] = None
    # Those rates as the config quoted them, before the compounding conversion
    # `mortgage_rate` gets — a renewal rate is the same class of contract rate,
    # so it is converted the same way and the read-back shows both figures.
    mortgage_renewal_rates_quoted: Optional[List[float]] = None


@dataclass
class SimulationParams:
    """
    Parameters controlling the simulation.
    
    Attributes:
        years: Analysis horizon in years
        discount_rate: Discount rate for PV calculations (nominal or real per EconomicParams)
        num_sims: Number of Monte Carlo simulations
        random_seed: Seed for reproducible random number generation
        house_maintenance_vol: Volatility (std dev) for house maintenance costs
        condo_fee_vol: Volatility (std dev) for condo fee costs
        other_cost_vol: Volatility of the year-to-year change in each
            other_recurring_costs line, on EVERY option including the renter's
            (one meaning, 2026-09-21). One shock per year per line, compounding
            on the carried amount, so the level's spread grows as vol*sqrt(t)
        corr_inflation_house: Correlation between inflation shock and house maintenance shock
        corr_inflation_condo: Correlation between inflation shock and condo fee shock
        corr_inflation_other: Correlation between inflation shock and other cost shock,
            on all three options' other_recurring_costs lines
        corr_inflation_event_cost: Correlation between inflation shock and event cost shock
        shock_model: "lognormal" (default) or "normal" for multiplicative shocks
        value_growth_vol: Annual volatility of the home's value growth. Applied to
            the value track the way the cost vols are applied to theirs, from ONE
            draw per year shared by the condo and the house: a path has one
            housing market, not one per option. Default 0 — the home's value then
            moves only by its growth rate and, if wired, the price_shock crash
            channel. No anchor ships with it: a defensible figure needs a
            published Canadian price series with a stated window, and inventing
            one would breach the honesty contract
            (docs/specs/2026-09-21-one-world-simulation.md §3).
    """
    years: int
    discount_rate: float = ANCHORS["simulation.discount_rate"].value
    num_sims: int = 10_000
    random_seed: int = 42
    house_maintenance_vol: float = 0.0
    condo_fee_vol: float = 0.0
    other_cost_vol: float = 0.0
    corr_inflation_house: float = 0.0
    corr_inflation_condo: float = 0.0
    corr_inflation_other: float = 0.0
    corr_inflation_event_cost: float = 0.0
    shock_model: Literal["lognormal", "normal"] = "lognormal"
    rent_escalation_vol: float = 0.0
    investment_return_vol: float = 0.0
    value_growth_vol: float = 0.0


@dataclass
class EconomicParams:
    """
    Economic assumptions for the analysis.
    
    In v1, these are primarily documentary. The user is expected to provide
    consistent parameters (i.e., if mode is "real", discount_rate should be real).
    
    Attributes:
        mode: Whether parameters are in "nominal" or "real" terms
        inflation_rate: Expected inflation rate (used if mode == "nominal")
        inflation_vol: Volatility for annual inflation shock (used for correlation)
    """
    mode: Literal["nominal", "real"] = "real"
    # real-mode inert value; nominal-mode planning figure lives in anchors.py (2.1%)
    inflation_rate: float = ANCHORS["economic.inflation_rate"].value
    inflation_vol: float = 0.0


# ----- S3 Input Types -----

@dataclass
class PayDropEvent:
    """A one-time income shock event."""
    year: int
    magnitude: float        # fraction of income retained (0.8 = 20% cut)
    year_jitter_std: float = 0.0
    magnitude_vol: float = 0.0


@dataclass
class RentParams:
    """Parameters for the rent option.

    `reset_hazard` and `reset_to_monthly_rent` are the renter's side of the tail
    the owned side has had since S4b. The owned options carry a price-crash
    channel; rent could only ever drift smoothly, so the model handed the owner
    a crash and the renter nothing, which is not neutral between them. The
    asymmetry bites hardest exactly where the engine already anchors the
    continuing-tenant protection: a long-tenure tenant far below market whose
    real exposure is the day the tenancy ends
    (docs/specs/2026-09-21-one-world-simulation.md §4).

    Both are opt-in and neither is defaulted or anchored. The market rent is a
    fact the household possesses — they know roughly what a comparable unit
    asks — and the hazard is a fact nobody possesses, so the engine refuses to
    guess either and requires them together.

    The central line prices the expected rent these two imply, on `rent_pv` only
    (`deterministic.expected_rent_for`); the futures draw the reset.
    """
    monthly_rent: float
    # FP Canada 2026 PAG shelter-cost growth 3.1% − 2.1% inflation = 1.0% real
    rent_escalation_rate: float = ANCHORS["rent.rent_escalation_rate"].value
    invested_down_payment: float = 0.0
    # FP Canada 2026 PAG 60/40 ≈ 5.1% nominal − 2.1% = 3.0% real
    investment_return_rate: float = ANCHORS["rent.investment_return_rate"].value
    events: List[EventConfig] = field(default_factory=list)
    other_recurring_costs: List[RecurringOtherCost] = field(default_factory=list)
    # Annual probability the tenancy ends and rent resets to market. Opt-in,
    # unanchored; requires reset_to_monthly_rent (config validation pairs them).
    reset_hazard: float = 0.0
    # The monthly asking rent of a comparable unit TODAY. When the reset fires
    # in year k the tenant moves onto the market track, which carries this
    # figure forward to year k — a reset in year 8 lands on year 8's market
    # rent, not today's.
    reset_to_monthly_rent: Optional[float] = None
    # The rate the MARKET track grows at, which is not the rate the tenant's
    # own rent grows at. The engine's own anchor says so: `rent_escalation_rate`
    # defaults to the FP Canada shelter projection (1.0% real), and its
    # rationale records that a Québec continuing tenant renews at the TAL base
    # rate — the 3-year CPI average, ≈ 0.0% real — because landlords pass
    # through only ~21% of market movements at renewal. So a sitting tenant
    # correctly sets their own escalation near zero, and escalating the market
    # track at that same rate would say market rents are frozen for the whole
    # horizon. That understates exactly the exposure this channel exists to
    # price. Defaults to the anchored shelter-projection figure, which is a
    # cited market rate rather than the user's protected one.
    reset_market_escalation_rate: float = ANCHORS["rent.rent_escalation_rate"].value
    # Living with family (docs/specs/2026-12-08-living-with-family.md): the
    # last year at home, Y. From year Y + 1 the renter pays the market track
    # (`reset_to_monthly_rent` carried forward), the lease reset at a known
    # year rather than a chance each year. None: one tenancy the whole stay.
    move_out_year: Optional[int] = None

    @property
    def step_year(self) -> Optional[int]:
        """The first year on the market track when it is known, Y + 1."""
        return None if self.move_out_year is None else self.move_out_year + 1


@dataclass
class IncomeParams:
    """Employment cash flow parameters for affordability modeling.

    `annual_income` is the gross figure the affordability ratio and the
    stretch's housing share divide by; None when only take-home pay is known,
    and then neither is computed. `monthly_take_home` is the user's own
    after-tax, after-deduction pay a month, today's dollars: the engine cannot
    compute it (bracket tax before credits, no payroll deductions), and money
    left each month reads it, carried on the same trajectory."""
    annual_income: Optional[float]
    # FP Canada 2026 PAG salary growth 3.1% − 2.1% inflation = 1.0% real
    income_growth_rate: float = ANCHORS["income.income_growth_rate"].value
    # Legacy GDS guideline 32% — below CMHC's 39% cap; hde's numerator is broader than PITH
    affordability_threshold: float = ANCHORS["income.affordability_threshold"].value
    pay_drop_events: List[PayDropEvent] = field(default_factory=list)
    monthly_take_home: Optional[float] = None


@dataclass
class ComparisonSpec:
    """Single input bundle for all comparison engines. Replaces the 4-tuple."""
    simulation: SimulationParams
    economic: EconomicParams
    condo: Optional[CondoParams] = None
    house: Optional[HouseParams] = None
    rent: Optional[RentParams] = None
    income: Optional[IncomeParams] = None
    # --- S4b Slot 1: demographic drift prior (default None = off) ---
    market_scenario: Optional[MarketScenario] = None
    # --- Audit U1: assumption keys whose values came from defaults, not user
    # YAML (dotted, e.g. 'rent.rent_escalation_rate'). Populated by the config
    # loader; empty when the spec is constructed directly. Pure provenance —
    # reports serialize it, engines never read it.
    defaults_applied: List[str] = field(default_factory=list)
    # --- Source classes (2026-09-03): who put each STATED value there — the
    # user, the assistant answering for them, or a cited anchor. Populated by
    # the config loader from the optional `sources:` block; empty when the spec
    # is constructed directly. Pure provenance — engines never read it.
    sources: Optional[SourceEcho] = None
    # --- Rates as quoted (2026-09-05): the convention the config's typed rates
    # were read under (`as_quoted`, the default, or a declared `real`) and every
    # typed rate the loader converted, with the figure as quoted and the figure
    # in use. The numeric fields above are always REAL; these say how they got
    # there. Populated by the loader; a spec constructed directly holds real
    # figures and converted nothing. Pure provenance — engines never read them.
    rates: str = "as_quoted"
    converted_rates: List[ConvertedRate] = field(default_factory=list)
    # --- The tax treatment of the two sides' money (2026-09-05): the opt-in
    # `tax:` block, resolved by the loader (docs/specs/2026-09-05-tax-treatment.md).
    # None = neither side taxed, every figure as before. Read by both engines
    # (the renter's after-tax growth, the owner's HBP repayment leg) and by the
    # read-back; a spec constructed directly leaves it None.
    tax: Optional[TaxParams] = None
    # --- A renewal-rate path file (docs/specs/2026-10-01-renewal-rate-path-file.md):
    # the `renewal_rates` block, loaded and priced against this config by the
    # loader. None = no file, every figure as before. A dataclass field, so
    # `dataclasses.replace` carries it into every copy of the spec.
    renewal_rate_paths: Optional[LoadedRatePaths] = None
    # --- Rent N years, then buy (2026-12-05): the resolved `wait:` plan
    # (`wait.WaitPlan`). None = no wait, every figure as before. The one home
    # of the plan: the deterministic engine and the Monte Carlo both read it.
    wait: Optional["WaitPlan"] = None


# ----- Result Dataclasses -----

@dataclass
class MonteCarloSummary:
    """
    Summary statistics for a Monte Carlo distribution.
    
    Attributes:
        mean: Mean of the distribution
        std: Standard deviation
        p5: 5th percentile
        p50: Median (50th percentile)
        p95: 95th percentile
    """
    mean: float
    std: float
    p5: float
    p50: float
    p95: float


# ----- S3 Result Types -----

# Breakdown key constants — drift protection when fields are renamed
CONDO_BREAKDOWN_KEYS: FrozenSet[str] = frozenset(
    {"purchase_costs_pv", "fee_pv", "events_pv", "other_pv", "reserve_pv",
     "downpayment_pv", "mortgage_pv", "terminal_equity_pv", "hbp_repayment_pv"}
)
HOUSE_BREAKDOWN_KEYS: FrozenSet[str] = frozenset(
    {"purchase_costs_pv", "maintenance_pv", "events_pv", "other_pv",
     "downpayment_pv", "mortgage_pv", "terminal_equity_pv", "hbp_repayment_pv"}
)
RENT_BREAKDOWN_KEYS: FrozenSet[str] = frozenset({"invested_capital_pv", "rent_pv", "events_pv", "other_pv", "invested_dp_benefit_pv"})


@dataclass
class OptionResult:
    """Per-option deterministic result.

    cash_year1 / principal_year1 (round-four evaluation 2026-09-02): the
    UNDISCOUNTED year-1 cash outlay (the affordability numerator: fees, tax,
    other costs, the full mortgage payment; rent for the renter) and the
    principal repaid in year 1 (payment − loan × rate; 0 without a mortgage).
    A sticker-cash reader takes the $/month PV equivalent as out-of-pocket;
    these two figures let the answer say what the cash gap is and that the
    PV win is equity at sale."""
    total_pv: float
    breakdown: Dict[str, float]  # keys defined by {CONDO,HOUSE,RENT}_BREAKDOWN_KEYS
    cash_year1: Optional[float] = None
    principal_year1: Optional[float] = None
    # owned: the expected change in value over year 1, initial_value × effective
    # growth (composed in nominal mode), or with a positive hazard
    # initial_value × ((1 + growth) × M(1) − 1), which can be negative; 0 for rent
    appreciation_year1: Optional[float] = None
    # True when appreciation_year1 is the second form, for the line that prints it
    appreciation_net_of_crash_loss: bool = False


def _against(
    value: float, threshold: float, *, decimals: int = 0, max_decimals: int = 4,
) -> Tuple[str, str]:
    """Render a measured quantity and the threshold it is judged against so the
    two never print as the same number when they are not the same number.

    2026-09-03 review: P(best) = 0.6499 printed "65% < 65% floor" — a sentence
    that contradicts itself, and the one place whole-percent rounding can
    mislead a reader into thinking a verdict was decided on a coin flip's worth
    of nothing. Precision escalates only when the two collide, so every clear
    case keeps the short form (81% ≥ 65%), and an exact tie still prints
    "65% ≥ 65%" — which is true, because the rule is ≥.
    """
    if value != threshold:
        d = decimals
        while d < max_decimals and f"{value:.{d}%}" == f"{threshold:.{d}%}":
            d += 1
        if d != decimals:
            return f"{value:.{d}%}", f"{threshold:.{d}%}"
    return f"{value:.{decimals}%}", f"{threshold:.0%}"


@dataclass
class AffordabilityReport:
    """Deterministic affordability layer."""
    annual_incomes: List[float]
    threshold: float
    rent_ratios: Optional[List[float]] = None
    condo_ratios: Optional[List[float]] = None
    house_ratios: Optional[List[float]] = None
    years_rent_exceeds: List[int] = field(default_factory=list)
    years_condo_exceeds: List[int] = field(default_factory=list)
    years_house_exceeds: List[int] = field(default_factory=list)
    # Rent now, buy later: the renter's ratio through its purchase year k,
    # then the owner's with the year-k loan's payment (`wait_cost_series`).
    # None on a run that prices no wait.
    wait_ratios: Optional[List[float]] = None
    years_wait_exceeds: List[int] = field(default_factory=list)
    wait_purchase_year: Optional[int] = None


@dataclass
class ComparisonDeterministicResult:
    """Per-option deterministic results + affordability + prior provenance."""
    condo: Optional[OptionResult] = None
    house: Optional[OptionResult] = None
    rent: Optional[OptionResult] = None
    income_report: Optional[AffordabilityReport] = None
    # S4b provenance: present only when a ScenarioPrior was loaded
    market_scenario: Optional[Dict[str, str]] = None
    # Rent N years, then buy: present only when the spec carries a wait. `wait`
    # is its OptionResult, ranked with the others; `wait_central` the central
    # line's `wait.CentralWait` (the record, the warnings, the read-back lines).
    wait: Optional[OptionResult] = None
    wait_central: Optional[Any] = None


@dataclass
class MonteCarloOptionResult:
    """Per-option MC result. The pvs array never crosses a surface boundary — only
    the MonteCarloSummary scalars are serialized."""
    pvs: npt.NDArray[np.float64]
    summary: MonteCarloSummary


@dataclass
class AffordabilityMCReport:
    """MC affordability layer."""
    threshold: float
    prob_rent_exceeds: Optional[float] = None
    prob_condo_exceeds: Optional[float] = None
    prob_house_exceeds: Optional[float] = None
    # Each path's wait at its own purchase year: renting through k, owning
    # from k+1; the renter throughout on a path that never buys.
    prob_wait_exceeds: Optional[float] = None


@dataclass
class ComparisonMonteCarloResult:
    """Per-option Monte Carlo results + P(option cheapest) + affordability MC."""
    condo: Optional[MonteCarloOptionResult] = None
    house: Optional[MonteCarloOptionResult] = None
    rent: Optional[MonteCarloOptionResult] = None
    prob_rent_cheapest: Optional[float] = None
    prob_condo_cheapest: Optional[float] = None
    prob_house_cheapest: Optional[float] = None
    affordability_mc: Optional[AffordabilityMCReport] = None
    # S4b provenance: present only when a ScenarioPrior was loaded
    market_scenario: Optional[Dict[str, str]] = None
    # The renewal-rate path file's row each path priced, by path index; None
    # with no file (docs/specs/2026-10-01-renewal-rate-path-file.md §4). An
    # index array, like a PV array, never crosses a surface boundary.
    renewal_rate_rows: Optional[np.ndarray] = None
    # Rent N years, then buy: present only when the run priced a wait.
    wait: Optional[MonteCarloOptionResult] = None
    prob_wait_cheapest: Optional[float] = None
    wait_paths: Optional["WaitPaths"] = None


@dataclass
class WaitPaths:
    """The wait's purchase on each path, by path index: the year k (−1 on a
    path that never buys), and at k the price, the pile, the target, the
    loan's opening rate and the path's own price level (its drawn inflation
    compounded to k in nominal mode, 1 in real mode) — NaN on a path that
    never buys, or an all-cash one for the rate. Arrays, like the PV arrays,
    never cross a surface boundary."""
    planned_year: int
    purchase_year: np.ndarray
    price: np.ndarray
    pile: np.ndarray
    target: np.ndarray
    opening_rate: np.ndarray
    level: np.ndarray

    @property
    def prob_late(self) -> float:
        """The share of paths that buy after the planned year."""
        return float(np.mean(self.purchase_year > self.planned_year))

    @property
    def prob_never(self) -> float:
        """The share of paths that never buy by the year before the horizon."""
        return float(np.mean(self.purchase_year < 0))


# ----- Verdict (2026-09-01) -----

@dataclass(frozen=True)
class Verdict:
    """
    The decision, computed ONCE and consumed by every surface (story headline,
    text report, --json): which option is cheapest, by how much versus the
    runner-up (the decision-relevant gap, never the costliest), and whether
    that gap is decisive under the rule that applied.

    state (ruled 2026-09-04): "option" | "tie" | "disagreement" — the three
        things a verdict can be. `option`: `best` wins, decisive under the
        rule. `tie`: not decisive, and the Monte Carlo majority (when there is
        one) is `best` itself — too close to call. `disagreement`: the
        deterministic central case and the Monte Carlo majority favour
        DIFFERENT options; the verdict names both with their figures and is
        never decisive. Served answers showed a table reading "rent, not
        decisive" beside a 66% house column — a state with no name gets
        softened into one side or the other. `decisive` ⇔ `state == "option"`.
    best: the deterministic winner, in every state.
    mc_best / mc_prob_best: the option Monte Carlo calls cheapest most often
        (the majority) and how often; both None without Monte Carlo or on a
        single-path run. An exact tie in probability sides with `best`, so
        `state` is `disagreement` only when another option is STRICTLY more
        often cheapest. On a disagreement `mc_prob_best` is the second figure
        every surface prints beside the margin.
    rule: "single_option" | "mc_floor" | "margin_band"
    reason: one sentence stating the rule, the measured quantity and the
        anchored threshold, e.g. "P(rent cheapest) = 81% ≥ 65% floor [hde verdict rule]";
        on a disagreement, both figures: "best guess says rent by $4,551
        (1.1% of rent PV); most futures say house (61% cheapest) — the two
        disagree, not decisive [hde verdict rule]".
    mc_mean_best: the option with the lowest Monte Carlo MEAN total PV when
        Monte Carlo ran with real uncertainty (None otherwise). When it
        differs from `best` — measured causes: rent-escalation convexity, a
        prior's drift, and sampling noise near a tie — `reason` says so with both
        means; "lowest expected cost" is then the mean, not `best`. A crash hazard
        alone is not a cause: the central line prices its mean.
    """
    best: str
    runner_up: Optional[str]
    margin_pv: float
    margin_frac: float
    monthly_equivalent: Optional[float]
    prob_best: Optional[float]
    decisive: bool
    state: str
    rule: str
    reason: str
    mc_mean_best: Optional[str] = None
    mc_best: Optional[str] = None
    mc_prob_best: Optional[float] = None


def gap_fraction(a: float, b: float) -> float:
    """The gap between two present values as a share of the cheaper one's
    magnitude, as the verdict's margin is measured (the ruled tie band is
    stated that way); a zero cheaper PV falls back to the dearer one's, and
    two zeros are no gap. One home: the verdict, the 20%-down sentence and
    the ranking all call it."""
    low, high = min(a, b), max(a, b)
    denom = abs(low) if low != 0 else abs(high)
    return (high - low) / denom if denom > 0 else 0.0


def compute_verdict(
    det: "ComparisonDeterministicResult",
    mc: Optional["ComparisonMonteCarloResult"] = None,
    *,
    years: int,
    discount_rate: float = 0.0,
    single_path: bool = False,
) -> Optional[Verdict]:
    """
    Decisiveness rule (ruled 2026-09-01; constants in anchors.py):
      - primary, when Monte Carlo ran with real uncertainty (``mc`` given and
        not ``single_path``) and carries a probability for the deterministic
        winner: decisive ⇔ P(best cheapest) ≥ verdict.prob_floor — unless
        another option is cheapest MORE often than `best`, which is a
        `disagreement` (ruled 2026-09-04): never decisive, both figures named;
      - fallback otherwise: decisive ⇔ margin / |best PV| ≥ verdict.tie_band.
    Returns None when no option is priced.
    """
    costs = {
        key: opt.total_pv
        for key, opt in (("condo", det.condo), ("house", det.house), ("rent", det.rent),
                         ("wait", det.wait))
        if opt is not None
    }
    if not costs:
        return None
    ranked = sorted(costs.items(), key=lambda kv: kv[1])
    best, best_pv = ranked[0]
    if len(ranked) == 1:
        return Verdict(best=best, runner_up=None, margin_pv=0.0, margin_frac=0.0,
                       monthly_equivalent=None, prob_best=None, decisive=True,
                       state="option", rule="single_option",
                       reason="only one option priced — nothing to compare")
    runner_up, runner_pv = ranked[1]
    margin = runner_pv - best_pv
    # Fraction of the WINNER's total PV (the ruled tie band is stated that way);
    # a zero winner PV (net wealth exactly offsetting cost) falls back to the
    # runner-up's magnitude so the ratio stays finite.
    margin_frac = gap_fraction(best_pv, runner_pv)
    monthly = (
        pv_to_monthly_savings(margin, discount_rate, years)
        if discount_rate > 0 and years > 0 else None
    )

    prob_best: Optional[float] = None
    probs: Dict[str, float] = {}
    means: Dict[str, float] = {}
    mc_mean_best: Optional[str] = None
    mc_best: Optional[str] = None
    if mc is not None and not single_path:
        prob_best = getattr(mc, f"prob_{best}_cheapest")
        probs = {k: p for k in costs if (p := getattr(mc, f"prob_{k}_cheapest")) is not None}
        if prob_best is not None:
            # The majority: the option cheapest most often. An exact tie sides
            # with the deterministic best — a disagreement needs another option
            # STRICTLY more often cheapest.
            mc_best = max(probs, key=lambda k: (probs[k] > prob_best, probs[k]))
        means = {k: getattr(mc, k).summary.mean for k in costs if getattr(mc, k) is not None}
        if means:
            mc_mean_best = min(means, key=lambda k: means[k])

    floor = ANCHORS["verdict.prob_floor"].value
    band = ANCHORS["verdict.tie_band"].value
    if prob_best is not None and mc_best != best:
        # Ruled 2026-09-04: the central case and the majority on different
        # sides is its own state, named with both figures — never one option
        # dressed as "not decisive", never a coin flip dressed as a win.
        decisive = False
        rule = "mc_floor"
        state = "disagreement"
        reason = (
            f"best guess says {best} by {money(margin)} ({margin_frac:.1%} of {best} PV); "
            f"most futures say {mc_best} ({probs[mc_best]:.0%} cheapest) — "
            f"the two disagree, not decisive [hde verdict rule]"
        )
    elif prob_best is not None:
        decisive = prob_best >= floor
        rule = "mc_floor"
        state = "option" if decisive else "tie"
        measured, threshold_txt = _against(prob_best, floor)
        reason = (
            f"P({best} cheapest) = {measured} {'≥' if decisive else '<'} "
            f"{threshold_txt} floor [hde verdict rule]"
        )
    else:
        decisive = margin_frac >= band
        rule = "margin_band"
        state = "option" if decisive else "tie"
        why = "single-path run, uncertainty inputs off" if single_path else "no Monte Carlo"
        measured, threshold_txt = _against(margin_frac, band, decimals=1)
        reason = (
            f"margin {measured} of {best} PV {'≥' if decisive else '<'} "
            f"{threshold_txt} tie band [hde verdict rule] ({why})"
        )
    if mc_mean_best is not None and mc_mean_best != best:
        reason += (f"; Monte Carlo mean favours {mc_mean_best} "
                   f"({money(means[mc_mean_best])} vs {money(means[best])})")
    return Verdict(best=best, runner_up=runner_up, margin_pv=margin, margin_frac=margin_frac,
                   monthly_equivalent=monthly, prob_best=prob_best, decisive=decisive,
                   state=state, rule=rule, reason=reason, mc_mean_best=mc_mean_best,
                   mc_best=mc_best, mc_prob_best=probs.get(mc_best) if mc_best else None)


def rent_gap_pv(costs: Mapping[str, float], owned: str) -> Optional[float]:
    """
    The tie headline's figure (spec A.11, ruled 2026-12-05): renting's PV less
    the dearer of buying now (`owned`) and waiting, when — and only when — those
    two are the two cheapest options in `costs`, sit inside the tie band of
    each other, and renting is clear of the band from each. None otherwise, so
    it is positive whenever present.

    Every gap is a fraction of the verdict's best PV — the cheapest option's
    |PV|, the runner-up's when that is 0 — as `compute_verdict` states its
    margin (ruled 2026-12-06), and "inside the band" is that rule's
    not-decisive (< band): renting at exactly the band from a buy option is
    clear of it. `costs` are best-guess PVs; which verdict leads is the
    caller's to say.
    """
    if not {owned, "wait", "rent"} <= set(costs):
        return None
    ranked = sorted(costs, key=lambda name: costs[name])
    if set(ranked[:2]) != {owned, "wait"}:
        return None
    band = ANCHORS["verdict.tie_band"].value
    best, runner = costs[ranked[0]], costs[ranked[1]]
    denom = abs(best) if best != 0 else abs(runner)

    def gap(a: str, b: str) -> float:
        return abs(costs[b] - costs[a]) / denom if denom > 0 else 0.0

    if gap(owned, "wait") >= band:
        return None
    if gap(owned, "rent") < band or gap("wait", "rent") < band:
        return None
    return costs["rent"] - max(costs[owned], costs["wait"])
