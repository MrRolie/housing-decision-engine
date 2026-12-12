"""Parameter sweeps — the flip point on ANY input (2026-09-02, user-model evaluation).

Every trial run's assistant hand-rolled sed loops over throwaway YAML copies to
find where the verdict flips on horizon, growth or price. This does it once,
through the same loader (so every point is validated and echoes its defaults)
and the same verdict rule as the main run.
"""
from __future__ import annotations

import copy
import dataclasses
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .money import money
from .anchors import _ECHO_ALIASES, ANCHORS
from .config import ConfigValidationError, load_config_dict
from .config import single_path_run
from .deterministic import compute_deterministic
from .models import ComparisonDeterministicResult, ComparisonSpec, _against, compute_verdict
from .monte_carlo import run_monte_carlo
from .mortgage_insurance import costs_before_premium_tax
from .rates import RateConventionError, compose, deflate, is_convertible, resolve_convention
from .serialization import mc_to_dict
from .sources import MONEY_LEAVES, option_lines, split_line_key

# Inputs the parser reads as integers.
INT_KEYS = frozenset({
    "years", "simulation.years", "simulation.num_sims", "simulation.random_seed",
    "condo.mortgage_term_years", "house.mortgage_term_years",
    "condo.mortgage_renewal_years", "house.mortgage_renewal_years",
    "tax.fhsa.years_until_purchase", "wait.years",
    # rev-r6 D1: swept as a fraction it printed "=300.00%";
    # tests/test_int_keys.py enumerates every whole-number key in the schema
    "rent.move_out_year",
})
# The options a row can price, in the order every table prints them: the wait
# (rent now, buy later) only when the config has a `wait:` block.
OPTIONS = ("condo", "house", "rent", "wait")
# Keys that live at the YAML top level even when addressed through simulation.*
_TOP_LEVEL = {"years", "discount_rate"}


def parse_sweep(arg: str) -> Tuple[str, List[Any]]:
    """'KEY=v1,v2,...' or 'KEY=start:stop:n' -> (key, values)."""
    key, sep, spec = arg.partition("=")
    key, spec = key.strip(), spec.strip()
    if not sep or not key or not spec:
        raise ValueError(f"--sweep expects KEY=v1,v2,... or KEY=start:stop:n, got {arg!r}")
    if ":" in spec:
        parts = spec.split(":")
        if len(parts) != 3:
            raise ValueError(f"--sweep range form is start:stop:n, got {spec!r}")
        start, stop, n = float(parts[0]), float(parts[1]), int(parts[2])
        if n < 2:
            raise ValueError("--sweep range needs n >= 2 points")
        values: List[Any] = [float(x) for x in np.linspace(start, stop, n)]
    else:
        values = [float(x) for x in spec.split(",") if x.strip()]
    if not values:
        raise ValueError(f"--sweep {key}: no values")
    if key in INT_KEYS:
        values = [int(round(v)) for v in values]
    return key, values


def dedupe(key: str, values: List[Any]) -> Tuple[List[Any], Optional[str]]:
    """Distinct grid points in the order asked for, and the note when some
    collapsed. `--sweep years=7:8:5` casts to [7, 7, 8, 8, 8]: five rows, three
    of them the same answer, and no hint that the range was finer than the
    input's grain (2026-09-03 review)."""
    seen: List[Any] = []
    for v in values:
        if v not in seen:
            seen.append(v)
    if len(seen) == len(values):
        return seen, None
    why = ("the input takes whole numbers only" if key in INT_KEYS
           else "the same value was asked for more than once")
    return seen, (
        f"{len(values)} requested points collapse to {len(seen)} distinct values — {why}, "
        f"so duplicates were dropped (order kept); widen the range or ask for fewer points"
    )


# Dollar-denominated inputs that are price-proportional in reality: a price scan
# re-derives nothing about them, so they stay sized for the seed price. The
# check reads the RAW YAML, not the parsed spec, so a figure the loader itself
# derived from the price is never flagged.
_PRICE_PROPORTIONAL_DOLLARS = ("purchase_costs", "financed_purchase_costs")
_PROPORTIONAL_COST_NAMES = ("tax", "insurance")


def price_scan_note(raw: Dict[str, Any], key: str) -> Optional[str]:
    """The coherence note for a break-even or sweep that moves an owned
    option's `initial_value` while a price-proportional input is stated in
    dollars — the band it reports moves once those inputs scale (one reviewed
    answer's "buying wins above $346k" moved ~$50k, another's edge $35k)."""
    option, _, field = key.rpartition(".")
    if field != "initial_value" or option not in ("condo", "house"):
        return None
    block = raw.get(option)
    if not isinstance(block, dict) or not block.get("initial_value"):
        return None
    held: List[str] = []
    for dollar_key in _PRICE_PROPORTIONAL_DOLLARS:
        amount = block.get(dollar_key)
        if amount:
            held.append(f"{option}.{dollar_key}={money(float(amount))}")
    for cost in block.get("other_recurring_costs") or []:
        if not isinstance(cost, dict) or not cost.get("annual_amount"):
            continue
        name = str(cost.get("name", ""))
        if any(word in name.lower() for word in _PROPORTIONAL_COST_NAMES):
            held.append(f"{option}.other_recurring_costs[{name}]="
                        f"{money(float(cost['annual_amount']))}/yr")
    if not held:
        return None
    return (
        f"held fixed in dollars while the price moves: {', '.join(held)} — sized for "
        f"{money(float(block['initial_value']))}, this understates owner costs above it "
        f"(favours buying) and overstates them below (favours renting); use "
        f"property_tax_rate / purchase_costs_rate to scale them"
    )


def stated_path(raw: Dict[str, Any], key: str) -> Optional[List[float]]:
    """The rates the config states for `key` when it states a PATH of two or
    more different rates, else None — the one test of "a path" that both the
    sweep's note and the reversal register's note read. A path of one repeated
    rate is one figure, and a value that is not a list of numbers is no path."""
    base = base_value(raw, key)
    if not isinstance(base, list) or len(base) < 2:
        return None
    if not all(isinstance(item, (int, float)) and not isinstance(item, bool)
               for item in base):
        return None
    if len({float(item) for item in base}) < 2:
        return None
    return [float(item) for item in base]


def flattened_path_note(raw: Dict[str, Any], key: str) -> Optional[str]:
    """The coherence note for a sweep or break-even over a key the config
    states as a PATH — a renewal ladder.

    `with_value` sets one YAML leaf, so every grid point replaces the whole
    stated path with ONE figure applied at every renewal. The threshold that
    comes back is that flat rate, not the rate at the next renewal, and the
    config's own base case is not a point on the grid. Reported for the same
    reason `price_scan_note` is: the answer quotes a schedule no grid point
    priced (2026-09-21).

    A path of one repeated rate IS one figure, and a grid point at that figure
    prices it exactly, so it gets no note: "not a point on this grid" would be
    false of it. Which keys are such a path is `stated_path`'s answer.
    """
    path = stated_path(raw, key)
    if path is None:
        return None
    stated = ", ".join(_fmt_value(key, item) for item in path)
    return (
        f"the config states {key} as a path ({stated}); every grid point replaces the "
        f"whole path with ONE figure applied at each renewal, so the threshold reported "
        f"is a flat renewal rate rather than the rate at the next renewal, and the stated "
        f"path is not a point on this grid"
    )


