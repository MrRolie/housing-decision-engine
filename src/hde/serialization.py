"""Result + assumption serialization — THE typed core for agent-facing output.

One source of truth: the CLI's `--json` and any future
surface render from THESE functions, so no two surfaces can drift. The result
serializers were lifted from the retired MCP server (2026-08-26; the server
itself was removed 2026-09-01 — the CLI + repo-local skill is the only
surface); the assumption echo moved here from reporting.py (2026-09-01,
readiness plan A.1) so the text report, STORY.md footer and JSON document all
read one function. reporting.py re-exports `format_assumptions` for its callers.

Nothing here imports matplotlib: this module must stay importable by an agent
that only wants numbers.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import math
from importlib import metadata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .money import money, percent
from .anchors import (
    ANCHORS,
    REFRESH_PROCEDURE,
    REFRESH_SOURCES,
    _ECHO_ALIASES,
    Anchor,
    match_reference,
    match_reference_sum,
    nearest_reference,
    refresh_group_members,
    short_cite,
)
from .decomposition import (
    CHANNELS,
    DecompositionOutcome,
    DecompositionRefusal,
    LevelRow,
    RefusedSpread,
    ResolvedInteraction,
    ResolvedLevel,
    ResolvedShares,
    SpreadRegister,
    SpreadRow,
    StructuralZero,
    channel as dc_channel,
)
from .market_scenario import SCENARIOS, LoadedScenarioPrior
from .monte_carlo import (_load_prior_if_any, crash_hazard, crash_tilt, expected_crash_step,
                          expected_severity)
from .land_transfer_tax import option_province, purchase_costs_clause
from .mortgage_insurance import costs_before_premium_tax, financing_clause
from .models import (
    AffordabilityReport,
    ComparisonDeterministicResult,
    ComparisonMonteCarloResult,
    ComparisonSpec,
    EconomicParams,
    MonteCarloSummary,
    Verdict,
)
from .rate_paths import LoadedRatePaths
from .rates import ConvertedRate, converted_for, deflate, inflation_anchor_name
from .sources import SourceEcho, source_echo_to_dict, source_lines, stated_tag
from .unpriced import price_share_percent, threshold_percent
from .tax_treatment import (
    fhsa_clause, financing_additions, hbp_line, tax_line, tax_summary_line, tax_to_dict,
)
from .deterministic import (
    _event_year_deterministic, hbp_leg_for, renewal_segments_for, renewals_priced_inside,
    renter_terminal_for,
)


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------

def engine_version() -> str:
    """Installed package version, so a stored result records which defaults
    produced it (the anchors registry changes verdicts across versions)."""
    try:
        return metadata.version("housing-decision-engine")
    except metadata.PackageNotFoundError:  # pragma: no cover - source checkout without install
        return "unknown"


# ---------------------------------------------------------------------------
# Anchors (provenance records)
# ---------------------------------------------------------------------------

# Rates _effective_growth_rate composes with inflation in nominal mode (the
# spec keeps the REAL value; the PV engine and affordability numerator compose).
_COMPOSED_AT_COMPUTE = frozenset({
    "value_growth_rate", "fee_escalation_rate", "rent_escalation_rate",
    "investment_return_rate", "income_growth_rate",
})


def anchor_to_dict(anchor: Anchor) -> Dict[str, Any]:
    """Every field of one anchor, JSON-shaped (tuples become lists)."""
    doc = dataclasses.asdict(anchor)
    doc["band"] = list(anchor.band)
    doc["replaces"] = (
        {"value": anchor.replaces[0], "why": anchor.replaces[1]}
        if anchor.replaces is not None else None
    )
    doc["restatements"] = [{"value": value, "why": why}
                           for value, why in anchor.restatements]
    return doc


def anchors_to_dict() -> Dict[str, Dict[str, Any]]:
    """The whole registry — what `hde --print-anchors` prints."""
    return {name: anchor_to_dict(anchor) for name, anchor in ANCHORS.items()}


def refresh_plan(as_of: datetime.date) -> Dict[str, Any]:
    """The refresh work order — what `hde --refresh-plan` prints (board item 6,
    2026-09-22).

    One entry per publishing release that has a dated anchor, ranked by how
    soon its earliest figure stops being the figure. Each carries the release's
    own record (who publishes it, what the next edition is called, where it
    appears, when it was last checked and what was found) and the FULL anchor
    record of every member — `anchor_to_dict`, the same shape `--print-anchors`
    prints, never a second one.

    Members are split into `dated` and `undated_siblings` because the split is
    the thing a refresher must not get wrong: a rate carries no validity date
    because its source names no change to it, but it comes off the same page
    and is re-read in the same pass.

    Nothing here is stored twice. `days_remaining` and `lapsed` are derived
    from each anchor's own `valid_until` against `as_of`; `where_to_look`
    resolves the release's empty `url` to the URLs its dated anchors already
    cite, which is what an empty `url` MEANS.
    """
    groups = []
    for key, source in REFRESH_SOURCES.items():
        members = refresh_group_members(key)
        dated = [ANCHORS[n] for n in members if ANCHORS[n].valid_until]
        if not dated:
            continue
        earliest = min(a.valid_until for a in dated)
        expiry = datetime.date.fromisoformat(earliest)
        where = ([source.url] if source.url.strip()
                 else list(dict.fromkeys(a.url for a in dated if a.url)))
        groups.append({
            "group": key,
            "publisher": source.publisher,
            "edition": source.edition,
            "url": source.url,
            "where_to_look": where,
            "checked_on": source.checked_on,
            "found": source.found,
            "successor_published": source.successor_published,
            "valid_until": earliest,
            "days_remaining": (expiry - as_of).days,
            "lapsed": as_of > expiry,
            "dated": [anchor_to_dict(a) for a in dated],
            "undated_siblings": [anchor_to_dict(ANCHORS[n]) for n in members
                                 if not ANCHORS[n].valid_until],
        })
    groups.sort(key=lambda g: (g["valid_until"], g["group"]))
    return {
        "as_of": as_of.isoformat(),
        "procedure": list(REFRESH_PROCEDURE),
        "dated_anchors": sum(len(g["dated"]) for g in groups),
        "lapsed_anchors": sum(len(g["dated"]) for g in groups if g["lapsed"]),
        "groups": groups,
    }


# ---------------------------------------------------------------------------
# Assumption echo (audit U1) — text lines and the structured form
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Jurisdiction reference match (2026-09-03)
#
# The registry's jurisdiction tables are never applied by the engine, so the
# defaults echo — which cites what the engine SUPPLIED — can never reach them.
# Their trigger is the opposite one: the user supplied a figure, and it happens
# to BE a published figure. Then, and only then, the read-back names the source.
#
# Two lines are deliberately never matched. A rent option's tenant insurance is
# a different product from a homeowner's premium, and a mortgage-insurance line
# is not property insurance at all; borrowing either citation would be a false
# statement of provenance dressed as a helpful one.
# ---------------------------------------------------------------------------

_TAX_WORDS = ("property tax", "property taxes", "municipal tax", "taxe fonci",
              "taxe municipale", "taxes municipales")
_INSURANCE_WORDS = ("insurance", "assurance")
# A line naming one of these is some other product, whatever else it says.
_NOT_HOME_INSURANCE = ("mortgage", "hypothéc", "hypothec", "tenant", "renter", "locataire")
# The Québec school tax is a provincial levy, not the municipal rate.
_NOT_PROPERTY_TAX = ("school", "scolaire", "welcome", "bienvenue", "mutation")


def cost_family(cost_name: str) -> Optional[str]:
    """Which jurisdiction table a recurring-cost line belongs to, or None.

    Separators are normalised first: the repo's own examples write
    `property_tax` and `home_insurance`, and a matcher that only saw
    "property tax" would silently skip exactly the configs it ships with.
    The loader's coherence checks reuse this same test, so "a line named like
    property tax" means one thing across the engine.
    """
    low = cost_name.lower().replace("_", " ").replace("-", " ")
    if any(word in low for word in _NOT_PROPERTY_TAX):
        return None
    if any(word in low for word in _TAX_WORDS):
        return "property_tax."
    if any(word in low for word in _NOT_HOME_INSURANCE):
        return None
    if any(word in low for word in _INSURANCE_WORDS):
        return "home_insurance."
    return None


_SCHOOL_WORDS = ("school", "scolaire")


def school_tax_line(cost_name: str) -> bool:
    """True for a line that names the Québec school tax (`school tax`, `taxe
    scolaire`) — the levy a municipal rate leaves out, which is why the
    property-tax matcher above refuses these names."""
    low = cost_name.lower().replace("_", " ").replace("-", " ")
    return any(word in low for word in _SCHOOL_WORDS)


def _citations(family: str, probe: Optional[float]) -> Tuple[
    List[Anchor], List[Dict[str, Any]],
]:
    """The anchors cited for one cost line, and how they combine into a claim.

    Two shapes: `single` — one published figure equals the user's — and `sum`,
    a municipal property-tax rate plus its province's school rate, which is the
    bill a Québec owner actually pays. Singles are tried first; the sum is only
    consulted when nothing published equals the figure on its own, so a value
    that IS a published rate can never be re-explained as somebody's sum.

    Returns (anchors cited, in citation order and de-duplicated; the citation
    records). Both are empty when nothing agrees — the honest "no source for
    this", which is reported rather than hidden.
    """
    cited: List[Anchor] = []
    citations: List[Dict[str, Any]] = []
    for anchor in match_reference(family, probe):
        cited.append(anchor)
        citations.append({"kind": "single", "anchors": [anchor.name],
                          "total": anchor.value})
    if not citations:
        for pair in match_reference_sum(family, probe):
            citations.append({
                "kind": "sum",
                "anchors": [a.name for a in pair],
                "total": sum(a.value for a in pair),
            })
            cited.extend(a for a in pair if a not in cited)
    return cited, citations


def reference_matches(spec: ComparisonSpec) -> List[Dict[str, Any]]:
    """One entry per OWNED-option recurring cost that names a property tax or a
    home-insurance premium, with every jurisdiction anchor whose published
    figure equals it — alone, or summed with the school tax of its province.

    `matches` carries the full record of every anchor cited for the line, so a
    consumer that reads only that list still sees BOTH halves of a summed rate;
    `citations` says how they combine (`single` or `sum`), which is what the
    text line renders. Both are empty when nothing published agrees — reported,
    not hidden: an unmatched tax line is the honest "no source for this" the
    answer is required to say out loud. `province` is where the option sits
    (stated, or implied by its municipality; `None` when neither is given), so
    an unmatched Ontario tax line can say what an Ontario rate is levied on.


    `nearest` (2026-09-04) is set only on such an unmatched line: the published
    figure of the option's OWN province that the user's figure misses by no
    more than 2% (`anchors.nearest_reference`), with the signed gap — a hint
    that a rounded or mistyped copy of a published rate deserves a second
    look, rendered with "not a match" so it is never read as a citation. None
    when nothing is that close, or when the option states no province: a hint
    across provinces is the one thing this must never offer.
    """
    entries: List[Dict[str, Any]] = []
    for option_name in ("condo", "house"):
        option = getattr(spec, option_name, None)
        if option is None:
            continue
        province = option_province(option.province, option.municipality)
        for cost in option.other_recurring_costs:
            family = cost_family(cost.name)
            if family is None:
                continue
            if family == "property_tax.":
                implied = (cost.annual_amount / option.initial_value
                           if option.initial_value else None)
                probe = implied
            else:
                implied = None
                probe = cost.annual_amount
            cited, citations = _citations(family, probe)
            near = (nearest_reference(family, probe, province)
                    if not citations else None)
            entries.append({
                "option": option_name,
                "cost_name": cost.name,
                "annual_amount": cost.annual_amount,
                "family": family,
                "implied_rate": implied,
                "province": province,
                "matches": [anchor_to_dict(a) for a in cited],
                "citations": citations,
                "nearest": None if near is None else {
                    "name": near.name,
                    "value": near.value,
                    "delta": probe - near.value,
                    "short_cite": near.short_cite,
                    "unit": near.unit,
                },
            })
    return entries


def _cite_text(citation: Dict[str, Any], by_name: Dict[str, Dict[str, Any]]) -> str:
    """One citation, rendered. A citation ALWAYS carries the unit of every
    anchor in it: a municipal rate names the base it is levied on, because that
    base is not the price the user typed — and on a SUM both units have to
    survive, since one of them may carry a caveat the other does not (Montréal's
    says « city-wide lines only — the borough adds more », and a compact joint
    unit would quietly drop it)."""
    parts = [by_name[name] for name in citation["anchors"]]
    names = " + ".join(p["short_cite"] for p in parts)
    units = " · ".join(p["unit"] for p in parts)
    if citation["kind"] == "single":
        return f"{names} · {units}"
    arithmetic = " + ".join(f"{p['value']:.4%}" for p in parts)
    return f"{names} · {arithmetic} = {citation['total']:.4%} · {units}"


def _nearest_text(family: str, near: Dict[str, Any]) -> str:
    """The near-miss hint: the anchor by name, its figure, the signed gap in
    the family's own unit, and the words that keep it from reading as a
    citation."""
    if family == "property_tax.":
        gap = f"{near['delta'] * 100:+.4f} pt"
        figure = f"{near['value']:.4%}"
    else:
        gap = f"{'+' if near['delta'] >= 0 else '−'}{money(abs(near['delta']))}"
        figure = f"{money(near['value'])}"
    return f"nearest: {near['name']} {figure} (Δ {gap}) — not a match"


def _reference_line(entry: Dict[str, Any]) -> str:
    """One recurring-cost line for the assumption echo."""
    head = f"{entry['cost_name']} {money(entry['annual_amount'])}/yr"
    if entry["implied_rate"] is not None:
        head += f" = {entry['implied_rate']:.3%} of price"
    if not entry["citations"]:
        tail = "no anchor match — hde --print-anchors"
        # An Ontario rate is levied on the MPAC assessment, which for the 2026
        # tax year is a January 1, 2016 value (the property_tax.toronto and
        # property_tax.ottawa rationales in anchors.py). Served answers showed
        # an Ottawa run applying a rate to the purchase price with nothing
        # beside `no anchor match` saying that reading overstates the bill.
        if entry["family"] == "property_tax." and entry.get("province") == "ON":
            tail += ("; a rate on the purchase price overstates an Ontario bill: "
                     "assessments are on a 2016 base")
        if entry.get("nearest"):
            tail += "; " + _nearest_text(entry["family"], entry["nearest"])
        return f"{head} [{tail}]"
    by_name = {m["name"]: m for m in entry["matches"]}
    cites = " ; ".join(_cite_text(c, by_name) for c in entry["citations"])
    return f"{head} [{cites}]"


def spec_value(spec: ComparisonSpec, dotted: str) -> Any:
    """Walk a dotted key (any depth, e.g. condo.price_shock.severity_mean)."""
    obj: Any = spec
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


def echo_value(spec: ComparisonSpec, dotted: str) -> str:
    """Format one defaults-applied value for the assumption echo (pure presentation)."""
    key = dotted.rsplit(".", 1)[1]
    value = spec_value(spec, dotted)
    if key == "mode":
        return repr(value)
    if key == "invested_down_payment":
        return f"{money(value)}"
    if key == "mortgage_insurance":
        # Defaulted only beside a wait, and only ever to the anchored schedule.
        return "auto"
    return f"{value:.1%}"


def real_discount_rate(spec: ComparisonSpec) -> float:
    """The discount rate in REAL terms — the figure typed, or the anchored
    default, before nominal composition. The spec holds only the rate in use,
    so nominal mode inverts `(1 + real)(1 + π) − 1`; exact at display precision."""
    dr = spec.simulation.discount_rate
    if spec.economic.mode != "nominal":
        return dr
    return (1 + dr) / (1 + spec.economic.inflation_rate) - 1


def typed_discount_rate(spec: ComparisonSpec) -> Optional[ConvertedRate]:
    """The discount rate as the config typed it, when it was typed AS QUOTED
    (rates as quoted, 2026-09-05); None when defaulted or declared real."""
    return converted_for(spec.converted_rates, "discount_rate")


def discount_rate_note(spec: ComparisonSpec) -> Optional[str]:
    """How `discount_rate` relates to the figure stated (typed or the anchor)
    when the loader converted it: a quoted figure deflated in real mode, used
    as typed in nominal mode; a real figure — the anchor, or a typed one under
    `rates: real` — composed in nominal mode. None when the rate in use is the
    figure stated."""
    typed = typed_discount_rate(spec)
    pi = spec.economic.inflation_rate
    if spec.economic.mode == "nominal":
        if typed is not None:
            return f"as quoted: {typed.quoted:.1%} nominal, used as typed"
        return (f"composed at parse: (1 + {real_discount_rate(spec):.1%} real)"
                f"(1 + {pi:.1%} inflation_rate) − 1 = "
                f"{spec.simulation.discount_rate:.2%} nominal")
    if typed is not None:
        return (f"deflated at parse: (1 + {typed.quoted:.1%} as quoted)/(1 + {pi:.1%} "
                f"inflation_rate) − 1 = {spec.simulation.discount_rate:.2%} real")
    return None


def rates_line(spec: ComparisonSpec) -> str:
    """The `rates:` line (2026-09-05): the convention the typed rates were read
    under and, for every one the loader converted, both forms — the figure as
    quoted and the figure in use. One line, one clause per rate, byte-stable:
    the read-back carries it so an answer can never show a rate in a
    convention the user did not type it in.
    """
    pi = spec.economic.inflation_rate
    # A typed mortgage rate is converted by its compounding, not by inflation
    # (2026-09-08): its clause closes the line under either convention.
    mortgage = mortgage_rate_clauses(spec)
    if spec.rates == "real":
        tail = (f"composed with {pi:.1%} inflation_rate at compute"
                if spec.economic.mode == "nominal" else "used as typed")
        return (f"rates: real (declared) · typed rates are real figures, {tail}"
                + "".join(f" · {clause}" for clause in mortgage))
    if not spec.converted_rates and not mortgage:
        return "rates: as quoted · no typed rate to convert"
    if not spec.converted_rates:
        return "rates: as quoted · " + " · ".join(mortgage)
    if spec.economic.mode == "nominal":
        # The quoted figure is the one in use — and its real equivalent rides
        # beside it, the same arithmetic as the real-mode clause, so a nominal
        # 0% typed for a home's value reads as the real decline it is
        # (2026-09-08: served answers took "prices flat" typed as 0.0 for the
        # neutral view and a 5% margin became 36%).
        clauses = [f"{c.key} {c.quoted:.1%} as quoted = {c.effective:.1%} nominal = "
                   f"{deflate(c.quoted, pi):.1%} real"
                   for c in spec.converted_rates]
    else:
        clauses = [f"{c.key} {c.quoted:.1%} as quoted = {c.effective:.1%} after {pi:.1%} inflation"
                   for c in spec.converted_rates]
    return "rates: as quoted · " + " · ".join(clauses + mortgage)


def mortgage_rate_clauses(spec: ComparisonSpec) -> List[str]:
    """One `rates:` clause per owned option whose `mortgage_rate` the config
    typed (2026-09-08): the figure as quoted and the effective annual rate the
    payment uses — `condo.mortgage_rate 4.95% as quoted (semi-annual) = 5.011%
    effective annual` — or, for an `effective_annual` quote, `… 4.95% effective
    annual, as typed`. Nothing for an option with no typed rate."""
    clauses: List[str] = []
    for name in _OWNED:
        opt = getattr(spec, name)
        if opt is None or opt.mortgage_rate_quoted is None:
            continue
        if opt.mortgage_rate_compounding == "semi_annual":
            clauses.append(f"{name}.mortgage_rate {opt.mortgage_rate_quoted:.2%} as quoted "
                           f"(semi-annual) = {opt.mortgage_rate:.3%} effective annual")
        else:
            clauses.append(f"{name}.mortgage_rate {opt.mortgage_rate_quoted:.2%} effective annual, "
                           f"as typed")
    return clauses


def renewal_line(name: str, opt, spec: ComparisonSpec) -> Optional[str]:
    """The `{name} renewals:` assumptions line: the rate contract's length, a
    row per segment (start year, the rate the payment uses, the payment), what
    the horizon actually reached, and the first PRICED renewal's step in
    dollars and percent.

    A segment starting past the analysis horizon reaches no payment, no balance
    and no PV — `_financing_pv` stops there — so it is marked as not priced
    rather than printed as a fact of this run (2026-09-21).

    The engine anchors no renewal rate and forecasts none, so the line closes
    by naming WHOSE scenario the rates are, from the source echo: a figure the
    assistant chose must never be read back to the user as their own.
    """
    segments = renewal_segments_for(opt)
    if not segments:
        return None
    horizon = spec.simulation.years
    renewals = len(segments) - 1
    priced = sum(1 for s in segments[1:] if s.start_year <= horizon)
    header = (
        f"{name} renewals: {opt.mortgage_renewal_years}-year term, "
        f"{renewals} renewal{'' if renewals == 1 else 's'} over the "
        f"{opt.mortgage_term_years}-year amortization"
    )
    if priced < renewals:
        header += f", {priced} of {renewals} inside the {horizon}-year horizon"
    parts = [header]
    for s in segments:
        row = f"year {s.start_year} {s.rate:.3%} {money(s.payment)}/yr"
        if s.start_year > horizon:
            row += " (not priced — past the horizon)"
        parts.append(row)
    if priced:
        first, second = segments[0], segments[1]
        step = second.payment - first.payment
        pct = step / first.payment if first.payment else 0.0
        sign = "+" if step >= 0 else "-"
        parts.append(
            f"first renewal at year {second.start_year}: {sign}{money(abs(step))}/yr "
            f"({pct:+.1%})")
    elif renewals:
        parts.append(
            f"no renewal falls inside the {horizon}-year horizon — this run prices "
            f"mortgage_rate {segments[0].rate:.3%} throughout")
    # The conversion, when there was one: the same compounding `mortgage_rate`
    # gets, so the same typed figure means the same rate in both fields.
    quoted = opt.mortgage_renewal_rates_quoted or []
    if any(abs(q - e) > 1e-12
           for q, e in zip(quoted, opt.mortgage_renewal_rates or [])):
        parts.append(
            "rates as quoted (semi-annual) "
            + ", ".join(f"{q:.2%}" for q in quoted) + " = "
            + ", ".join(f"{e:.3%}" for e in opt.mortgage_renewal_rates)
            + " effective annual")
    clause = renewal_source_clause(name, spec)
    if clause is not None:
        parts.append(clause)
    return " · ".join(parts)


def renewal_source_clause(name: str, spec: ComparisonSpec) -> Optional[str]:
    """Whose renewal path this is, from the source echo — never a claim the
    echo contradicts two lines away (2026-09-21).

    On a renewal-rate path file run the rates are the file's central row, not
    a scenario anyone stated: the clause names the row and the file, and an
    option that reads no column of it has no clause, because no row prices
    anything for it (docs/specs/2026-10-01-renewal-rate-path-file.md §7)."""
    loaded = spec.renewal_rate_paths
    if loaded is not None:
        if not loaded.columns.get(name, 0):
            return None
        return f"central row {loaded.central_index} of {loaded.path}"
    tail = "not a forecast — the engine anchors no renewal rate"
    echo = spec.sources
    source = echo.classify(f"{name}.mortgage_renewal_rates") if echo is not None else None
    if source == "user":
        return f"your stated scenario, {tail}"
    if source == "assistant":
        return f"the ASSISTANT's stated scenario and not yours, {tail}"
    return (f"a stated scenario, {tail}, and the read-back cannot tell whose "
            f"figure it is")


def mortgage_renewals_to_list(spec: ComparisonSpec) -> List[Dict[str, Any]]:
    """`assumptions.mortgage_renewals`: the ladder each owned option declared,
    segment by segment, from the engine's own schedule. Empty without one.

    `rates`/`rates_quoted` are the CONFIG's own echo — the renewal rates as
    typed, without the in-force contract rate `segments[0]` runs at — so the
    two lists are offset by one and a consumer reads the priced path off
    `segments`. Each segment carries `priced`: False once its `start_year`
    passes the analysis horizon, where the run values nothing (2026-09-21).
    """
    out: List[Dict[str, Any]] = []
    horizon = spec.simulation.years
    loaded = spec.renewal_rate_paths
    for name in _OWNED:
        opt = getattr(spec, name)
        segments = renewal_segments_for(opt) if opt is not None else None
        if not segments:
            continue
        # On a path file run the renewal rates are the file's quotes, in the
        # file's convention, never the contract's (path-file spec §7).
        compounding = (loaded.compounding if loaded is not None and name in loaded.columns
                       else opt.mortgage_rate_compounding)
        out.append({
            "option": name,
            "renewal_years": opt.mortgage_renewal_years,
            "rates_quoted": opt.mortgage_renewal_rates_quoted,
            "rates": opt.mortgage_renewal_rates,
            "compounding": compounding,
            "renewals_priced": sum(1 for s in segments[1:] if s.start_year <= horizon),
            "segments": [
                {"start_year": s.start_year, "end_year": s.end_year, "rate": s.rate,
                 "payment": s.payment, "opening_balance": s.opening_balance,
                 "priced": s.start_year <= horizon}
                for s in segments
            ],
        })
    return out


# The one statement of ruling 5 (path-file spec §4, §7): the file's rows are
# drawn on their own stream, against nothing else the run draws.
RATE_PATHS_INDEPENDENCE = "drawn independently of every other draw (the discount rate is fixed)"
_COMPOUNDING_WORDS = {"semi_annual": "semi-annual", "effective_annual": "effective annual"}


def renewal_rate_band(loaded: LoadedRatePaths) -> List[Tuple[int, float, float]]:
    """`(year, p5, p95)` for each priced renewal: the linear percentiles of
    the file's quoted rates in that column, over every row."""
    out: List[Tuple[int, float, float]] = []
    for k, year in enumerate(loaded.priced_years):
        p5, p95 = np.percentile([row[k] for row in loaded.quoted], [5, 95])
        out.append((year, float(p5), float(p95)))
    return out