def base_value(raw: Dict[str, Any], key: str) -> Optional[Any]:
    """The value the raw YAML states for a dotted key (the `simulation.years` /
    `simulation.discount_rate` aliases read the top level; a named cost line's
    leaf through `<opt>.other_recurring_costs.<name>.<leaf>`), or None."""
    split = split_line_key(key)
    if split is not None:
        option, line_name, leaf = split
        named = [line for line in option_lines(raw, option) if str(line.get("name")) == line_name]
        return named[0].get(leaf) if len(named) == 1 else None
    parts = key.split(".")
    if len(parts) == 2 and parts[0] == "simulation" and parts[1] in _TOP_LEVEL:
        parts = [parts[1]]
    node: Any = raw
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    if parts[-1] == "mortgage_renewal_rates" and isinstance(node, list) and len(node) == 1:
        # one renewal figure, as the loader reads it: `[x]` is `x` (trial 15 A
        # K3: the list carried no lead steps, so its threshold named a winner
        # beside an about-even lead, and its row had no cell)
        return node[0]
    return node


def cover_price(raw: Dict[str, Any], name: str) -> Optional[Tuple[float, float]]:
    """(price, purchase_costs at it): the price at which a stated
    `cash_available` stops covering 20% down, solved THROUGH the loader so the
    closing costs are the ones the engine would derive at that price — a
    `purchase_costs_rate`, a `land_transfer_tax: auto` schedule with its
    brackets, the premium tax — rather than the seed price's dollar figure
    held fixed (2026-09-04). None without `cash_available`, or when no price
    in reach covers 20% down.

    The netted down payment falls as the price rises (costs scale, and past
    the line the premium tax comes out of the pile too), so the sign of
    `down − 20% × price` brackets the fixed point and bisection finds it; a
    probe the loader refuses is read as beyond the covered range.
    """
    block = raw.get(name)
    if not isinstance(block, dict) or "cash_available" not in block:
        return None
    key = f"{name}.initial_value"

    def gap(price: float) -> Optional[float]:
        try:
            option = getattr(load_at(raw, key, price), name)
        except (ConfigValidationError, ValueError):
            return None
        if option is None or option.down_payment is None:
            return None
        return option.down_payment - 0.20 * price

    try:
        option = getattr(load_config_dict(raw), name)
    except (ConfigValidationError, ValueError):
        return None
    seed = (option.cash_available - costs_before_premium_tax(option)) / 0.20
    if seed <= 0:
        return None
    lo, hi = seed / 2, seed * 2
    g_lo, g_hi = gap(lo), gap(hi)
    for _ in range(8):
        if g_lo is not None and g_lo <= 0:
            lo, g_lo = lo / 2, gap(lo / 2)
        elif g_hi is not None and g_hi > 0:
            hi, g_hi = hi * 2, gap(hi * 2)
        else:
            break
    if g_lo is None or g_lo <= 0:
        return None
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        g = gap(mid)
        if g is None or g <= 0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-7 * max(1.0, hi):
            break
    return lo, getattr(load_at(raw, key, lo), name).purchase_costs


def one_sided_sweep_warning(raw: Dict[str, Any], key: str, values: List[Any]) -> Optional[str]:
    """The warning for a sweep over a key the ASSISTANT typed whose grid lies
    entirely above or entirely below the placeholder: one direction of the
    guess is tested and the other is not (2026-09-04 — an Ontario tax
    placeholder swept upward only was read as a sensitivity test). Quiet for a
    user-stated or undeclared key, and for a grid that straddles or touches
    the base value."""
    sources = raw.get("sources")
    parts = key.split(".")
    if len(parts) == 2 and parts[0] == "simulation" and parts[1] in _TOP_LEVEL:
        parts = [parts[1]]
    if not isinstance(sources, dict) or sources.get(".".join(parts)) != "assistant":
        return None
    base = base_value(raw, key)
    if not values or isinstance(base, bool):
        return None
    if isinstance(base, (int, float)):
        low = high = float(base)
        shown = _fmt_value(key, base if key in INT_KEYS else float(base))  # as the grid prints
    elif (isinstance(base, list) and base and all(
            isinstance(item, (int, float)) and not isinstance(item, bool)
            for item in base)):
        # A list placeholder — a renewal ladder — has no single figure to sit
        # above or below, so the grid is read against its whole span. Returning
        # None here instead left the guard silently absent on the one documented
        # sweepable key whose form is a list (2026-09-21).
        low, high = float(min(base)), float(max(base))
        shown = ", ".join(_fmt_value(key, float(item)) for item in base)
    elif base is None:
        return None
    else:
        # A surface that cannot evaluate its own condition says so rather than
        # returning the quiet that means "both directions tested".
        return (f"sweep of {key}: the placeholder the config states is not a number, so "
                f"whether this grid tests both directions of the guess could not be "
                f"evaluated — check it by hand")
    if all(v > high for v in values):
        side = "ABOVE"
    elif all(v < low for v in values):
        side = "BELOW"
    else:
        return None
    return (f"sweep of {key} covers only values {side} the placeholder "
            f"{shown}; the other direction is untested")


def join_notes(*notes: Optional[str]) -> Optional[str]:
    """The notes a block carries, as one sentence-joined string (or None)."""
    present = [n for n in notes if n]
    return "; ".join(present) if present else None


def affordability_of(det: ComparisonDeterministicResult) -> Optional[Dict[str, Dict[str, Any]]]:
    """Per-option `{max_ratio, years_exceeding}`, or None without an `income`
    block. Round 6: a maintenance bracket moved the affordability ratio from
    34% to 37% in every year and the lane's command could not see it; round 7:
    an answer called a price range "cheaper on average" while the engine's own
    ratios there were above the cap the answer itself quoted."""
    report = det.income_report
    if report is None:
        return None
    return {
        name: {"max_ratio": max(ratios), "years_exceeding": exceeds}
        for name, ratios, exceeds in (
            ("condo", report.condo_ratios, report.years_condo_exceeds),
            ("house", report.house_ratios, report.years_house_exceeds),
            ("rent", report.rent_ratios, report.years_rent_exceeds),
            ("wait", report.wait_ratios, report.years_wait_exceeds),
        )
        if ratios
    }


# The source class of a key a sweep or break-even overrode: the grid point's
# value is the scan's, not whoever declared the base value's. `with_value`
# marks the lifted declaration with this and `load_at` relabels the echo —
# the loader itself never sees the marker.
SWEEP_SOURCE = "sweep"