def renewal_rate_paths_line(loaded: LoadedRatePaths) -> str:
    """The `renewal rate paths:` assumptions line (path-file spec §7): the
    file, its bytes, the central row the deterministic case prices and why,
    the 5–95% band at each priced renewal, the file's own words for its model
    and validation, and the independence clause. Figures, no prose."""
    priced = loaded.priced_columns
    tied = loaded.tied_rows
    tie = (f", tied with {tied} other row{'' if tied == 1 else 's'}, lowest index"
           if tied else "")
    central = ", ".join(f"{r:.2%}" for r in loaded.central_quoted(priced))
    band = ", ".join(f"year {year} {p5:.2%}–{p95:.2%}"
                     for year, p5, p95 in renewal_rate_band(loaded))
    provenance = loaded.provenance
    return (
        f"renewal rate paths: {loaded.path} · sha256 {loaded.file_sha256[:12]}… · "
        f"central row {loaded.central_index} of {loaded.rows:,} (nearest the per-renewal "
        f"median{tie}): {central} as quoted ({_COMPOUNDING_WORDS[loaded.compounding]}) · "
        f"5–95% by renewal: {band} · method: {provenance['method']} · data window: "
        f"{provenance['data_window']} · validation: {provenance['validation']['text']} · "
        f"{RATE_PATHS_INDEPENDENCE}"
    )