def with_value(raw: Dict[str, Any], key: str, value: Any, *, tie: bool = True) -> Dict[str, Any]:
    """A deep copy of the raw YAML mapping with one dotted key set.

    A `sources:` declaration on that key is marked `sweep`: an `anchor:<name>`
    declaration is validated against the anchor's figure at load time, and a
    scan that moves the key would otherwise be refused at every off-anchor
    point (2026-09-04). The base run still validates it — only the copy a grid
    point loads is relabelled. Load the copy through `load_at`.

    A cost line is reached by the name path `sources:` accepts,
    `<opt>.other_recurring_costs.<line name>.<leaf>` (2026-09-08): the list
    is resolved by each line's `name`, and a name no line carries is refused
    naming the lines that exist.
    """
    from .answer_tables import tied_ladder
    tied = tied_ladder(raw, key) if tie else None
    doc = copy.deepcopy(raw)
    if tied is not None:
        # judge12 J3: the table's "now and at renewal" row is one figure, so
        # a break-even moves its renewal with it, in the form it was typed; a
        # sweep, the lender's stress test and their probes move the rate
        # alone (`tie=False`), as they always have
        option, leaf = tied.split(".")
        doc[option][leaf] = [value] if isinstance(raw[option][leaf], list) else value
        if isinstance(doc.get("sources"), dict) and tied in doc["sources"]:
            doc["sources"][tied] = SWEEP_SOURCE
    split = split_line_key(key)
    if split is not None:
        _set_named_line(doc, key, *split, value)
        declared = key
    else:
        parts = key.split(".")
        if len(parts) == 2 and parts[0] == "simulation" and parts[1] in _TOP_LEVEL:
            parts = [parts[1]]
        node: Any = doc
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError(f"cannot sweep {key}: {part} is not a mapping")
        node[parts[-1]] = value
        declared = ".".join(parts)
    sources = doc.get("sources")
    if isinstance(sources, dict) and declared in sources:
        sources[declared] = SWEEP_SOURCE
    return doc


def _set_named_line(doc: Dict[str, Any], key: str, option: str, line_name: str,
                    leaf: str, value: Any) -> None:
    """Set one leaf of the `other_recurring_costs` line named `line_name`, in
    place — or refuse, always naming what exists."""
    lines = option_lines(doc, option)
    if not lines:
        raise ValueError(f"cannot sweep {key}: {option} has no other_recurring_costs lines")
    named = [line for line in lines if str(line.get("name")) == line_name]
    if not named:
        existing = ", ".join(repr(str(line.get("name"))) for line in lines)
        raise ValueError(f"cannot sweep {key}: {option}.other_recurring_costs has no line "
                         f"named {line_name!r} — lines named {existing}")
    if len(named) > 1:
        raise ValueError(f"cannot sweep {key}: two {option}.other_recurring_costs lines are "
                         f"named {line_name!r} — give each a distinct name")
    named[0][leaf] = value


def load_at(raw: Dict[str, Any], key: str, value: Any, *, tie: bool = True) -> ComparisonSpec:
    """The spec at one grid point: `with_value` and the loader, with every
    declaration a scan lifted echoed as `sweep` rather than re-validated.

    One entry for every scan path (the sweep rows, the threshold solver, its
    cliff and affordability probes), so no path can load the copy raw and
    trip over the marker."""
    return load_marked(with_value(raw, key, value, tie=tie))


def load_marked(raw: Dict[str, Any]) -> ComparisonSpec:
    """The loader for a config that may carry a scan's `sweep` marker (a row
    of a second input's sweep, re-solved), leaving `raw` untouched."""
    doc = copy.deepcopy(raw)
    sources = doc.get("sources")
    swept = ([k for k, v in sources.items() if v == SWEEP_SOURCE]
             if isinstance(sources, dict) else [])
    # The marker loads as `user` — always valid for a key the config states,
    # and it keeps the entry the relabel needs: a cost line declared by name
    # is echoed per leaf only while some line of its option is declared, so
    # deleting the one declaration would drop the swept line's entry with it
    # (2026-09-08).
    for k in swept:
        sources[k] = "user"
    spec = load_config_dict(doc)
    if swept and spec.sources is not None:
        spec.sources = dataclasses.replace(spec.sources, entries=tuple(
            dataclasses.replace(e, source=SWEEP_SOURCE, anchor=None) if e.key in swept else e
            for e in spec.sources.entries))
    return spec


def run_sweep(raw: Dict[str, Any], key: str, values: List[Any], *, monte_carlo: bool = True) -> Dict[str, Any]:
    """Re-run the comparison at each value; rows carry per-option totals and the
    shared verdict; flips mark consecutive points whose cheapest option differs.
    Duplicate grid points collapse (the block says so), and a scan that moves a
    price while a price-proportional input is stated in dollars carries the
    coherence note."""
    values, collapse = dedupe(key, values)
    pi = real_equivalent_inflation(raw, key)
    rows: List[Dict[str, Any]] = []
    # each point's plans as the table names them (the wait's purchase year
    # can move along the grid), for the plain lines only
    names: Dict[Any, Dict[str, str]] = {}
    from .ranking import table_name
    for v in values:
        try:
            spec = load_at(raw, key, v, tie=False)
            # A wait whose best-guess pile never reaches the purchase is
            # refused by the central line, so at the point, not at load.
            det = compute_deterministic(spec)
        except (ConfigValidationError, ValueError) as e:
            rows.append({"value": v, "error": str(e).splitlines()[-1]})
            continue
        k = det.wait_central.record.purchase_year if det.wait_central is not None else None
        names[v] = {o: table_name(spec, o, k) for o in OPTIONS if getattr(det, o, None) is not None}
        single = single_path_run(spec)
        mc = run_monte_carlo(spec) if (monte_carlo and not single) else None
        verdict = compute_verdict(det, mc, years=spec.simulation.years,
                                  discount_rate=spec.simulation.discount_rate, single_path=single)
        row: Dict[str, Any] = {
            "value": v,
            "totals": {k: getattr(det, k).total_pv for k in OPTIONS
                       if getattr(det, k) is not None},
            "best": verdict.best, "runner_up": verdict.runner_up,
            "margin_pv": verdict.margin_pv, "margin_frac": verdict.margin_frac,
            "decisive": verdict.decisive, "state": verdict.state, "rule": verdict.rule,
            "prob_best": verdict.prob_best,
            "mc_mean_best": verdict.mc_mean_best, "reason": verdict.reason,
            # The Monte Carlo majority, beside the deterministic best — the
            # verdict's own, so a row's `state` and its `mc_best` cannot
            # disagree. `prob_best` answers "how often is the deterministic
            # winner cheapest?", `mc_prob_best` "how often is the most likely
            # winner cheapest?" — never the same question; when the two name
            # different options the row's `state` is `disagreement` and its
            # `decisive` is False (ruled 2026-09-04: served answers showed a
            # table reading "rent, not decisive" beside a 66% house column).
            "mc_best": verdict.mc_best, "mc_prob_best": verdict.mc_prob_best,
            "affordability": affordability_of(det),
            # The insured tier the loader derived at this point, per owned
            # option — a price scan walks the loan-to-value across tier edges.
            "insured": insured_of(spec),
            "monte_carlo": (
                {k: v for k, v in mc_to_dict(mc).items() if k in OPTIONS and v is not None}
                if mc is not None else None
            ),
        }
        # A renewal-rate path file's central row depends on the priced
        # renewals, so on the horizon: each point names the row its own load
        # chose (docs/specs/2026-10-01-renewal-rate-path-file.md §5). Absent
        # without a file.
        if spec.renewal_rate_paths is not None:
            row["central_row"] = spec.renewal_rate_paths.central_index
        row["sentence"] = point_sentence(key, row, pi=pi)
        rows.append(row)
    flips, mc_mean_flips = find_flips(rows)
    out: Dict[str, Any] = {"key": key, "values": values, "rows": rows,
                           "base_value": base_value(raw, key),
                           # set when the points are quoted rates in a nominal
                           # run: the labels carry their real equivalent
                           "real_equivalent_inflation": pi,
                           "flips": flips, "mc_mean_flips": mc_mean_flips,
                           "mc_majority_flips": track_flips(rows, "mc_best"),
                           "lead_changes": lead_changes(raw, key, rows, names)}
    note = join_notes(collapse, price_scan_note(raw, key),
                      flattened_path_note(raw, key))
    if note:
        out["note"] = note
    return out


def insured_of(spec: ComparisonSpec) -> Dict[str, float]:
    """`{option: premium rate}` for every owned option whose derived mortgage
    insurance is required at this point; empty otherwise."""
    out: Dict[str, float] = {}
    for name in ("condo", "house"):
        option = getattr(spec, name, None)
        record = getattr(option, "mortgage_insurance", None)
        if record is not None and record.required:
            out[name] = record.rate
    return out


def _aff_tuple(entry: Dict[str, Any]) -> Tuple[float, Tuple[int, ...]]:
    return (round(float(entry["max_ratio"]), 6), tuple(entry["years_exceeding"]))


def constant_options(point_sets: Any) -> Dict[str, Dict[str, Any]]:
    """The options whose affordability — highest ratio and breach years — is
    identical in EVERY per-option mapping given (one per quoted point). A
    price-invariant ratio (the renter's, on a price scan) is one fact, stated
    once rather than at every point (2026-09-04)."""
    sets = [s for s in point_sets if s]
    if not sets:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for option in OPTIONS:
        if all(option in s for s in sets):
            first = _aff_tuple(sets[0][option])
            if all(_aff_tuple(s[option]) == first for s in sets):
                out[option] = sets[0][option]
    return out


def _breaches(entry: Dict[str, Any]) -> str:
    years = entry["years_exceeding"]
    return f"breaches years {list(years)}" if years else "breaches none"


def _over(row: Dict[str, Any]) -> str:
    """The option a point's margin is measured against (judge round 6: three
    margins were retold against the wrong option); none with one priced."""
    return f" over {row['runner_up']}" if row.get("runner_up") else ""


def point_sentence(
    key: str, row: Dict[str, Any], *, base: bool = False,
    drop_affordability: Any = (), drop_insured: Any = (), pi: Optional[float] = None,
) -> str:
    """One grid point in words: `<key>=<v>: best <opt> by $<margin> (<pct>% of
    <opt> PV)[, P(best) <p>%][, insured <opt> <tier>%][, affordability <opt>
    max <r>% breaches years […]][, central row <i>]` — only the clauses whose
    data the run has; the last only on a renewal-rate path file run.
    On a disagreement point the verdict clause names both sides instead:
    `<key>=<v>: best guess <opt> by $<margin> (<pct>% of <opt> PV), most
    futures <other> (<p>%) — disagree`, the other clauses unchanged.

    `base` marks the point equal to the base config and keeps its verdict
    clauses alone: its affordability and financing are already in the block.
    `drop_*` name the options a header stated once for every point. `pi` is
    `real_equivalent_inflation` for the key: set, the label carries the
    point's real equivalent (2026-09-08).
    """
    head = f"{key}={point_label(key, row['value'], pi)}" + (" (= base)" if base else "")
    if "error" in row:
        return f"{head}: refused: {row['error']}"
    best = row["best"]
    if row.get("state") == "disagreement":
        parts = [f"best guess {best} by {money(row['margin_pv'])}{_over(row)} "
                 f"({row['margin_frac']:.1%} of {best} PV), "
                 f"most futures {row['mc_best']} ({row['mc_prob_best']:.0%}) — disagree"]
    else:
        parts = [f"best {best} by {money(row['margin_pv'])}{_over(row)} "
                 f"({row['margin_frac']:.1%} of {best} PV)"]
        prob = row.get("prob_best")
        if prob is not None:
            measured, _ = _against(prob, ANCHORS["verdict.prob_floor"].value)
            parts.append(f"P(best) {measured}" + (" (at the floor)" if at_the_floor(prob) else ""))
    if not base:
        for option, rate in (row.get("insured") or {}).items():
            if option not in drop_insured:
                parts.append(f"insured {option} {rate:.2%}")
        aff = row.get("affordability") or {}
        clauses = [f"{option} max {aff[option]['max_ratio']:.1%} {_breaches(aff[option])}"
                   for option in OPTIONS
                   if option in aff and option not in drop_affordability]
        if clauses:
            parts.append("affordability " + "; ".join(clauses))
    # Every point, the base one included: the row is the point's own.
    if "central_row" in row:
        parts.append(f"central row {row['central_row']}")
    return f"{head}: " + ", ".join(parts)


def sweep_lines(result: Dict[str, Any]) -> List[str]:
    """The read-back lines of one sweep: a header naming the sweep and what
    holds at every point, one line per grid point, then the flip lines."""
    key, rows = result["key"], result["rows"]
    ok = [r for r in rows if "error" not in r]
    pi = result.get("real_equivalent_inflation")
    clauses: List[str] = [quoted_points_clause(key, pi)] if pi is not None else []
    sets = [r.get("affordability") for r in ok]
    constant = constant_options(sets) if ok and all(sets) and len(ok) > 1 else {}
    if constant:
        clauses.append("affordability " + "; ".join(
            f"{o} max {e['max_ratio']:.1%} {_breaches(e)}" for o, e in constant.items())
            + " at every point")
    insured = ok[0].get("insured") if ok else None
    same_tier = bool(insured) and len(ok) > 1 and all(r.get("insured") == insured for r in ok)
    if same_tier:
        clauses.append(", ".join(f"insured {o} {rate:.2%}" for o, rate in insured.items())
                       + " at every point")
    head = f"sweep {key} ({len(rows)} points" + ("; " + "; ".join(clauses) if clauses else "") + ")"
    base = result.get("base_value")
    lines = [head]
    for r in rows:
        is_base = (isinstance(base, (int, float)) and not isinstance(base, bool)
                   and abs(float(r["value"]) - float(base)) <= 1e-12 * max(1.0, abs(float(base))))
        lines.append(point_sentence(key, r, base=is_base,
                                    drop_affordability=constant.keys(),
                                    drop_insured=(insured or {}).keys() if same_tier else (),
                                    pi=pi))
    lines.extend(flip_lines(result))
    return lines