def renewal_rate_paths_to_dict(loaded: LoadedRatePaths) -> Dict[str, Any]:
    """`assumptions.renewal_rate_paths` (path-file spec §7): the read-back
    line's figures, structured, and the file's provenance verbatim. The
    channels the rows are drawn independently of are every channel but the
    renewal rates' own, read off the channel table."""
    priced = loaded.priced_columns
    return {
        "path": loaded.path,
        "file_sha256": loaded.file_sha256,
        "schema_version": loaded.schema_version,
        "term_years": loaded.term_years,
        "renewal_years": list(loaded.renewal_years),
        "priced_years": list(loaded.priced_years),
        "compounding": loaded.compounding,
        "as_of": loaded.as_of,
        "rows": loaded.rows,
        "central_index": loaded.central_index,
        "central_rates_quoted": loaded.central_quoted(priced),
        "tied_rows": loaded.tied_rows,
        "band": {str(year): [p5, p95] for year, p5, p95 in renewal_rate_band(loaded)},
        "provenance": copy.deepcopy(loaded.provenance),
        "independent_of_channels": [c.id for c in CHANNELS
                                    if "renewal_rates.path" not in c.sizing_keys],
    }


def mortgage_rates_to_list(spec: ComparisonSpec) -> List[Dict[str, Any]]:
    """`assumptions.mortgage_rates`: one `{option, quoted, compounding,
    effective}` per owned option whose `mortgage_rate` the config typed."""
    return [{"option": name, "quoted": opt.mortgage_rate_quoted,
             "compounding": opt.mortgage_rate_compounding, "effective": opt.mortgage_rate}
            for name in _OWNED
            if (opt := getattr(spec, name)) is not None and opt.mortgage_rate_quoted is not None]


def rate_label(spec: ComparisonSpec, dotted: str, rate: float) -> str:
    """A rate for a sentence: the figure the run uses and, when the config
    typed that rate as quoted and the quoted figure differs, the quoted figure
    beside it — so "your X%" is never a number the user did not type. When
    the two coincide (nominal mode, or a zero deflator) the figure stands
    alone."""
    typed = converted_for(spec.converted_rates, dotted)
    if typed is None or abs(typed.quoted - rate) <= 5e-6:
        return f"{rate:.1%}"
    return f"{rate:.1%} real ({typed.quoted:.1%} as quoted)"


def growth_label(spec: ComparisonSpec, option_name: str) -> str:
    """An owned option's `value_growth_rate` for a sentence (`rate_label`)."""
    rate = getattr(spec, option_name).value_growth_rate
    return rate_label(spec, f"{option_name}.value_growth_rate", rate)


def converted_rates_to_list(spec: ComparisonSpec) -> List[Dict[str, Any]]:
    """`assumptions.converted_rates`: one `{key, quoted, effective}` per typed
    rate the loader converted — `effective` is the rate the run uses, in the
    run's terms (deflated in real mode; the quoted figure itself in nominal
    mode). Empty under `rates: real`."""
    return [{"key": c.key, "quoted": c.quoted, "effective": c.effective}
            for c in spec.converted_rates]


def default_anchor(spec: ComparisonSpec, key: str) -> Optional[Anchor]:
    """The registry entry that supplied one defaulted key. `economic.inflation_rate`
    is the one key two anchors can supply: the FP Canada planning figure when it
    is the deflator of as-quoted rates in real mode (rates as quoted,
    2026-09-05), else the real-mode inert zero — so the echo cites the anchor
    whose value it actually applied."""
    if key == "economic.inflation_rate":
        return ANCHORS[inflation_anchor_name(spec.economic.mode, spec.rates)]
    return ANCHORS.get(_ECHO_ALIASES.get(key, key))


def default_tag(spec: ComparisonSpec, key: str) -> Optional[str]:
    """The cite the read-back's `defaults applied:` line brackets beside one
    defaulted key, or None where it prints no bracket (no cite exists)."""
    anchor = default_anchor(spec, key)
    cite = short_cite(anchor.name) if anchor is not None else short_cite(key)
    return cite or None


def read_back_tag(spec: ComparisonSpec, key: str) -> Optional[str]:
    """The tag of `key` — the ONE home of whose figure a key is, for every
    surface that prints a tag beside one: `sources.stated_tag` for a key the
    source echo lists, `default_tag` for one the engine filled in, and None
    for a key the echo does not list and the run did not default."""
    echo = spec.sources
    entry = echo.get(key) if echo is not None else None
    if entry is not None:
        return stated_tag(entry)
    if key in spec.defaults_applied:
        return default_tag(spec, key)
    return None


def cover_clause(spec: ComparisonSpec, name: str, raw: Optional[Dict[str, Any]]) -> str:
    """`this cash covers 20% down up to a price of $X (purchase_costs $Y at that
    price; above it the mortgage is insured)` — the ceiling a stated
    `cash_available` puts on the price, built ONCE for the financing line and
    the under-20% warning (2026-09-08: two consecutive rounds of served answers
    lost the ceiling from the prose; the warning the answer did quote now ends
    with it, and the two lines agree to the dollar because neither recomputes
    it). Solved through the loader (`sweep.cover_price`) when `raw` — the YAML
    mapping the spec was loaded from — is given, so a `purchase_costs_rate`, a
    transfer-tax schedule and the premium tax are re-derived along the price;
    a surface holding the spec alone keeps the seed's dollar figure and says it
    holds it. The netted cash IS the down payment, so the fixed point is
    (cash − cash purchase_costs) / 20%; at that price no premium is due, which
    is why the premium tax is not a term of it (2026-09-04 review: a real answer
    hand-solved "your $140,000 covers 20% down up to $642,893"). Empty without
    `cash_available`, or when no price in reach covers 20% down.
    """
    opt = getattr(spec, name)
    if opt is None or opt.cash_available is None or opt.all_cash or opt.down_payment is None:
        return ""
    solved = None
    if raw is not None:
        # Local import: sweep.py imports this module for its per-point Monte
        # Carlo serialization, so the dependency runs one way at import time.
        from .sweep import cover_price
        solved = cover_price(raw, name)
    if solved is not None:
        price, costs_at = solved
        return (f"this cash covers 20% down up to a price of {money(price)} "
                f"(purchase_costs {money(costs_at)} at that price; above it the "
                f"mortgage is insured)")
    # A first-time buyer's FHSA refunds and HBP withdrawal join the pile
    # (2026-09-05), so they cover part of the 20%.
    additions = spec.tax.day_one_additions if (spec.tax is not None and opt.first_time_buyer) else 0.0
    # At 20% down there is no premium, so no premium tax: the costs held
    # fixed are the rest of purchase_costs.
    held = costs_before_premium_tax(opt)
    covered = (opt.cash_available + additions - held) / 0.20
    if covered <= 0:
        return ""
    return (f"this cash covers 20% down up to a price of {money(covered)} "
            f"(purchase_costs held at {money(held)}; above it the "
            f"mortgage is insured)")