def track_flips(rows: List[Dict[str, Any]], field: str) -> List[Dict[str, Any]]:
    """Consecutive points whose value of `field` differs — a refused point (or a
    point with nothing to compare) ends the run rather than joining two sides
    that were never adjacent."""
    out: List[Dict[str, Any]] = []
    prev = None
    for row in rows:
        if "error" in row or row.get(field) is None:
            prev = None
            continue
        if prev is not None and row[field] != prev[field]:
            out.append({"from_value": prev["value"], "from_best": prev[field],
                        "to_value": row["value"], "to_best": row[field]})
        prev = row
    return out


# The swept input in plain words (rev-r8 S2): by the key's last part, after
# its owner ("the house's price growth"); a part not listed reads as its own
# words, underscores spaced.
_LEAF_WORDS = {
    "value_growth_rate": "price growth", "annual_maintenance_rate": "maintenance",
    "mortgage_rate": "mortgage rate", "mortgage_renewal_rates": "renewal rate",
    "initial_value": "price", "cash_available": "cash available",
    "down_payment": "down payment", "purchase_costs": "closing costs",
    "selling_cost_rate": "selling costs", "fee_escalation_rate": "fee growth",
    "reserve_growth_rate": "reserve-fund growth", "monthly_rent": "rent",
    "rent_escalation_rate": "rent growth", "investment_return_rate": "investment return",
    "reset_market_escalation_rate": "apartment rent growth",
    "invested_down_payment": "invested savings", "monthly_saving": "monthly saving",
    "income_growth_rate": "income growth", "annual_income": "income",
    "inflation_rate": "inflation rate", "discount_rate": "discount rate",
    "escalation_rate": "growth", "annual_amount": "",
    # rev-r11 S3: every key a break-even or a sweep takes, in plain words
    "mortgage_term_years": "amortization", "mortgage_renewal_years": "term to each renewal",
    "financed_purchase_costs": "financed closing costs",
    "reserve_initial_balance": "reserve-fund balance today",
    "reserve_contribution_rate": "share of fees set aside",
    "monthly_take_home": "take-home pay", "num_sims": "number of simulated paths",
    "hbp_withdrawal": "Home Buyers' Plan withdrawal", "fhsa": "FHSA",
    "marginal_rate": "marginal tax rate", "retirement_marginal_rate": "tax rate in retirement",
    "years_until_purchase": "time until you buy",
    # rev-r12 S4: the rest of the keys a break-even takes
    "monthly_fee": "fee", "annual_hazard": "yearly chance of a price crash",
    "severity_mean": "average size of a price crash", "severity_vol": "spread of price-crash sizes",
    "affordability_threshold": "share of income counted as affordable",
    "corr_inflation_condo": "link between inflation and condo costs",
    "corr_inflation_house": "link between inflation and house costs",
    "corr_inflation_other": "link between inflation and other costs",
    "corr_inflation_event_cost": "link between inflation and one-off costs",
    "random_seed": "random seed",
}
# rev-r13 2: the unit a key's figures carry, after the figure, never in its
# words ("the house's amortization is above 28 years", not "the house's
# amortization, in years is above 28")
_LEAF_UNITS = {"mortgage_term_years": " years", "mortgage_renewal_years": " years",
               "years_until_purchase": " years", "monthly_fee": " a month",
               "monthly_take_home": " a month", "monthly_rent": " a month",
               "annual_income": " a year"}
# rev-r13 5: words that are plural take "are" ("the house's selling costs are")
_PLURAL_LEAVES = frozenset({"selling_cost_rate", "purchase_costs", "financed_purchase_costs",
                            "invested_down_payment"})


def verb(key: str) -> str:
    """"is", or "are" for a key whose words are plural."""
    plural = (key.rsplit(".", 1)[-1] in _PLURAL_LEAVES
              or key.startswith("tax.renter_capital."))
    return "are" if plural else "is"


_OWNERS = {"condo": "the condo's ", "house": "the house's ", "wait": "the wait's ",
           "income": "", "economic": "", "simulation": ""}
# contract rates, typed as the lender quotes them whatever the convention
_QUOTED_ALWAYS = ("mortgage_rate", "mortgage_renewal_rates")
# rev-r10 L3: keys whose leaf words read wrong for their owner ("the
# renter's reset to monthly rent", "the mortgage rate" for the wait's), in
# the person's words, with the unit after a figure
KEY_WORDS = {"wait.mortgage_rate": ("the rate when buying later", ""),
             "rent.reset_to_monthly_rent": ("the apartment rent", " a month"),
             # rev-r11 S3 ("the wait's horizon")
             "wait.years": ("how long you wait", " years"),
             "wait.buffer": ("the cash kept back when buying later", ""),
             "wait.monthly_saving": ("what you save while you wait", " a month"),
             "rent.move_out_year": ("the year you move out", ""),
             "years": ("how many years you compare", " years"),
             # rev-r12 S4: the person's own accounts
             "tax.fhsa.balance": ("your FHSA balance", ""),
             "tax.fhsa.annual_contribution": ("your yearly FHSA contribution", ""),
             "tax.renter_capital.tfsa": ("your TFSA savings", ""),
             "tax.renter_capital.rrsp": ("your RRSP savings", ""),
             "tax.renter_capital.fhsa": ("your FHSA savings", ""),
             "tax.renter_capital.taxable": ("your savings in a taxable account", ""),
             "simulation.years": ("how many years you compare", " years")}
# The keys a sentence moves as the person would say it: at a value, above
# it, below it ("you wait more than 4 years", not "how long you wait is
# above 4").
KEY_PHRASES = {
    "wait.years": ("you wait {x} years", "you wait more than {x} years",
                   "you wait less than {x} years"),
    "rent.move_out_year": ("you move out in year {x}", "you move out after year {x}",
                           "you move out before year {x}"),
    "years": ("you compare {x} years", "you compare more than {x} years",
              "you compare fewer than {x} years"),
    "simulation.years": ("you compare {x} years", "you compare more than {x} years",
                         "you compare fewer than {x} years"),
}


# rev-r12 S2: with a move-out year, the rent keys are what the household
# pays at home and its growth, never rent in general (trial D read "rent
# growth anywhere from -1.00% to 5.00%" beside the apartment's line): the
# words, the unit after a figure, and the at / above / below phrases.
_AT_HOME = {
    "rent.monthly_rent": (
        "what you pay at home", " a month",
        ("you pay {x} a month at home", "you pay more than {x} a month at home",
         "you pay less than {x} a month at home")),
    "rent.rent_escalation_rate": (
        "the yearly growth of what you pay at home", "",
        ("what you pay at home grows {x} a year",
         "what you pay at home grows faster than {x} a year",
         "what you pay at home grows slower than {x} a year")),
}


def _at_home(raw: Optional[Dict[str, Any]], key: str) -> Optional[Tuple[str, str, Tuple[str, ...]]]:
    """The at-home words for `key` when the run has a move-out year."""
    rent = (raw or {}).get("rent")
    if key in _AT_HOME and isinstance(rent, dict) and rent.get("move_out_year") is not None:
        return _AT_HOME[key]
    return None


def key_words(key: str, raw: Optional[Dict[str, Any]] = None) -> Optional[Tuple[str, str]]:
    """A key's words and the unit after its figure, when a table names them."""
    home = _at_home(raw, key)
    return home[:2] if home is not None else KEY_WORDS.get(key)


def figure_unit(key: str, raw: Optional[Dict[str, Any]] = None) -> str:
    """The unit after a key's figure (" years", " a month"), or nothing."""
    words = key_words(key, raw)
    if words is not None:
        return words[1]
    return _LEAF_UNITS.get(key.rsplit(".", 1)[-1], "")


def key_phrases(key: str, raw: Optional[Dict[str, Any]] = None) -> Optional[Tuple[str, ...]]:
    """A key's at / above / below phrases, when a table names them."""
    home = _at_home(raw, key)
    return home[2] if home is not None else KEY_PHRASES.get(key)


def one_year(text: str) -> str:
    """"1 years" said as "1 year"."""
    return re.sub(r"\b1 years\b", "1 year", text)


def _plain_key(key: str, raw: Optional[Dict[str, Any]] = None) -> str:
    if raw is not None:
        from .answer_tables import tied_ladder
        if tied_ladder(raw, key) is not None:
            # judge12 J3: the search moved its renewal too (`with_value`)
            return f"{_plain_key(key)} now and at renewal"
    words_unit = key_words(key, raw)
    if words_unit is not None:
        return words_unit[0]
    owner, *rest = key.split(".")
    leaf = rest[-1] if rest else owner
    words = _LEAF_WORDS.get(leaf, leaf.replace("_", " "))
    if leaf.endswith("_vol") and leaf not in _LEAF_WORDS:
        words = "volatility of " + leaf[:-len("_vol")].replace("_", " ")
    if "other_recurring_costs" in rest:                 # a named cost line
        line = rest[rest.index("other_recurring_costs") + 1].replace("_", " ")
        words = f"{line} {words}".strip()
    if not rest:
        return f"the {words}"
    if owner == "rent":
        return "the " + words if leaf in ("monthly_rent", "rent_escalation_rate",
                                           "reset_market_escalation_rate") \
            else "the renter's " + words
    return (_OWNERS.get(owner, "the ") or "the ") + words


def rate_convention(raw: Dict[str, Any]) -> Optional[str]:
    """The run's rate convention ("as_quoted" or "real"), None when the
    config's own convention is refused (the run will say why)."""
    try:
        return resolve_convention(raw)[0]
    except RateConventionError:
        return None


def _wait_option(raw: Optional[Dict[str, Any]]) -> Optional[str]:
    """The owned option a wait buys, as `load_wait` resolves it."""
    block = (raw or {}).get("wait")
    if not isinstance(block, dict):
        return None
    owned = [o for o in ("house", "condo") if isinstance((raw or {}).get(o), dict)]
    return block.get("option") or (owned[0] if owned else None)


def contract_form(raw: Optional[Dict[str, Any]], key: str) -> str:
    """A contract rate's form as typed (rev-r9 S2): " effective" when its
    option's `mortgage_rate_compounding` is effective_annual, else " quoted".
    The wait's rate is on its option's axis."""
    owner = key.split(".", 1)[0]
    block = (raw or {}).get(owner)
    if owner == "wait" and isinstance(block, dict):
        option = _wait_option(raw)
        block = (raw or {}).get(option) if option else None
    typed = block.get("mortgage_rate_compounding") if isinstance(block, dict) else None
    return " effective" if typed == "effective_annual" else " quoted"


def _rate_label(key: str, convention: Optional[str],
                raw: Optional[Dict[str, Any]] = None) -> str:
    """A rate's convention after its bounds: a convertible rate as the run
    reads it ("quoted", or "real" under `rates: real`), a contract rate in
    the form it was typed (`contract_form`); nothing for any other figure."""
    if key.rsplit(".", 1)[-1] in _QUOTED_ALWAYS:
        return contract_form(raw, key)
    if is_convertible(key) and convention is not None:
        return " quoted" if convention == "as_quoted" else " real"
    return ""


def plain_label(key: str, convention: Optional[str],
                raw: Optional[Dict[str, Any]] = None) -> str:
    """A rate's form in a PLAIN line (judge round 9, item 5): "quoted" only
    on a contract rate, as the lender quotes it (`contract_form`); a growth
    or return rate bare, the way a person says it, or "real" under `rates:
    real`, where the figure is not what a person would quote. The fine
    print's sentence keeps `_rate_label`."""
    if key.rsplit(".", 1)[-1] in _QUOTED_ALWAYS:
        return contract_form(raw, key)
    if is_convertible(key) and convention == "real":
        return " real"
    return ""


def lead_changes(raw: Dict[str, Any], key: str, rows: List[Dict[str, Any]],
                 names: Dict[Any, Dict[str, str]]) -> List[Dict[str, Any]]:
    """Each pair of neighbouring points between which the short version
    changes (`ranking.lead_state`, the tie group), with its plain line in the
    table's words (trial 15 A K3: the flip's "buying now beats renting, still
    too close to call" was a second vocabulary beside the cells'): "If rent is
    $2,550 a month rather than $1,800 (you said $2,550): renting is no longer
    about even." A refused point is skipped; the plans are named as the run at
    the far point names them."""
    from .answer_tables import _change_words
    from .ranking import lead_state
    band = ANCHORS["verdict.tie_band"].value
    convention = rate_convention(raw)
    priced = [r for r in rows if "error" not in r]
    out: List[Dict[str, Any]] = []
    for a, b in zip(priced, priced[1:]):
        was, now = lead_state(a["totals"], band), lead_state(b["totals"], band)
        if was == now:
            continue
        words = _change_words({"tie": sorted(was)}, {"tie": sorted(now)}, names[b["value"]])
        out.append({"from_value": a["value"], "to_value": b["value"],
                    "plain": f"{_point_head(key, a['value'], b['value'], raw, convention)}: "
                             f"{words}."})
    return out


def _point_head(key: str, was: Any, now: Any, raw: Dict[str, Any],
                convention: Optional[str]) -> str:
    """"If rent is $2,550 a month rather than $1,800 (you said $2,550)": the
    far point, the near one, and the run's own value."""
    unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
    label = plain_label(key, convention, raw)
    owner, *rest = key.split(".")
    leaf = rest[-1] if rest else owner
    phrases, words = key_phrases(key, raw), key_words(key, raw)
    phrase = (phrases[0] if phrases is not None
              else f"{words[0]} {verb(key)} {{x}}{words[1]}" if words is not None
              else _PLAIN_AT.get(leaf, f"{_plain_key(key)} {verb(key)} {{x}}{figure_unit(key, raw)}"))
    at = one_year(phrase.format(owner=owner, x=f"{unit}{_fmt_value(key, now)}{label}"))
    # a count's unit after the figure it is set against too ("rather than 3 years")
    after = figure_unit(key, raw) if not unit else ""
    return (f"If {at} rather than {unit}{_fmt_value(key, was)}{label}{after} "
            f"({own_clause(raw, key, base_value(raw, key), convention)})")