def format_assumptions(
    spec: ComparisonSpec, prior: Optional[LoadedScenarioPrior] = None,
    raw: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """
    Assumption echo block (audit U1), serialized from the spec — pure presentation.

    Lines: terms mode + discount rate, per-option growth/escalation (with
    selling-cost rate for owned options, invested capital + return for rent),
    and a 'defaults applied' list for any echoed assumption the user YAML did
    not provide (spec.defaults_applied, populated by the config loader). Each
    defaulted key carries its anchor's short citation tag (anchors.py) so the
    consumer can ask "where did this number come from?" and get an answer;
    a reference-only anchor renders as `[ref: …]` because the source informs
    the value without stating it. The block closes with the source-class echo
    (sources.source_lines): who STATED the values the YAML does carry — or, with
    no `sources:` block, the one line saying the read-back cannot tell the
    user's numbers from the assistant's.

    `raw` is the YAML mapping the spec was loaded from. With it, the financing
    line's "covers 20% down up to a price of …" is solved through the loader
    (`sweep.cover_price`), so a `purchase_costs_rate` or a transfer-tax
    schedule is re-derived along the price; without it (a surface holding the
    spec alone) the line keeps the seed's dollar figure and says it holds it.
    """
    nominal = spec.economic.mode == "nominal"
    pi = spec.economic.inflation_rate

    def _g(rate: float, dotted: str) -> str:
        """A growth/escalation input beside the figure the user typed. The spec
        holds the REAL rate; a rate typed as quoted (2026-09-05) shows its
        quoted form beside it, and in nominal mode the effective composed rate
        leads, so a sticker rate is never shown in a convention the user did
        not type it in (2026-09-02 evaluation: the echo printed the raw rate and
        every nominal-thinking user was inflated twice)."""
        typed = converted_for(spec.converted_rates, dotted)
        if not nominal:
            if typed is None:
                return f"{rate:+.1%}/yr"
            return f"{rate:+.1%}/yr ({typed.quoted:.1%} as quoted)"
        eff = (1 + rate) * (1 + pi) - 1
        if typed is None:
            return f"{rate:+.1%}/yr real → {eff:+.1%}/yr nominal (incl. {pi:.1%} inflation)"
        return f"{typed.quoted:+.1%}/yr nominal, as quoted ({rate:.1%} real)"

    dr = spec.simulation.discount_rate
    typed_dr = typed_discount_rate(spec)
    if nominal and typed_dr is not None:
        dr_text = f"{typed_dr.quoted:.1%} as quoted, used as typed"
    elif nominal:
        # A REAL discount rate — the anchored default, or a figure typed under
        # `rates: real` — composed with inflation_rate at parse like every other
        # real rate in nominal mode; name both figures in the words `_g` uses.
        default = " default" if "simulation.discount_rate" in spec.defaults_applied else ""
        dr_text = f"{real_discount_rate(spec):.1%} real{default} → {dr:.1%} nominal (incl. {pi:.1%} inflation)"
    elif typed_dr is not None:
        dr_text = f"{typed_dr.quoted:.1%} as quoted → {dr:.1%} real (after {pi:.1%} inflation)"
    else:
        dr_text = f"{dr:.1%}"
    # The mortgage clause is only true when it is so: a semi-annual quote is
    # converted by its compounding (the `rates:` line shows both figures), and
    # "used as entered" would contradict that line on the same number.
    converted_quote = any(
        opt is not None and opt.mortgage_rate_quoted is not None
        and opt.mortgage_rate_compounding == "semi_annual"
        for opt in (spec.condo, spec.house))
    mortgage_clause = ("mortgage_rate is converted by its compounding, not by inflation — see the rates: line"
                       if converted_quote else "mortgage_rate is used as entered")
    if not nominal:
        convention = ""
    elif spec.rates == "real":
        convention = (" (growth, escalation, investment-return and discount-rate inputs are REAL and "
                      f"composed with inflation_rate; {mortgage_clause})")
    else:
        convention = (" (typed rates are as quoted and used as typed; anchored defaults are real "
                      f"and composed with inflation_rate; {mortgage_clause})")
    lines = [f"mode: {spec.economic.mode} terms · discount_rate {dr_text}{convention}"]
    if spec.condo is not None:
        lines.append(
            f"condo: value growth {_g(spec.condo.value_growth_rate, 'condo.value_growth_rate')} · "
            f"fee escalation {_g(spec.condo.fee_escalation_rate, 'condo.fee_escalation_rate')} · "
            f"selling_cost_rate {spec.condo.selling_cost_rate:.1%}"
        )
    if spec.house is not None:
        lines.append(
            f"house: value growth {_g(spec.house.value_growth_rate, 'house.value_growth_rate')} · "
            f"maintenance {spec.house.annual_maintenance_rate:.1%} of value/yr · "
            f"selling_cost_rate {spec.house.selling_cost_rate:.1%}"
        )
    # The transfer tax gets its OWN line rather than a clause on `financing:`:
    # the financing line is skipped for an all-cash purchase, and an all-cash
    # buyer pays the welcome tax like everyone else. It sits next to the
    # financing line so the two `purchase_costs` figures reconcile by eye.
    for name, opt in (("condo", spec.condo), ("house", spec.house)):
        if opt is None or opt.land_transfer_tax is None:
            continue
        premium_tax = (opt.mortgage_insurance.premium_tax
                       if opt.mortgage_insurance is not None else 0.0)
        lines.append(
            f"{name} purchase costs: "
            + purchase_costs_clause(opt.land_transfer_tax, opt.purchase_costs, premium_tax)
        )
    for name, opt in (("condo", spec.condo), ("house", spec.house)):
        if opt is None or opt.all_cash or opt.down_payment is None:
            continue
        # Loan-to-value and the distance to the 20% insurance line (round-6
        # evaluation: every trial run computed it by hand and landed $250 over).
        # With cash_available the head shows the netting itself (round-7: the
        # subtraction was done FOR the user, off-engine and unchecked) — the
        # down payment still appears exactly once, as its result.
        down_frac = opt.down_payment / opt.initial_value if opt.initial_value else 0.0
        year0 = opt.down_payment + opt.purchase_costs
        line = 0.20 * opt.initial_value
        gap = opt.down_payment - line
        side = "above" if gap >= 0 else "below"
        # The loan the engine actually finances, financed_purchase_costs and all.
        # With a derived insurance premium the headline loan-to-value is the one
        # the TIER was chosen on — before the premium is rolled in; the insured
        # clause then states the premium and the loan it produces (round 7).
        record = opt.mortgage_insurance
        loan = opt.initial_value - opt.down_payment + opt.financed_purchase_costs
        ltv = loan / opt.initial_value if opt.initial_value else 0.0
        if record is not None:
            ltv = record.ltv
        # The premium tax is cash at closing, inside purchase_costs in both
        # capital forms: both cash sentences name it, so the reader sees the
        # pile (or the year-0 cash) pays it (round 7).
        taxed = record is not None and record.premium_tax
        # A first-time buyer's FHSA refunds and HBP withdrawal join the pile
        # (2026-09-05): the head shows the addition so the equation balances.
        adds = financing_additions(spec.tax, opt.first_time_buyer)
        additions = spec.tax.day_one_additions if (spec.tax is not None and opt.first_time_buyer) else 0.0
        if opt.cash_available is not None:
            tax_term = f" (premium tax {money(record.premium_tax)} included)" if taxed else ""
            head = (f"cash available {money(opt.cash_available)}{adds} − purchase_costs "
                    f"{money(opt.purchase_costs)}{tax_term} = down payment "
                    f"{money(opt.down_payment)}")
            # year-0 cash IS the pile in this form; naming it twice is noise.
            year0_clause = ""
        else:
            head = (f"down payment {money(opt.down_payment - additions)}{adds} = {money(opt.down_payment)}"
                    if adds else f"down payment {money(opt.down_payment)}")
            parts = "down payment + purchase_costs" + (" + premium tax" if taxed else "")
            year0_clause = f" · year-0 cash {money(year0)} ({parts})"
        # Where the pile stops covering 20% down — the clause the under-20%
        # warning ends with too (`cover_clause`, the one builder). Stated with
        # what it holds fixed: a dollar purchase_costs figure — a derived
        # transfer tax included — does not rescale with the price.
        cover = cover_clause(spec, name, raw)
        lines.append(
            f"{name} financing: {head} = {price_share_percent(down_frac):.2f}% of price, "
            f"{money(abs(gap))} {side} the 20% mortgage-insurance line ({money(line)}) · "
            f"loan-to-value {ltv:.2%}"
            + year0_clause
            # The premium the engine derived is never echoed as a typed
            # financed_purchase_cost: the user did not type it.
            + (f" · financed_purchase_costs {money(opt.financed_purchase_costs)} on the loan"
               if opt.financed_purchase_costs and record is None else "")
            + (f" · {financing_clause(record)}" if record is not None else "")
            + (f" · {cover}" if cover else "")
            + (f" · {fhsa_clause(spec.tax)}"
               if spec.tax is not None and spec.tax.fhsa is not None and opt.first_time_buyer else "")
        )
    # The renewal ladder, one line per owned option that declared one: the
    # payment steps the engine priced, from the schedule it priced them with.
    for name, opt in (("condo", spec.condo), ("house", spec.house)):
        if opt is None:
            continue
        line = renewal_line(name, opt, spec)
        if line is not None:
            lines.append(line)
    # The Home Buyers' Plan repayment leg, one line per first-time purchase
    # (2026-09-05): the withdrawal, the schedule, the RRSP it rebuilds, the net.
    for name in _OWNED:
        leg = hbp_leg_for(spec, name)
        if leg is not None:
            lines.append(hbp_line(name, spec.tax, leg, spec.simulation.years, spec.economic.mode))
    matches = reference_matches(spec)
    for option_name in ("condo", "house"):
        own = [e for e in matches if e["option"] == option_name]
        if own:
            lines.append(
                f"{option_name} other costs: "
                + " · ".join(_reference_line(entry) for entry in own)
            )
    if spec.rent is not None:
        # A capital the tax block derived from its shares says so beside the
        # figure (2026-09-08) — the read-back never shows a derived number as
        # a typed one.
        derived = (" (derived from tax.renter_capital)"
                   if spec.tax is not None and spec.tax.renter_capital is not None
                   and spec.tax.renter_capital.total_derived else "")
        lines.append(
            f"rent: escalation {_g(spec.rent.rent_escalation_rate, 'rent.rent_escalation_rate')} · "
            f"invested capital {money(spec.rent.invested_down_payment)}{derived} at "
            f"{_g(spec.rent.investment_return_rate, 'rent.investment_return_rate')}"
        )
    # The tax treatment of the two sides' money (2026-09-05): the rate and its
    # source, the sheltered/taxable split, the drag applied, the FHSA rollover
    # haircut, the owner's exemption — one line, from the one computation the
    # engine used (`renter_terminal_for`).
    if spec.tax is not None:
        terminal = renter_terminal_for(spec)
        r_inv = None
        if spec.rent is not None:
            r_inv = spec.rent.investment_return_rate
            if nominal:
                r_inv = (1 + r_inv) * (1 + pi) - 1
        lines.append(tax_line(
            spec.tax, terminal, r_inv, spec.simulation.years, spec.simulation.discount_rate,
            spec.economic.mode, pi, owned=any(o is not None for o in (spec.condo, spec.house)),
        ))
    # "level annual payment" is true of a single-rate mortgage and false beside
    # a `renewals:` line quoting five different payments; the clause is added
    # only when a ladder priced the run.
    # Gated on a renewal this run PRICED, not on the keys being present: an
    # inert ladder (one segment) and one whose first renewal falls past the
    # horizon both hold a level payment, and the clause would contradict the
    # `renewals:` line right above it (2026-09-21).
    laddered = any(renewals_priced_inside(opt, spec.simulation.years)
                   for opt in (spec.condo, spec.house) if opt is not None)
    renewal_clause = (", re-solved over the remaining amortization at each renewal"
                      if laddered else "")
    lines.append(
        "conventions: end-of-year cash flows discounted at (1+dr)^-t · fees, rent and "
        "other costs escalate before year 1, maintenance from year 1 · mortgage = level "
        f"annual payment at an effective annual rate{renewal_clause} · $/mo equivalent at "
        "(1+dr)^(1/12)−1 (docs/reference/ARCHITECTURE.md figure glossary)"
    )
    if prior is not None:
        constants_as_of = prior.data_vintage.get("constants_as_of")
        as_of = f" · constants as of {constants_as_of}" if isinstance(constants_as_of, str) else ""
        drift = prior.horizon_drift_clause(spec.simulation.years)
        lines.append(
            f"demographic prior: {prior.geography}{prior.vintage_clause()}{as_of} · "
            f"sha256 {prior.file_sha256[:12]}… [demoflow ScenarioPrior v{prior.schema_version}]"
            + (f" · {drift}" if drift else "")
        )
    if spec.renewal_rate_paths is not None:
        lines.append(renewal_rate_paths_line(spec.renewal_rate_paths))
    if spec.defaults_applied:
        def _echo_entry(key: str) -> str:
            cite = default_tag(spec, key)
            tag = f" [{cite}]" if cite else ""
            return f"{key}={echo_value(spec, key)}{tag}"
        joined = ", ".join(_echo_entry(key) for key in spec.defaults_applied)
        lines.append(f"defaults applied: {joined}")
    # The convention the typed rates were read under, each with both forms.
    lines.append(rates_line(spec))
    # Source classes (2026-09-03): which STATED values are the user's own, which
    # the assistant typed for them, which an anchor supplied — and, with no
    # `sources:` block, the one line saying the echo cannot tell them apart.
    lines.extend(source_lines(spec.sources))
    return lines


def assumptions_to_dict(
    spec: ComparisonSpec, prior: Optional[LoadedScenarioPrior] = None,
    raw: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    The structured assumption echo: what the text report's "Assumptions" block
    says, plus — for every defaulted key — the full anchor record, so an agent
    can answer "where did that number come from?" without reading source.

    `kind` per entry: the anchor's kind (`cited` / `reference` / `neutral` /
    `derivation`), `mode` for a mode flag, or `uncited` when a defaulted key has
    no registry entry at all (that last case is a defect the tests pin against).

    `sources` is the other half of the provenance question — `defaults_applied`
    says what the engine filled in, `sources` says who stated the rest.
    """
    entries: List[Dict[str, Any]] = []
    nominal = spec.economic.mode == "nominal"
    pi = spec.economic.inflation_rate
    for key in spec.defaults_applied:
        field = key.rsplit(".", 1)[1]
        resolved = "auto" if field == "mortgage_insurance" else spec_value(spec, key)
        anchor = default_anchor(spec, key)
        if anchor is not None:
            kind = anchor.kind
        elif field == "mode":
            kind = "mode"
        else:
            kind = "uncited"
        # Nominal mode: the anchor is a REAL rate. The discount rate is composed
        # at parse time (value ≠ anchor.value); growth/escalation/return rates
        # keep the real value and are composed at compute time. Say which, so an
        # agent can reconcile `value` with `anchor.value` without reading source.
        note: Optional[str] = None
        if nominal and anchor is not None:
            if key == "simulation.discount_rate":
                note = discount_rate_note(spec)
            elif field in _COMPOSED_AT_COMPUTE:
                note = (f"REAL rate; the engine composes inflation_rate on top at compute "
                        f"time: (1 + {resolved:.1%})(1 + {pi:.1%}) − 1 = {(1 + resolved) * (1 + pi) - 1:.2%} nominal")
        entries.append({
            "key": key,
            "value": resolved,
            "formatted": echo_value(spec, key),
            "cite": (short_cite(anchor.name) if anchor is not None else None),
            "kind": kind,
            "note": note,
            "anchor": anchor_to_dict(anchor) if anchor is not None else None,
        })
    out: Dict[str, Any] = {
        "mode": spec.economic.mode,
        "years": spec.simulation.years,
        "discount_rate": spec.simulation.discount_rate,
        # The rate in use may be the engine's conversion of the `sources`
        # figure — a quoted rate deflated in real mode (2026-09-05), a real
        # figure composed in nominal mode (2026-09-04); this says which.
        "discount_rate_note": discount_rate_note(spec),
        # Rates as quoted (2026-09-05): the convention, the deflator, and every
        # typed rate converted — the figure as quoted and the figure in use.
        "rates": spec.rates,
        "inflation_rate": spec.economic.inflation_rate,
        "converted_rates": converted_rates_to_list(spec),
        # A typed mortgage rate, as quoted and as the payment uses it (2026-09-08).
        "mortgage_rates": mortgage_rates_to_list(spec),
        # The renewal ladder each owned option declared (slice 1, 2026-09-21):
        # the user's own scenario, with no anchor behind it.
        "mortgage_renewals": mortgage_renewals_to_list(spec),
        "lines": format_assumptions(spec, prior, raw),
        "defaults_applied": entries,
        # Jurisdiction figures the USER supplied that a published source agrees
        # with (empty `matches` = the engine knows of no source for that line).
        "reference_matches": reference_matches(spec),
        "sources": source_echo_to_dict(spec.sources),
        # The tax treatment of the two sides' money (2026-09-05), structured;
        # None without a `tax:` block.
        "tax": (
            tax_to_dict(spec.tax, renter_terminal_for(spec), spec.simulation.years,
                        spec.simulation.discount_rate,
                        {name: leg for name in _OWNED if (leg := hbp_leg_for(spec, name)) is not None})
            if spec.tax is not None else None
        ),
        "demographic_prior": (
            {**prior.provenance_block(), "description": prior.describe(),
             "sources": prior.sources()}
            if prior is not None else None
        ),
    }
    # Absent, never null, without a file: a run with no path file prints
    # today's document byte for byte (path-file spec §8).
    if spec.renewal_rate_paths is not None:
        out["renewal_rate_paths"] = renewal_rate_paths_to_dict(spec.renewal_rate_paths)
    return out


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------

def verdict_to_dict(verdict: Optional[Verdict]) -> Optional[Dict[str, Any]]:
    """The shared verdict (models.compute_verdict), JSON-shaped; None when no
    option was priced (e.g. a Monte-Carlo-only run)."""
    return dataclasses.asdict(verdict) if verdict is not None else None


# ---------------------------------------------------------------------------
# Which risk decides it — `decomposition` (--decompose, spec §7)
# ---------------------------------------------------------------------------

def _channel_id_fields(channel_id: int) -> Dict[str, Any]:
    """The channel's id, machine key and printed label together, so a consumer
    needs neither the table nor the text block to read a row. Derived from
    `decomposition.CHANNELS`, which stays the one home."""
    entry = dc_channel(channel_id)
    return {"channel_id": entry.id, "channel": entry.key, "label": entry.label}


def _spread_row_to_dict(row: "SpreadRow") -> Dict[str, Any]:
    """One channel's shares. THE UNRESOLVED STATE KEEPS ITS OWN KEY NAMES: an
    unresolved row carries `provisional_alone` and NO `alone`, so a consumer
    reading `row["alone"]` raises a KeyError exactly where the typed contract
    raises an AttributeError (decomposition.py's device, in JSON)."""
    doc = _channel_id_fields(row.channel_id)
    doc["resolved"] = isinstance(row.shares, ResolvedShares)
    doc.update(dataclasses.asdict(row.shares))
    doc["flip"] = row.flip
    # The flip figure never travels without its width (§0.1 item 10): it is
    # the one figure in decision space, and a bare point estimate beside
    # neighbours that all carry an interval reads as the most certain of them.
    doc["flip_ci"] = dataclasses.asdict(row.flip_ci)
    doc["widths"] = [dataclasses.asdict(width) for width in row.widths]
    # The channel's own measurement of interaction: `with_interaction − alone`
    # on this row, and its interval from the same resamples.
    doc["interaction_gap"] = row.interaction_gap
    doc["interaction_gap_ci"] = dataclasses.asdict(row.interaction_gap_ci)
    return doc


def _dead_draw_to_dict(zero: "StructuralZero") -> Dict[str, Any]:
    """One `dead_draw` row, the one kind the spread register holds; the
    type's `reversal_key` is the `stated_path` kind's, and is not emitted."""
    return {"kind": zero.kind, "label": zero.label, "keys": list(zero.keys),
            "channel_id": zero.channel_id, "measured_paths": zero.measured_paths,
            "move_threshold": zero.move_threshold}


def _stated_path_to_dict(zero: "StructuralZero") -> Dict[str, Any]:
    """One `stated_path` row, the one kind the reversal register holds; the
    type's measured fields are the `dead_draw` kind's, and are not emitted."""
    return {"kind": zero.kind, "label": zero.label, "keys": list(zero.keys),
            "reversal_key": zero.reversal_key}


def _spread_to_dict(spread: Any) -> Dict[str, Any]:
    """The spread register, or its refusal in the same slot (§0.1 item 7).

    A refused spread serializes as `{"refusal": {"code", "reason"},
    "structural_zeros": [...]}` and carries NO `rows` key: an empty list beside
    printed level rows would let a consumer read "no rows" as "nothing to
    report", the inference the named refusal exists to prevent. Its
    `structural_zeros` are measured on the same futures whether or not it
    refuses, so both forms carry them (§0.1 item 48). Anything that is neither
    type raises rather than being emitted in whichever shape it happens to
    resemble.
    """
    if not isinstance(spread, (RefusedSpread, SpreadRegister)):
        raise TypeError(f"the spread register is a {type(spread).__name__}, "
                        f"neither a SpreadRegister nor a RefusedSpread")
    zeros = [_dead_draw_to_dict(zero) for zero in spread.structural_zeros]
    if isinstance(spread, RefusedSpread):
        return {"refusal": {"code": spread.code, "reason": spread.reason},
                "structural_zeros": zeros}
    interaction: Dict[str, Any] = {
        "resolved": isinstance(spread.interaction, ResolvedInteraction)
    }
    interaction.update(dataclasses.asdict(spread.interaction))
    return {
        "rows": [_spread_row_to_dict(row) for row in spread.rows],
        "interaction": interaction,
        # The register's own top-row rule, read and never re-derived: the
        # text block prints from these same two fields, so the JSON cannot
        # name a leader the text says does not exist.
        "leading_channel_id": spread.leading_channel_id,
        "unresolved_top_channel_id": spread.unresolved_top_channel_id,
        "interaction_channel_ids": list(spread.interaction_channel_ids),
        "structural_zeros": zeros,
    }


def _finite_or_null(node: Any) -> Any:
    """The decomposition block with every float that is not a finite number
    as `None`.

    `json.dumps` writes NaN and infinity as the bare tokens `NaN` and
    `Infinity`, which strict JSON parsers reject, so a document carrying one
    would fail to parse for exactly the consumer this surface is for. And a
    NaN is not a figure to hand on as one: `null` says no figure was
    measured."""
    if isinstance(node, float):
        return node if math.isfinite(node) else None
    if isinstance(node, dict):
        return {key: _finite_or_null(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_finite_or_null(value) for value in node]
    if isinstance(node, tuple):
        return tuple(_finite_or_null(value) for value in node)
    return node


def _level_row_to_dict(row: "LevelRow") -> Dict[str, Any]:
    """Same device: an indistinguishable row carries `provisional_delta` and no
    `delta`, so no consumer can read a shift that did not resolve as one."""
    doc = _channel_id_fields(row.channel_id)
    doc["resolved"] = isinstance(row.level, ResolvedLevel)
    doc.update(dataclasses.asdict(row.level))
    return doc


def decomposition_to_dict(outcome: "DecompositionOutcome") -> Optional[Dict[str, Any]]:
    """The `decomposition` block of the `--json` document (spec §7).

    None for silence — a run that did not pass the flag — and the CLI then
    omits the key entirely rather than emitting a null.

    A refusal serializes as `{"refusal": {...}}` with NO register keys at all:
    an empty `spread` beside a refusal would let a consumer read "no rows" as
    "nothing to report" (§8). The three registers are emitted together or not
    at all, which is the binding (§5 mechanism 5) in this surface's own terms.

    `verdict` is deliberately absent: the document's top-level `verdict` key is
    that object's one home, and a copy inside this block would be a second.
    The level register's gap is absent for the same reason — it is
    `all_frozen_margin − futures_margin`, both of which are here, so a consumer
    subtracts rather than trusting a stored third figure (§0.1 ruling 2).
    """
    if outcome is None:
        return None
    if isinstance(outcome, DecompositionRefusal):
        refusal: Dict[str, Any] = {"code": outcome.code, "reason": outcome.reason}
        if outcome.channel_id is not None:
            refusal.update(_channel_id_fields(outcome.channel_id))
        return {"refusal": refusal}

    level, reversal = outcome.level, outcome.reversal
    return _finite_or_null({
        "paths": outcome.paths,
        "max_paths": outcome.max_paths,
        "live_channel_ids": list(outcome.live_channel_ids),
        "mean_margin": outcome.mean_margin,
        "sd_margin": outcome.sd_margin,
        "spread": _spread_to_dict(outcome.spread),
        "level": {
            "rows": [_level_row_to_dict(row) for row in level.rows],
            "paths": level.paths,
            "prob_best_base": level.prob_best_base,
            "futures_margin": level.futures_margin,
            "all_frozen_margin": level.all_frozen_margin,
            "all_frozen_path_spread": level.all_frozen_path_spread,
            "all_frozen_deviation": level.all_frozen_deviation,
            "accounted_for": level.accounted_for,
            "leading_channel_id": level.leading_channel_id,
            "unresolved_top_channel_id": level.unresolved_top_channel_id,
        },
        # The two reversal kinds stay two lists, never one with a flag: the
        # split is a property of the model and no ranking crosses it, which a
        # single ordered list would invite (spec §0).
        "reversal": {
            "exact": [dataclasses.asdict(row) for row in reversal.exact],
            "estimated": [dataclasses.asdict(row) for row in reversal.estimated],
            "refused": [dataclasses.asdict(row) for row in reversal.refused],
            "structural_zeros": [_stated_path_to_dict(zero)
                                 for zero in reversal.structural_zeros],
            "no_distance_code": reversal.no_distance_code,
            "no_distance_reason": reversal.no_distance_reason,
        },
    })


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def det_to_dict(det: ComparisonDeterministicResult) -> dict:
    def _opt(r):
        if r is None:
            return None
        return {"total_pv": r.total_pv, "breakdown": r.breakdown,
                "cash_year1": r.cash_year1, "principal_year1": r.principal_year1,
                "appreciation_year1": r.appreciation_year1}

    result = {
        "condo": _opt(det.condo),
        "house": _opt(det.house),
        "rent": _opt(det.rent),
    }
    # Rent N years, then buy: the key exists only on a run that priced one.
    if det.wait is not None:
        result["wait"] = {**_opt(det.wait),
                          "purchase_year": det.wait_central.record.purchase_year}
    if det.income_report is not None:
        rpt = det.income_report

        def _opt_afford(ratios, exceeds):
            if ratios is None:
                return None
            return {"ratios": ratios, "years_exceeding": exceeds}

        result["affordability"] = {
            "annual_incomes": rpt.annual_incomes,
            "threshold": rpt.threshold,
            "rent": _opt_afford(rpt.rent_ratios, rpt.years_rent_exceeds),
            "condo": _opt_afford(rpt.condo_ratios, rpt.years_condo_exceeds),
            "house": _opt_afford(rpt.house_ratios, rpt.years_house_exceeds),
        }
        if rpt.wait_ratios is not None:
            result["affordability"]["wait"] = {
                **_opt_afford(rpt.wait_ratios, rpt.years_wait_exceeds),
                "purchase_year": rpt.wait_purchase_year}
    else:
        result["affordability"] = None
    if det.market_scenario is not None:
        result["market_scenario"] = det.market_scenario
    return result


def mc_to_dict(mc: ComparisonMonteCarloResult) -> dict:
    def _s(s: MonteCarloSummary) -> dict:
        return {"mean": s.mean, "std": s.std, "p5": s.p5, "p50": s.p50, "p95": s.p95}

    def _opt(r):
        if r is None:
            return None
        return _s(r.summary)  # pvs arrays NEVER cross a surface boundary

    result = {
        "condo": _opt(mc.condo),
        "house": _opt(mc.house),
        "rent": _opt(mc.rent),
        "prob_condo_cheapest": mc.prob_condo_cheapest,
        "prob_house_cheapest": mc.prob_house_cheapest,
        "prob_rent_cheapest": mc.prob_rent_cheapest,
    }
    if mc.wait is not None:
        result["wait"] = _opt(mc.wait)
        result["prob_wait_cheapest"] = mc.prob_wait_cheapest
    if mc.affordability_mc is not None:
        result["affordability_mc"] = {
            "threshold": mc.affordability_mc.threshold,
            "prob_condo_exceeds": mc.affordability_mc.prob_condo_exceeds,
            "prob_house_exceeds": mc.affordability_mc.prob_house_exceeds,
            "prob_rent_exceeds": mc.affordability_mc.prob_rent_exceeds,
        }
        if mc.wait is not None:
            result["affordability_mc"]["prob_wait_exceeds"] = mc.affordability_mc.prob_wait_exceeds
    else:
        result["affordability_mc"] = None
    if mc.market_scenario is not None:
        result["market_scenario"] = mc.market_scenario
    return result


# ---------------------------------------------------------------------------
# The read-back block (2026-09-04)
#
# Eight reviewed answers in two days each dropped a line the engine had printed
# — a `[warning]`, the `assistant-typed:` line, the decisiveness rule — though a
# checklist named every one. So the engine assembles them: one ordered block the
# answer carries verbatim, built from the SAME functions that print each line
# (`format_assumptions`, `affordability_lines`, a break-even's own `sentence`,
# `sweep.flip_lines`). A second formatter here would be a second thing to drift.
#
# `user-stated:` is deliberately absent: the user knows their own numbers. What
# has to travel is what the assistant chose, what nothing attributes, and what
# the engine refuses to let pass silently.
# ---------------------------------------------------------------------------

READ_BACK_HEADER = "READ-BACK — carry these lines into any answer, verbatim:"

# The source-echo lines the read-back carries (sources.py builds them).
_SOURCE_PREFIXES = ("sources: none declared", "assistant-typed:", "unattributed:", "anchor-sourced:", "swept:")
_OWNED = ("condo", "house")


def decisiveness_line(verdict: Optional[Verdict]) -> Optional[str]:
    """`decisiveness: <the rule, measured>` — the report's own line, built once.

    None when nothing was compared (no verdict, or a single priced option).
    """
    if verdict is None or verdict.runner_up is None:
        return None
    return f"decisiveness: {verdict.reason}"


def affordability_lines(report: Optional[AffordabilityReport]) -> List[str]:
    """The affordability summary: the header naming the threshold and the caps
    it is judged against, then one line per option (max ratio, breach years).

    Unindented — the text report indents the per-option lines under its own
    header; the read-back carries them as they are.
    """
    if report is None:
        return []
    lines = [
        f"Affordability (threshold: {threshold_percent(report.threshold)} — a GDS-shaped ratio, housing cost incl. "
        f"maintenance over income; the 32% figure is the legacy guideline, CMHC caps GDS at 39%, "
        f"TDS at 44%)"
    ]
    for name, ratios, exceeds in (
        ("Rent", report.rent_ratios, report.years_rent_exceeds),
        ("Condo", report.condo_ratios, report.years_condo_exceeds),
        ("House", report.house_ratios, report.years_house_exceeds),
    ):
        if ratios is not None:
            exceed_str = str(exceeds) if exceeds else "none"
            lines.append(f"{name}: max ratio {max(ratios):.1%}  years exceeding: {exceed_str}")
    if report.wait_ratios is not None:
        exceed_str = str(report.years_wait_exceeds) if report.years_wait_exceeds else "none"
        # Headed like every other option's row, so the one-fact-once filter
        # drops it beside the wait's own breach warning.
        lines.append(f"Wait: max ratio {max(report.wait_ratios):.1%}  years exceeding: "
                     f"{exceed_str} (renting through year {report.wait_purchase_year}, "
                     f"then owning)")
    return lines


def year1_cash_lines(
    det: Optional[ComparisonDeterministicResult],
    econ: Optional[EconomicParams] = None,
) -> List[str]:
    """Year-1 cash, undiscounted: the header, then one line per option — $/yr
    and $/mo, the principal repaid (the part of a payment that is not a cost),
    and the expected appreciation, which is not cash at all.

    Unindented like `affordability_lines`: the text report indents the
    per-option lines under the same header and the read-back carries them as
    they are. Round-four evaluation: the PV $/month equivalent was read as
    out-of-pocket and had the wrong sign for that reading. Round 9: the block
    an answer carries held no cash line, so the answer quoted no cash figure.
    """
    if det is None:
        return []
    rows: List[str] = []
    for name, r in (("Condo", det.condo), ("House", det.house), ("Rent", det.rent)):
        if r is None or r.cash_year1 is None:
            continue
        line = f"{name}: ${r.cash_year1:>10,.0f}/yr ({money(r.cash_year1 / 12)}/mo)"
        if r.principal_year1:
            line += (f" — of which {money(r.principal_year1)} principal repaid; "
                     f"the rest is unrecoverable")
        if r.appreciation_year1:
            # Round 5b: at 0 real growth in nominal mode this is inflation carry
            # alone; say what the growth is so it is not read as a market view.
            how = ("value × nominal growth = real growth composed with inflation; not cash"
                   if econ is not None and econ.mode == "nominal"
                   else "value × real growth, not cash")
            if r.appreciation_net_of_crash_loss:
                how = f"{how}; net of the expected crash loss"
            sign = "−" if r.appreciation_year1 < 0 else ""
            line += (f"; expected appreciation {sign}{money(abs(r.appreciation_year1))} ({how})")
        rows.append(line)
    if det.wait is not None and det.wait.cash_year1 is not None:
        # Year 1 of a wait is always a renting year. The saving is set aside,
        # not spent: it stays the household's own money, so it is named apart.
        saving = det.wait_central.savings[0]
        renting = det.wait.cash_year1 - saving
        rows.append(f"Wait: ${det.wait.cash_year1:>10,.0f}/yr ({money(det.wait.cash_year1 / 12)}/mo)"
                    f" — renting's {money(renting)} plus the {money(saving)} saved toward the "
                    f"year-{det.wait_central.record.purchase_year} purchase, which stays the "
                    f"household's own money")
    if not rows:
        return []
    return ["Year-1 cash (undiscounted; PV totals above credit equity at sale)"] + rows


def _loss_share(p: float) -> str:
    """An expected loss a year at two decimals, a figure that small being the
    whole point, and never printed as zero when it is not."""
    text = f"{p:.2%}"
    if p < 1 and text == "100.00%":
        return "over 99.99%"
    if p > 0 and text == "0.00%":
        return "under 0.01%"
    return text


def _share(p: float) -> str:
    """A probability at one decimal that never prints as certain or as zero when it is not."""
    text = f"{p:.1%}"
    if p < 1 and text == "100.0%":
        return "over 99.9%"
    if p > 0 and text == "0.0%":
        return "under 0.1%"
    return text


def move_out_lines(spec: ComparisonSpec) -> List[str]:
    """The rent's step for a household living with family: its own rent to the
    last year at home, then the apartment's asking rent today, carried forward
    at the market rate the run uses (docs/specs/2026-12-08-living-with-family.md)."""
    rent = spec.rent
    if rent is None or rent.move_out_year is None:
        return []
    from .deterministic import _effective_growth_rate
    real = rent.reset_market_escalation_rate
    if spec.economic.mode == "nominal":
        # the table's form (money.percent): the row says 3.12%, so does this
        rate = (f"{percent(_effective_growth_rate(real, spec.economic))} a year "
                f"({real:.1%} real, rent.reset_market_escalation_rate)")
    else:
        rate = f"{percent(real)} a year, real (rent.reset_market_escalation_rate)"
    return [f"rent: {money(rent.monthly_rent)}/month to year {rent.move_out_year}, then "
            f"{money(rent.reset_to_monthly_rent)}/month (today's asking rent) from year "
            f"{rent.step_year}, carried forward at {rate}"]


def best_guess_lines(spec: ComparisonSpec,
                     prior: Optional[LoadedScenarioPrior] = None) -> List[str]:
    """Where the best guess and the model's schedule place a risk differently
    (2026-09-27): the best guess charges each event once, in the year the
    config places it, and prices the lease reset and the price crash as averages
    rather than as firing in any year, unless every path has the event — a
    chance of 1, or a year the futures draw the crash at 100% in every scenario —
    which the line then says.
    Every hazard-timed event gets the year it is charged, and from
    `EventConfig.hazard_fire_facts` the chance it fires within the horizon and
    the year that chance reaches one half; the reset gets the mix priced, the chance
    behind it and what it does not reach; the crash gets the loss priced, the chance
    and severity behind it, what it does not reach, and the range the futures draw
    when a prior's tilt makes that differ."""
    years = spec.simulation.years
    lines: List[str] = []
    for name in ("condo", "house", "rent"):
        option = getattr(spec, name)
        for event in (option.events if option is not None else []):
            if event.timing_model != "hazard":
                continue
            p, half = event.hazard_fire_facts(years)
            when = (f"and that chance reaches one half by year {half}" if half is not None
                    else "and that chance never reaches one half")
            lines.append(
                f"best guess: {name}.events['{event.name}'] is charged in year "
                f"{_event_year_deterministic(event, years)}; on its hazard schedule the chance "
                f"it fires within the {years} years is {_share(p)}, {when}")
    if spec.rent is not None and spec.rent.reset_hazard > 0:
        hazard = spec.rent.reset_hazard
        market = f"{money(spec.rent.reset_to_monthly_rent)}/mo (rent.reset_to_monthly_rent)"
        reaches = "it reaches the rent's present value, not affordability or year-1 cash"
        if hazard >= 1:
            lines.append(f"best guess: the rent is priced at the market rent of {market} from "
                         f"year 1, since a reset is certain ({_share(hazard)} a year, "
                         f"rent.reset_hazard); {reaches}")
        else:
            # (1 − h)^N can vanish in a float, and only h = 1 makes the reset certain.
            by_horizon = min(1 - (1 - hazard) ** years, 0.9999)
            lines.append(
                f"best guess: the rent is priced at the expected mix of your rent and the "
                f"market rent of {market}, from a reset chance of {_share(hazard)} a year "
                f"(rent.reset_hazard), {_share(by_horizon)} by year {years}; that is an "
                f"average, not a reset in any year; {reaches}")
    for name in _OWNED:
        option = getattr(spec, name)
        shock = option.price_shock if option is not None else None
        if shock is None or shock.annual_hazard <= 0:
            continue
        if prior is None:
            prior = _load_prior_if_any(spec)
        key = f"{name}.price_shock.annual_hazard"
        priced = crash_hazard(shock, 1.0)
        drawn = ""
        certain_years = 0
        if prior is not None:
            rows = prior.rows_for_dwelling(name)
            by_year = [[crash_hazard(shock, crash_tilt(rows, scenario, year))
                        for scenario in SCENARIOS] for year in range(1, years + 1)]
            rates = [rate for year in by_year for rate in year]
            low, high = min(rates), max(rates)
            if low != priced or high != priced:
                rate = _share(low) if low == high else f"{_share(low)} to {_share(high)}"
                drawn = f"; the futures draw the crash at {rate} a year ({key} × the prior's drawdown_weight_tilt)"
                # Each future draws one scenario, so a year drawn at 100% in every
                # scenario has a crash in every future, and "not a crash in any year"
                # would be false of them (the same rule as a stated chance of 1).
                certain_years = sum(1 for year in by_year if min(year) >= 1)
                if certain_years == years:
                    drawn += ", so every future has a crash every year"
                elif certain_years:
                    drawn += (f", so every future has a crash in at least {certain_years} "
                              f"of the {years} years")
        place = "the sale value and maintenance" if name == "house" else "the sale value"
        reaches = f"it reaches {place}, not affordability or year-1 cash"
        loss = _loss_share(1.0 - expected_crash_step(shock))
        severity = _share(expected_severity(shock))
        if priced >= 1 and not drawn and (shock.severity_vol <= 0 or shock.severity_mean <= 0):
            lines.append(f"best guess: the {name}'s value takes a crash of {severity} every year, "
                         f"since a crash is certain ({_share(priced)} a year, {key}) and its "
                         f"size is fixed; {reaches}")
        elif priced >= 1 and not drawn:
            lines.append(f"best guess: the {name}'s value carries an expected crash loss of "
                         f"{loss} a year: a crash every year is certain ({_share(priced)} a year, "
                         f"{key}), and only its size is an average, an expected severity of "
                         f"{severity}; {reaches}")
        else:
            average = ("that is an average" if certain_years
                       else "that is an average, not a crash in any year")
            lines.append(f"best guess: the {name}'s value carries an expected crash loss of "
                         f"{loss} a year, from a crash chance of {_share(priced)} a year ({key}) "
                         f"at an expected severity of {severity}; {average}; {reaches}{drawn}")
    return lines


def _option_lines(echo: Sequence[str], suffix: str) -> List[str]:
    """The per-option assumption lines with one suffix (`financing:`,
    `other costs:`), in the engine's own option order."""
    return [line for name in _OWNED for line in echo if line.startswith(f"{name} {suffix}")]


def next_step_line(
    *,
    verdict: Optional[Verdict] = None,
    det: Optional[ComparisonDeterministicResult] = None,
    prior: Optional[LoadedScenarioPrior] = None,
    break_evens: Sequence[Dict[str, Any]] = (),
) -> Optional[str]:
    """The one run that resolves a coin flip decided under a demographic prior:
    `--break-even <owned>.value_growth_rate`, whose note places the prior's own
    reference drift against the tie band.

    2026-09-04: one round ran exactly that and answered the question; the next
    shipped the coin flip without it. So the block says what to run — naming
    the cheapest owned option, since that is the growth rate in question.

    Silent unless the prior is loaded, Monte Carlo DECIDED the verdict
    (`--no-monte-carlo` falls back to the margin band and has nothing to
    resolve), the verdict is not decisive, and the run is not already that
    break-even.
    """
    if prior is None or det is None or verdict is None:
        return None
    if verdict.rule != "mc_floor" or verdict.decisive:
        return None
    priced = [(name, getattr(det, name)) for name in _OWNED if getattr(det, name) is not None]
    if not priced:
        return None
    option = min(priced, key=lambda pair: pair[1].total_pv)[0]
    key = f"{option}.value_growth_rate"
    if any(result.get("key") == key for result in break_evens):
        return None
    return (f"next: not decisive under the prior — run --break-even {key} to see where "
            f"the prior's drift sits against the tie band")


# The short block (2026-09-05): a user who asked for the gist gets these
# sections alone — the warnings, the source lines, the decisiveness rule —
# closed by ONE engine line counting what the full block adds. Every other
# shape keeps the full block, byte for byte. Two lines ride the short block
# ALONE (2026-09-08: two consecutive rounds of served answers lost these facts
# from the prose): `you said:`, the user's own figures from the source echo,
# and a one-line `tax:` summary standing in for the full `tax:` section. The
# tuple is the order the short block prints its sections in — the two summary
# lines sit between the source lines and `decisiveness:`, whatever position
# their full sections hold in the full block.
_SHORT_ORDER = ("warnings", "sources", "you said", "tax", "move out", "decisiveness")


def you_said_line(echo: Optional[SourceEcho]) -> Optional[str]:
    """`you said: <key>=<value>, …` — the `user` entries of the source echo, in
    the config's own units, for the short block alone. None without a
    `sources:` block or without a `user` key. The full block never carries the
    user's own figures (they are the user's, not the engine's, to restate); the
    gist shape echoes them once so an answer built from it has them to hand.
    """
    if echo is None or not echo.declared:
        return None
    stated = echo.of_class("user")
    if not stated:
        return None
    return "you said: " + ", ".join(f"{entry.key}={entry.formatted}" for entry in stated)


def _read_back_sections(
    spec: ComparisonSpec,
    *,
    warnings: Sequence[str],
    verdict: Optional[Verdict],
    det: Optional[ComparisonDeterministicResult],
    prior: Optional[LoadedScenarioPrior],
    break_evens: Iterable[Dict[str, Any]],
    sweeps: Iterable[Dict[str, Any]],
    raw: Optional[Dict[str, Any]],
    crash_panel: Optional[str] = None,
) -> List[Tuple[str, List[str], List[str]]]:
    """The block as labelled sections, in the block's order — the ONE assembly
    both views are cut from: `(label, lines, short)`, the full block's lines
    and what the short block carries for the section (the same lines, a
    one-line summary, or nothing). The short block's shared lines are a
    subsequence of the full one by construction, and its closing line names
    the labels of what it left out, never a second reading of finished lines
    (a classifier over prefixes would be the second formatter the header of
    this section warns against).
    """
    echo = format_assumptions(spec, prior, raw)
    decisiveness = decisiveness_line(verdict)
    warning_lines = [f"[warning] {warning}" for warning in warnings]
    source_echo = [line for line in echo if line.startswith(_SOURCE_PREFIXES)]
    you_said = you_said_line(spec.sources)
    decisive = [decisiveness] if decisiveness is not None else []
    # The short block's one-line `tax:` summary (2026-09-08), from the same
    # computation the full line reads (`renter_terminal_for`).
    tax_short: List[str] = []
    if spec.tax is not None:
        tax_short = [tax_summary_line(
            spec.tax, renter_terminal_for(spec), spec.simulation.years,
            spec.simulation.discount_rate,
            owned=any(o is not None for o in (spec.condo, spec.house)),
        )]
    sections: List[Tuple[str, List[str], List[str]]] = [
        ("warnings", warning_lines, warning_lines),
        ("sources", source_echo, source_echo),
        # The user's own figures (2026-09-08) — the short block alone; the full
        # block never carried the `user-stated:` line, by design.
        ("you said", [], [you_said] if you_said is not None else []),
        # 2026-09-04 review: `selling_cost_rate` 5% and the discount rate — the
        # two largest numbers the engine set for that run — were named nowhere
        # in the answer, because the block did not carry the line that states
        # them.
        ("defaults applied", [line for line in echo if line.startswith("defaults applied:")], []),
        # The convention the user's rates were read under, each in both forms
        # (2026-09-05): the one line that says what the engine did with the
        # numbers the user typed.
        ("rates", [line for line in echo if line.startswith("rates:")], []),
        # In nominal mode the discount rate in use is the engine's composition
        # of a real figure — the default, or one declared `rates: real`
        # (2026-09-04) — or a quoted figure used as typed, and the `mode:` line
        # is the one that names both; in real mode the rate is the user's own
        # (the `rates:` line has its conversion) or on the `defaults applied:`
        # line, so the block has it.
        ("mode", [line for line in echo if line.startswith("mode:")]
                 if spec.economic.mode == "nominal" else [], []),
        # Living with family (ruling 2026-12-08): the step the rent takes,
        # in both blocks, only with a move-out year; before `decisiveness:`,
        # which the `best guess:` lines follow directly.
        ("move out", move_out_lines(spec), move_out_lines(spec)),
        ("decisiveness", decisive, decisive),
        ("best guess", best_guess_lines(spec, prior), []),
        ("financing", _option_lines(echo, "financing:"), []),
        # The renewal ladder (slice 1, 2026-09-21): a laddered run's payments
        # step, and the path that stepped them is a SCENARIO the user stated,
        # not a figure the engine anchored. An answer that carries the verdict
        # without it never names what produced the verdict.
        ("renewals", _option_lines(echo, "renewals:"), []),
        # The crash panel's grid (docs/specs/2026-10-03-crash-stress-panel.md
        # §3.4): every drop, year and recovery was stated for this run, and the
        # line says it is not a forecast. Absent without --crash-panel.
        ("crash panel", [crash_panel] if crash_panel is not None else [], []),
        # A renewal-rate path file (docs/specs/2026-10-01-renewal-rate-path-file.md
        # §7): the file, its central row and its band, which the renewals: lines
        # above price.
        ("renewal rate paths",
         [line for line in echo if line.startswith("renewal rate paths:")], []),
        ("purchase costs", _option_lines(echo, "purchase costs:"), []),
        # The tax treatment of the two sides' money (2026-09-05): the `tax:`
        # line and each first-time purchase's `hbp:` line — the rate the run
        # used and where the renter's money sits are facts an answer must carry.
        # The short block carries the one-line summary in their place.
        ("tax", [line for line in echo if line.startswith("tax:")] + _option_lines(echo, "hbp:"),
         tax_short),
        # Cash beside the PV view: an answer that carries only present values
        # has no figure for the question every user asks first ("what leaves
        # my account each month?") and reads the PV $/month equivalent as that
        # figure.
        ("year-1 cash", year1_cash_lines(det, spec.economic), []),
        ("other costs", _option_lines(echo, "other costs:"), []),
        # Rent now, buy later: the saving, the purchase year, the loan's rate
        # and whose it is, and the conventions that move the wait's figure.
        ("wait", list(det.wait_central.read_back)
                 if det is not None and det.wait_central is not None else [], []),
    ]
    affordability: List[str] = []
    if det is not None:
        # One fact once (2026-09-04): an option's breach is already a
        # `[warning]` line above — the section keeps its header (the threshold
        # and the caps) and the max-ratio line of every option no warning
        # names. The warning is never the line that goes.
        warned = {w.split()[1] for w in warnings
                  if w.startswith("affordability: ") and " housing cost exceeds " in w}
        affordability = [line for line in affordability_lines(det.income_report)
                         if not any(line.startswith(f"{name.capitalize()}: max ratio")
                                    for name in warned)]
    sections.append(("affordability", affordability, []))
    break_evens = list(break_evens)
    thresholds: List[str] = []
    if break_evens:
        # Local import for the same reason as `sweep_lines` below: break_even
        # reaches this module through sweep, so the dependency runs one way at
        # import time.
        from .break_even import read_back_block
    notes_said: List[str] = []
    for result in break_evens:
        # The header, the base threshold, every `across` re-solution (without
        # these the block carried the base solve alone, and an answer reduced
        # a whole years bracket to one number) and the note — each fact once.
        thresholds.extend(read_back_block(result))
        if result.get("note"):
            notes_said.append(result["note"])
    sections.append(("thresholds", thresholds, []))
    sweeps = list(sweeps)
    sweep_block: List[str] = []
    if sweeps:
        # Local import: sweep.py imports this module for its per-point Monte
        # Carlo serialization, so the dependency runs one way at import time.
        from .sweep import sweep_lines
        for result in sweeps:
            sweep_block.extend(sweep_lines(result))
            note = result.get("note")
            if note and note not in notes_said:  # a price scan's note, said once
                sweep_block.append(f"sweep {result['key']} note: {note}")
                notes_said.append(note)
    sections.append(("sweeps", sweep_block, []))
    next_step = next_step_line(verdict=verdict, det=det, prior=prior,
                               break_evens=break_evens)
    sections.append(("next step", [next_step] if next_step is not None else [], []))
    return sections


def read_back_lines(
    spec: ComparisonSpec,
    *,
    warnings: Sequence[str] = (),
    verdict: Optional[Verdict] = None,
    det: Optional[ComparisonDeterministicResult] = None,
    prior: Optional[LoadedScenarioPrior] = None,
    break_evens: Iterable[Dict[str, Any]] = (),
    sweeps: Iterable[Dict[str, Any]] = (),
    raw: Optional[Dict[str, Any]] = None,
    short: bool = False,
    crash_panel: Optional[str] = None,
) -> List[str]:
    """Every line an honest answer has to carry, in one order, ready to paste.

    Order: the `[warning]` lines; the source classes the user did not state (or
    the one line saying no `sources:` block was declared); the `defaults
    applied:` line, so the numbers the ENGINE chose are named with their
    citations; the `rates:` line — the convention the typed rates were read
    under and each one in both forms, as quoted and in use; in nominal mode the
    `mode:` line, which names the discount rate stated and the rate in use
    (a real figure composed, or a quoted figure used as typed); the
    rent's step, with a move-out year; the decisiveness rule; the `best guess:` lines;
    each option's financing line, its `renewals:` line, the `crash panel:`
    line when `crash_panel` (that line) is given, and its
    `purchase costs:` line; the year-1 cash view; each option's other-costs
    line with its citation or `no anchor match`; with a wait, its own `wait …:`
    lines; the affordability summary;
    each break-even's sentence, its re-solutions across a sweep, and the
    block's note; each sweep's flip lines; and, on a coin flip under a prior,
    the run that would resolve it.

    `short=True` (2026-09-05, the gist shape): the `[warning]` lines, the
    source lines and the `decisiveness:` line — a subsequence of the full
    block — plus two lines of its own (2026-09-08), between the source lines
    and `decisiveness:`: `you said:`, the user-stated figures of the source
    echo (only when `sources:` declares a `user` key), and a one-line `tax:`
    summary when a `tax:` block is present (the full block keeps its full
    `tax:` line); closed by one line counting the lines the full block has
    beyond the short body and naming their sections (`full read-back: <n>
    more lines (defaults applied, financing, …) — rerun with --read-back
    full`); no closing line when nothing was left out. Every warning reaches
    the user either way. With `rent.move_out_year` both blocks carry the
    rent's step, before `decisiveness:` (2026-12-08).
    """
    sections = _read_back_sections(
        spec, warnings=warnings, verdict=verdict, det=det, prior=prior,
        break_evens=break_evens, sweeps=sweeps, raw=raw, crash_panel=crash_panel,
    )
    full = [line for _, lines, _ in sections for line in lines]
    if not short:
        return full
    carried = {label: lines for label, _, lines in sections}
    kept = [line for label in _SHORT_ORDER for line in carried[label]]
    # What the full block adds: its lines beyond the short body (a summary
    # stands in for the section it summarizes), and the sections whose full
    # lines the short block does not carry as they stand.
    count = len(full) - len(kept)
    named = [label for label, lines, short_lines in sections if lines and short_lines != lines]
    if count > 0:
        kept.append(f"full read-back: {count} more line{'s' if count != 1 else ''} "
                    f"({', '.join(named)}) — rerun with --read-back full")
    return kept