def find_flips(rows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Consecutive points whose cheapest option differs — once for the
    deterministic `best`, once for `mc_mean_best` (the Monte Carlo mean can
    change sides where the deterministic line does not; round-four evaluation
    2026-09-02 printed 'no flip' on exactly such a sweep)."""
    return track_flips(rows, "best"), track_flips(rows, "mc_mean_best")


def _fmt_value(key: str, v: Any) -> str:
    """One grid point, bound or bracket edge as every block prints it — by the
    KEY's kind, never the value's size (2026-09-08: `condo.purchase_costs=0:6000`
    printed "0.00%–6,000", the low bound formatted as a rate because it was
    small). A count prints bare, a dollar leaf with separators, everything
    else the config states as a number — a rate, a volatility, a fraction —
    as a percentage."""
    if key in INT_KEYS:
        return str(v)
    if key.rsplit(".", 1)[-1] in MONEY_LEAVES:
        return f"{v:,.0f}"
    if isinstance(v, int):
        return str(v)
    return f"{v:.2%}"


def real_equivalent_inflation(raw: Dict[str, Any], key: str) -> Optional[float]:
    """The inflation rate a grid point's REAL equivalent is shown with — set
    only when `key` is a rate the loader reads as quoted and the run is
    nominal. There a point labelled `0.00%` is a nominal figure, a 2.1%/yr
    real decline, while the omitted key is the neutral 0% real: a served
    answer saw a $76k swing in house PV between the two at one seed with no
    engine signal (2026-09-08). None in real mode, under `rates: real`, and
    for every key that is not converted."""
    if not is_convertible(key):
        return None
    try:
        rates, mode, pi = resolve_convention(raw)
    except RateConventionError:
        return None
    if rates != "as_quoted" or mode != "nominal":
        return None
    return pi


def point_label(key: str, v: Any, pi: Optional[float] = None) -> str:
    """`<value>` as `_fmt_value` prints it — followed by ` (<real>% real)` when
    the point is a quoted rate in a nominal run (`real_equivalent_inflation`)."""
    text = _fmt_value(key, v)
    if pi is None:
        return text
    return f"{text} ({deflate(float(v), pi):.2%} real)"


def _default_real_rate(key: str) -> Optional[float]:
    """The REAL figure the loader uses when `key` is omitted: its anchor, or
    the loader's own zero for a cost line's escalation and the reserve
    growth rate."""
    if key == "discount_rate":
        return ANCHORS["simulation.discount_rate"].value
    if key == "condo.reserve_growth_rate" or split_line_key(key) is not None:
        return 0.0
    # an echo alias's default is its anchor's (the apartment's market rent
    # grows at the tenant's anchored rate: judge round 9 saw no figure)
    anchor = ANCHORS.get(_ECHO_ALIASES.get(key, key))
    return None if anchor is None else anchor.value


def inherited_value(raw: Dict[str, Any], key: str) -> Optional[Tuple[float, str]]:
    """rev-r9 L5: what an omitted key runs at, and whence, so no sentence
    says "this run's value" without a figure: a wait's rate is its option's,
    an omitted renewal ladder holds the option's rate, and an anchored
    default is composed with inflation whenever the run reads typed rates as
    quoted, real mode included (rev-r10 S2), "just inflation" when the
    default is a real zero. None
    when the key is stated or nothing names its value."""
    if base_value(raw, key) is not None:
        return None
    if key == "simulation.discount_rate":
        # rev-r12: the alias is the top-level rate, composed like it (it
        # said "assumed 3.00%" in a nominal run at 5.16%)
        key = "discount_rate"
    owner, _, leaf = key.partition(".")
    if leaf in ("mortgage_rate", "mortgage_renewal_rates"):
        # a wait's rate is its option's (an option's own omitted rate finds
        # nothing: no loan)
        option = _wait_option(raw) if owner == "wait" else owner
        rate = (raw.get(option) or {}).get("mortgage_rate") if option else None
        if isinstance(rate, (int, float)) and not isinstance(rate, bool):
            return float(rate), f"the {option}'s rate"
        return None
    default = _default_real_rate(key)
    if default is None:
        return _run_value(raw, key)
    # rev-r10 S2: the axis is quoted whenever the run reads typed rates as
    # quoted, in real mode too (the loader deflates each point); only under
    # `rates: real` is the default itself a point of the axis
    try:
        rates, _, pi = resolve_convention(raw)
    except RateConventionError:
        return default, "the engine's default"
    if rates != "as_quoted" or not is_convertible(key):
        return default, "the engine's default"
    return compose(default, pi), "the engine's default" + (", just inflation" if default == 0 else "")


def _run_value(raw: Dict[str, Any], key: str) -> Optional[Tuple[float, str]]:
    """rev-r12 S4: an omitted key with no anchored default runs at the
    figure the loaded run carries (wait.buffer's $0, the retirement rate
    that defaults to the current one, a volatility's 0%), so "assumed" never
    stands without its figure. A rate the loader converts is left out: the
    run holds it on another axis than the one typed. A down payment the
    cash available sets says so; an omitted financed_purchase_costs is $0
    (the run's field of that name also carries the financed premium)."""
    if is_convertible(key):
        return None
    try:
        spec = load_config_dict(copy.deepcopy(raw))
    except (ConfigValidationError, ValueError, RateConventionError):
        return None
    parts = key.split(".")
    if parts[-1] == "financed_purchase_costs":
        return (0.0, "the engine's default") if getattr(spec, parts[0], None) else None
    node: Any = spec.simulation if parts[0] in _TOP_LEVEL else spec
    for part in parts:
        node = getattr(node, part, None)
    if isinstance(node, bool) or not isinstance(node, (int, float)):
        return None
    if parts[-1] == "down_payment":
        return float(node), "from the cash available"
    tax = getattr(spec, "tax", None)
    if key == "tax.retirement_marginal_rate" and getattr(tax, "retirement_rate_source", "") == "default":
        return float(node), "the engine's default, your current rate"
    return float(node), "the engine's default"


def own_clause(raw: Dict[str, Any], key: str, base: Any, convention: Optional[str]) -> str:
    """The run's own value inside a plain flip's parentheses: whose figure
    it is ("you said" for the person's, "assumed" for any other source,
    "now" with no source entry), a typed ladder rate by rate, "just
    inflation" when a nominal run's price growth equals its inflation; an
    omitted key the value it inherits and whence (rev-r9 L5)."""
    unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
    # rev-r13 2: a count's unit after its figure ("assumed 25 years"); a
    # dollar figure says what it is already
    label = plain_label(key, convention, raw) + (figure_unit(key, raw) if not unit else "")
    numeric = isinstance(base, (int, float)) and not isinstance(base, bool)
    ladder = (isinstance(base, list) and bool(base)
              and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in base))
    source = (raw.get("sources") or {}).get(key)
    said = "you said" if source == "user" else "now" if source is None else "assumed"
    if numeric or ladder:
        figure = " then ".join(f"{unit}{_fmt_value(key, v)}" for v in (base if ladder else [base]))
        own = f"{said} {figure}{label}"
        # 0% real, in a nominal run or a real one reading typed rates as
        # quoted alike (rev-r10 S2's sibling)
        try:
            rates, _, pi = resolve_convention(raw)
        except RateConventionError:
            rates, pi = None, float("nan")
        if (numeric and key.endswith(".value_growth_rate") and rates == "as_quoted"
                and abs(float(base) - pi) < 1e-12):
            own += ", just inflation"
        return own
    inherits = inherited_value(raw, key) if base is None else None
    default = "the engine's default"
    if inherits is not None and inherits[1].startswith(default):
        # judge round 9, item 5: a default the engine chose is "assumed", as
        # an assistant's figure is; "the engine's default" is not plain
        return f"assumed {unit}{_fmt_value(key, inherits[0])}{label}{inherits[1][len(default):]}"
    if inherits is not None:
        return f"{unit}{_fmt_value(key, inherits[0])}{label}, {inherits[1]}"
    return "assumed"


# A sweep's points, in the person's words (judge round 7's two-plan form)
_PLAIN_AT = {
    "value_growth_rate": "{owner} prices grow {x} a year",
    "mortgage_renewal_rates": "the rate at renewal is {x}",
    "mortgage_rate": "the mortgage rate is {x}",
    "rent_escalation_rate": "rent rises {x} a year",
    "reset_market_escalation_rate": "apartment rent rises {x} a year",
    "annual_maintenance_rate": "upkeep costs {x} of the price a year",
    "monthly_fee": "the condo fee is {x} a month",
    "monthly_rent": "rent is {x} a month",
    "investment_return_rate": "your investments return {x} a year",
}


def quoted_points_clause(key: str, pi: float) -> str:
    """The sweep header's clause for a quoted-rate axis in a nominal run:
    what the points are, what its zero is in real terms, and what the
    omitted key would have been — in quoted terms, on the same axis."""
    clause = f"points are quoted rates; 0.0% quoted = {deflate(0.0, pi):.1%} real"
    default = _default_real_rate(key)
    if default is None:
        return clause
    if default == 0:
        return clause + f", the neutral default is {pi:.1%} quoted"
    return clause + (f", the anchored default {default:.1%} real is "
                     f"{compose(default, pi):.1%} quoted")


def at_the_floor(prob_best: Optional[float]) -> bool:
    """True when P(best) EQUALS the verdict's probability floor: decisive by
    the rule (≥), with nothing to spare — a row says so rather than print a
    bare decisive flag (2026-09-04)."""
    if prob_best is None:
        return False
    return abs(prob_best - ANCHORS["verdict.prob_floor"].value) < 1e-12


def format_sweep(result: Dict[str, Any]) -> str:
    key, rows = result["key"], result["rows"]
    opts = [o for o in OPTIONS if any(o in r.get("totals", {}) for r in rows)]
    lines = [f"\nSweep {key} ({len(rows)} points; every other input held at its base value — "
             f"a joint question needs a second --sweep on the edited config; per-point Monte Carlo "
             f"percentiles ride --json; 'decisive' is judged by the rule shown — mc_floor when Monte "
             f"Carlo ran with uncertainty on, else margin_band):"]
    if result.get("note"):
        lines.append(f"  {result['note']}")
    head = f"  {key:>{max(len(key), 10)}} | " + " | ".join(f"{o.capitalize():>12}" for o in opts) + " | cheapest | margin vs runner-up | decisive (rule) | P(best) | MC-mean best"
    lines.append(head)
    pi = result.get("real_equivalent_inflation")
    for r in rows:
        val = point_label(key, r["value"], pi)
        if "error" in r:
            lines.append(f"  {val:>{max(len(key), 10)}} | refused: {r['error']}")
            continue
        totals = " | ".join(f"{money(r['totals'][o]):>12}" for o in opts)
        prob = f"{r['prob_best']:.0%}" if r["prob_best"] is not None else "n/a"
        mean_best = r.get("mc_mean_best") or "n/a"
        rule = r.get("rule", "?")
        if at_the_floor(r["prob_best"]):
            rule += ", at the floor"  # decisive by ≥, on nothing to spare
        if r.get("state") == "disagreement":
            # The majority beside the deterministic best, in the column that
            # says "not decisive" — never a bare False next to a 66% column.
            rule += f", disagree: {r['mc_best']} {r['mc_prob_best']:.0%}"
        lines.append(
            f"  {val:>{max(len(key), 10)}} | {totals} | {r['best']:>8} | "
            f"{money(r['margin_pv']):>12} ({r['margin_frac']:.1%}) | {str(r['decisive']):>5} ({rule}) | {prob:>7} | {mean_best:>12}"
        )
    lines.extend(f"  {line}" for line in flip_lines(result))
    return "\n".join(lines)


def flip_lines(result: Dict[str, Any]) -> List[str]:
    """Where the sweep changes sides, unindented: the deterministic flip (or the
    'no flip' line), the Monte Carlo MEAN flip, and the Monte Carlo MAJORITY
    flip — the last only where it says something the deterministic flip does
    not, since a majority that turns exactly where the deterministic line turns
    is the same sentence twice.

    One builder for the sweep block and the read-back block (2026-09-04).
    """
    key = result["key"]

    def _move(f: Dict[str, Any], joiner: str) -> str:
        return (f"{f['from_best']} ({key}={_fmt_value(key, f['from_value'])}) "
                f"{joiner} {f['to_best']} ({key}={_fmt_value(key, f['to_value'])})")

    # Every line names its key: two --sweep flags printed two bare "no flip"
    # lines and nothing said which sweep each belonged to (2026-09-04).
    lines: List[str] = []
    rows = result.get("rows") or []
    if rows and all("error" in r for r in rows):
        # Nothing ran, so nothing was cheapest anywhere: the one line says so
        # and no flip line follows (2026-09-08 — the block printed "the same
        # option is cheapest across the whole sweep" over a refused grid).
        reasons = "; ".join(dict.fromkeys(r["error"] for r in rows))
        return [f"sweep {key}: every point refused — {reasons}"]
    if result["flips"]:
        for f in result["flips"]:
            lines.append(f"flip {key}: cheapest changes from {_move(f, 'to')}")
    else:
        lines.append(f"no flip along {key}: the same option is cheapest across the whole sweep")
    # the lines an answer quotes, in the read-back it carries (judge round 8,
    # item 4), said as the table says the short version (trial 15 A K3)
    lines.extend(f"sweep {key} plain: {c['plain']}" for c in result.get("lead_changes", []))
    for f in result.get("mc_mean_flips", []):
        lines.append(f"mean flip {key}: Monte Carlo mean favours {_move(f, 'then')}")
    majority = result.get("mc_majority_flips") or []
    if majority != result["flips"]:
        for f in majority:
            lines.append(f"majority flip {key}: Monte Carlo P(cheapest) majority favours "
                         f"{_move(f, 'then')}")
    return lines
