"""
The work one connector call does, without the MCP layer.

`hde.connector` (the remote MCP server) runs every comparison in a fresh
worker process — `python -m hde.connector_work`, the request on stdin, the
response on stdout — so that a run past the time limit can be stopped by
killing it. That process imports this module and never `mcp`: it starts once
per call and must not pay for the SDK.

What a call meets here, in order: the refusal of any key that names a file
(the connector reads none), the caps on the work (read after the engine's
defaults, at every run the call would make), and then the run itself, which
is `hde.run.run_pipeline` — the CLI's run — rendered as the answer flow's
lead, the read-back block and the `--json` document. A refusal from the
engine is its exact message, after the warnings the run had gathered.
"""

import copy
import datetime
import json
import re
import sys
from dataclasses import dataclass, fields
from importlib.resources import files
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import config as _engine
from .config import load_config_dict
from .run import RunRefused, document, run_pipeline
from .serialization import READ_BACK_HEADER
from .sweep import load_at, parse_sweep

REFUSED = "Refused by this connector:"


@dataclass(frozen=True)
class Limits:
    """The work one call may ask for. Each binds every run the call makes,
    read after defaults: the base config, every sweep point, both ends of a
    break-even bracket.

    Set so a call at every cap at once finishes well inside the 30 s run
    limit (measured 2026-12-05 on a 32-core machine, uncertainty on, 10,000
    paths over 40 years). Each run costs about the same: 1.2-1.5 s for two
    options, 2.4-2.7 s for three. A sweep point is one more run; the first
    crash cell about two (it brings its no-crash reference), each further
    cell one; the three break-evens about 0.05 s. At every cap at once the
    heaviest example shapes took 13.3-13.7 s (three options, sweep and crash
    cell; break-even needs exactly two options) and 8.8-9.0 s (two options,
    every cap), one call or two at once; at the earlier 5 points and 4 cells
    they took 24.6 s and 16.2 s. Paths and years stay where they were: 10,000 is the engine's
    default, so a config that omits it is never refused."""
    num_sims: int = 10_000
    years: int = 40
    sweep_points: int = 3
    break_evens: int = 3
    crash_cells: int = 1

    @classmethod
    def from_mapping(cls, values: Dict[str, Any]) -> "Limits":
        known = {f.name for f in fields(cls)}
        return cls(**{k: int(v) for k, v in values.items() if k in known})


# --- the answer flow -----------------------------------------------------------------

def answer_flow() -> str:
    """The rules a correct answer depends on, packaged with the engine: the
    server's instructions, and the source of the lead every response carries."""
    return files("hde").joinpath("answer_flow.md").read_text(encoding="utf-8")


def answer_flow_lead() -> str:
    """The answer flow's first paragraph: it stands alone in 512 characters,
    which is what a client that truncates the instructions keeps."""
    return answer_flow().split("\n\n", 1)[0]


def answer_flow_section(title: str) -> str:
    """One `## title` section of the answer flow, heading included."""
    text = answer_flow()
    start = text.index(f"\n## {title}\n") + 1
    end = text.find("\n## ", start)
    return text[start:end if end != -1 else len(text)].rstrip()


# --- the compact input contract ------------------------------------------------------

_ON = "true/false"
_OWNED = {
    "all_cash": (_ON, "", None),
    "cash_available": ("number", "$", None),
    "down_payment": ("number", "$", None),
    "events": ("list", "", None),
    "financed_purchase_costs": ("number", "$", "0"),
    "first_time_buyer": (_ON, "", "false"),
    "initial_value": ("number", "$", None),
    "land_transfer_tax": ("'none' | 'auto' | mapping", "", "'none'"),
    "mortgage_insurance": ("'none' | 'auto' | mapping", "", "'none'"),
    "mortgage_rate": ("number", "decimal a year, as quoted", None),
    "mortgage_rate_compounding": ("text", "", "'semi_annual'"),
    "mortgage_renewal_rates": ("number or list", "decimal a year", None),
    "mortgage_renewal_years": ("number", "years", None),
    "mortgage_term_years": ("number", "years", None),
    "municipality": ("'montreal' | 'toronto'", "", None),
    "other_recurring_costs": ("list", "", None),
    "price_shock": ("mapping", "", None),
    "property_tax_rate": ("number", "fraction of value a year", None),
    "province": ("'QC' | 'ON' | 'other'", "", None),
    "purchase_costs": ("number", "$", "0"),
    "purchase_costs_rate": ("number", "fraction of the price", None),
    "selling_cost_rate": ("number", "fraction of the price", "0.05"),
    "value_growth_rate": ("number", "decimal a year, as quoted", "0.0 real"),
}
# Each accepted key's type, unit and default, for the compact contract. The
# meaning is the schema note's own first clause, and every default here is
# checked against the word "default" in that note (tests), so the note stays
# the one home of what a key means and defaults to.
COMPACT_KEYS: Dict[str, Tuple[str, str, Optional[str]]] = {
    **{f"condo.{k}": v for k, v in _OWNED.items()},
    "condo.fee_escalation_rate": ("number", "decimal a year, as quoted", "0.0 real"),
    "condo.monthly_fee": ("number", "$/month", None),
    "condo.reserve_contribution_rate": ("number", "fraction of the fees", "0"),
    "condo.reserve_growth_rate": ("number", "decimal a year, as quoted", "0 real"),
    "condo.reserve_initial_balance": ("number", "$", "0"),
    **{f"house.{k}": v for k, v in _OWNED.items()},
    "house.annual_maintenance_rate": ("number", "fraction of value a year", "0.0"),
    "house.maintenance_curve": ("list", "", None),
    "rent.events": ("list", "", None),
    "rent.invested_down_payment": ("number", "$", "0"),
    "rent.investment_return_rate": ("number", "decimal a year, as quoted", "0.03 real"),
    "rent.monthly_rent": ("number", "$/month", None),
    "rent.other_recurring_costs": ("list", "", None),
    "rent.rent_escalation_rate": ("number", "decimal a year, as quoted", "0.01 real"),
    "rent.reset_hazard": ("number", "probability a year", "0"),
    "rent.reset_market_escalation_rate": ("number", "decimal a year, as quoted", "1.0% real"),
    "rent.reset_to_monthly_rent": ("number", "$/month", None),
    "economic.inflation_rate": ("number", "decimal a year", "0.021"),
    "economic.inflation_vol": ("number", "annual vol", "0.0"),
    "economic.mode": ("'real' | 'nominal'", "", '"real"'),
    "income.affordability_threshold": ("number", "fraction of income", "0.32"),
    "income.annual_income": ("number", "$/year", None),
    "income.income_growth_rate": ("number", "decimal a year, as quoted", "0.01"),
    "income.pay_drop_events": ("list", "", None),
    "simulation.condo_fee_vol": ("number", "annual vol", "0"),
    "simulation.corr_inflation_condo": ("number", "correlation in [-1, 1]", "0"),
    "simulation.corr_inflation_event_cost": ("number", "correlation in [-1, 1]", "0"),
    "simulation.corr_inflation_house": ("number", "correlation in [-1, 1]", "0"),
    "simulation.corr_inflation_other": ("number", "correlation in [-1, 1]", "0"),
    "simulation.house_maintenance_vol": ("number", "annual vol", "0"),
    "simulation.investment_return_vol": ("number", "annual vol", "0"),
    "simulation.num_sims": ("number", "paths", "10,000"),
    "simulation.other_cost_vol": ("number", "annual vol", "0"),
    "simulation.random_seed": ("number", "", "42"),
    "simulation.rent_escalation_vol": ("number", "vol", "0"),
    "simulation.shock_model": ("'lognormal' | 'normal'", "", '"lognormal"'),
    "simulation.value_growth_vol": ("number", "annual vol", "0"),
    "tax.fhsa": ("mapping", "$", None),
    "tax.hbp_withdrawal": ("number", "$", None),
    "tax.marginal_rate": ("number", "fraction in [0, 1)", None),
    "tax.renter_capital": ("mapping", "$", None),
    "tax.retirement_marginal_rate": ("number", "fraction in [0, 1)", None),
    "tax.taxable_return_treatment": ("'capital_gains' | 'interest'", "", "'capital_gains'"),
    "discount_rate": ("number", "decimal a year, as quoted", "0.03 real"),
    "province": ("'QC' | 'ON' | 'other'", "", None),
    "rates": ("'as_quoted' | 'real'", "", "'as_quoted'"),
    "sources": ("mapping", "", None),
    "years": ("number", "years", None),
}

# Read files, so not accepted here: named once, never listed as keys.
_FILE_BLOCKS = ("market_scenario", "renewal_rates")
_MEANING_CHARS = 90
# One level down, the keys the engine validates against; a note that elides
# some ("...") has them filled in from here.
_NESTED = {
    "price_shock": _engine._PRICE_SHOCK_KEYS, "renter_capital": _engine._RENTER_CAPITAL_KEYS,
    "fhsa": _engine._FHSA_KEYS, "events": _engine._EVENT_KEYS,
    "other_recurring_costs": _engine._RECURRING_COST_KEYS,
    "pay_drop_events": _engine._PAY_DROP_EVENT_KEYS,
    "maintenance_curve": _engine._MAINTENANCE_CURVE_KEYS,
}


def _first_clause(note: str) -> str:
    """The note's opening clause, cut at a word near `_MEANING_CHARS`. A
    clause too short to mean anything, or cut inside a parenthesis, gives way
    to the note's opening characters, as does one that only restates the
    default."""
    clause = re.split(r" — |; |\. (?=[A-Z])", note, maxsplit=1)[0].rstrip(".")
    if (len(clause) < 20 < len(note) or clause.count("(") != clause.count(")")
            or "(DEFAULT" in clause):
        clause = note
    if len(clause) > _MEANING_CHARS:
        clause = clause[:_MEANING_CHARS].rsplit(" ", 1)[0] + "…"
    return clause


def _meaning(key: str, note: str) -> str:
    """The note's first clause, with any nested field it elides named."""
    clause = _first_clause(note)
    missing = sorted(f for f in _NESTED.get(key, ()) if not re.search(rf"\b{f}\b", clause))
    if missing:
        named = ", ".join(missing)
        clause = clause.replace("...", named) if "..." in clause else f"{clause} (fields also: {named})"
    return clause


def compact_contract() -> str:
    """Every key the connector accepts, one line each: type, unit, whether it
    is required, the default the schema states, and the note's first clause.
    Built from `input_schema()`; `contract_section` serves a section whole."""
    from .input_schema import input_schema
    schema = input_schema()
    lines: List[str] = []
    for section, block in schema.items():
        if section in _FILE_BLOCKS:
            continue
        lines.append("top level:" if section == "top_level" else f"{section}:")
        for key, entry in block.items():
            if section == "top_level" and key in schema:
                continue
            name = key if section == "top_level" else f"{section}.{key}"
            kind, unit, default = COMPACT_KEYS[name]
            if entry["required"]:
                need = "required"
            elif entry.get("required_if"):
                need = "required in some cases (see its section)"
            else:
                need = "optional"
            head = f"{kind}, {unit}" if unit else kind
            tail = f"; default {default}" if default is not None else ""
            lines.append(f"- {key}: {head}; {need}{tail}. {_meaning(key, entry['note'])}")
    lines.append("Not accepted here (they read local files): market_scenario.path, with its "
                 "geography (the demographic prior), and renewal_rates.path.")
    lines.append('The full entry for one block, with every rule: housing_input_contract with '
                 'section="house" (or condo, rent, economic, income, simulation, tax, '
                 'top_level).')
    return "\n".join(lines)


def contract_section(name: str) -> Tuple[bool, str]:
    """`(is_error, text)`: one section of the input contract, as `--print-schema`
    prints it, or the refusal naming the sections."""
    from .input_schema import input_schema
    schema = input_schema()
    if name not in schema:
        return True, (f"No section is named {name!r}. The sections: "
                      f"{', '.join(schema)}.")
    return False, json.dumps({name: schema[name]}, indent=2)


# --- no file reads -------------------------------------------------------------------

def _path_keys(node: Any, where: str = "") -> List[str]:
    found: List[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{where}.{key}" if where else str(key)
            if key == "path":
                found.append(here)
            found.extend(_path_keys(value, here))
    elif isinstance(node, list):
        for i, item in enumerate(node):
            found.extend(_path_keys(item, f"{where}[{i}]"))
    return found


def path_key_refusal(config: Any) -> Optional[str]:
    """The refusal of a config carrying a key named `path`, at any depth.

    The two keys in the input contract that open a file are both named
    `path` (`market_scenario.path`, `renewal_rates.path`); refusing the name
    wherever it sits, rather than the two places, keeps a key added later
    under that name refused too."""
    found = _path_keys(config)
    if not found:
        return None
    return (f"{REFUSED} it reads no files, so a config key named 'path' cannot be used "
            f"here (found: {', '.join(found)}). The demographic prior "
            f"(market_scenario.path) and renewal-rate path files (renewal_rates.path) "
            f"run on the hde command line only.")


# --- bounded work --------------------------------------------------------------------

def _over(spec: Any, limits: Limits, where: str) -> Optional[str]:
    sims, years = spec.simulation.num_sims, spec.simulation.years
    if sims > limits.num_sims:
        return (f"{REFUSED} {where}simulation.num_sims is {sims:,} after defaults; the cap "
                f"here is {limits.num_sims:,} paths.")
    if years > limits.years:
        return (f"{REFUSED} {where}years is {years:,} after defaults; the cap here is "
                f"{limits.years:,} years.")
    return None


def _range_count(arg: str) -> Optional[int]:
    """The n of a `KEY=start:stop:n` sweep, read before `parse_sweep` builds
    n points; None when the argument is not that form."""
    _, sep, spec = arg.partition("=")
    parts = spec.split(":")
    if not sep or len(parts) != 3:
        return None
    try:
        return int(parts[2])
    except ValueError:
        return None


def cap_refusal(raw: Dict[str, Any], *, sweeps: Sequence[str] = (),
                break_evens: Sequence[str] = (), crash_panel: Optional[str] = None,
                limits: Limits = Limits()) -> Optional[str]:
    """The first cap this call would break, or None.

    Every figure is read off a loaded spec, so a default counts as much as a
    typed key. Whatever the loader or a parser refuses is left to the run,
    which refuses it with the engine's own message; a sweep point the loader
    refuses stays a row error, as on the command line."""
    try:
        spec = load_config_dict(copy.deepcopy(raw))
    except Exception:
        return None  # the run refuses it with the engine's message
    over = _over(spec, limits, "")
    if over:
        return over

    points = 0
    for arg in sweeps:
        n = _range_count(arg)
        if n is not None and points + n > limits.sweep_points:
            return (f"{REFUSED} the sweeps ask for {points + n:,} points; the cap here is "
                    f"{limits.sweep_points} in total.")
        try:
            key, values = parse_sweep(arg)
        except ValueError:
            continue  # the run refuses it
        points += len(values)
        if points > limits.sweep_points:
            return (f"{REFUSED} the sweeps ask for {points:,} points; the cap here is "
                    f"{limits.sweep_points} in total.")
        for value in values:
            try:
                point = load_at(raw, key, value)
            except Exception:
                continue
            over = _over(point, limits, f"at the sweep point {key}={value}, ")
            if over:
                return over

    if len(break_evens) > limits.break_evens:
        return (f"{REFUSED} {len(break_evens)} break-even keys were asked for; the cap here "
                f"is {limits.break_evens}.")
    from .break_even import parse_break_even
    from .sweep import INT_KEYS
    for arg in break_evens:
        try:
            key, lo, hi = parse_break_even(arg)
        except ValueError:
            continue
        for end in (lo, hi):
            if end is None:
                continue
            try:
                point = load_at(raw, key, int(round(end)) if key in INT_KEYS else end)
            except Exception:
                continue
            over = _over(point, limits, f"at the break-even bracket end {key}={end:g}, ")
            if over:
                return over

    if crash_panel is not None:
        from .crash_panel import parse_grid
        try:
            grid = parse_grid(crash_panel)
        except Exception:
            grid = None  # the run refuses it, or prints the panel's own refusal
        if grid is not None and grid.row_count > limits.crash_cells:
            return (f"{REFUSED} the crash panel has {grid.row_count} cells; the cap here is "
                    f"{limits.crash_cells}.")
    return None


# --- the comparison ------------------------------------------------------------------

def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def compare(raw: Any, *, today: datetime.date, sweeps: Sequence[str] = (),
            break_evens: Sequence[str] = (), crash_panel: Optional[str] = None,
            read_back: str = "short", limits: Limits = Limits()) -> Tuple[bool, str]:
    """`(is_error, text)` for one comparison. The text is the answer flow's
    lead, the read-back block (short or full) and the `--json` document, each
    separated by a blank line; a refusal is the refusal alone."""
    if read_back not in ("short", "full"):
        return True, f"{REFUSED} read_back is 'short' or 'full', got {read_back!r}."
    refusal = path_key_refusal(raw)
    if refusal is None and isinstance(raw, dict):
        refusal = cap_refusal(raw, sweeps=sweeps, break_evens=break_evens,
                              crash_panel=crash_panel, limits=limits)
    if refusal is not None:
        return True, refusal
    try:
        run = run_pipeline(raw, today=today, sweeps=list(sweeps),
                           break_evens=list(break_evens), crash_panel=crash_panel)
    except RunRefused as e:
        return True, "\n".join([*(f"[warning] {w}" for w in e.warnings), str(e)])
    lines = run.read_back_short if read_back == "short" else run.read_back
    body = json.dumps(document(run), indent=2, ensure_ascii=False)
    return False, "\n\n".join([answer_flow_lead(), "\n".join([READ_BACK_HEADER, *lines]), body])


# --- the worker process --------------------------------------------------------------

def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    """One request, as the worker receives it. Never raises, and never
    returns an exception's message: an unexpected failure is named by its
    class alone, since a message can quote the request."""
    try:
        if payload.get("op") != "compare":
            return {"is_error": True, "outcome": "refused", "text": f"{REFUSED} unknown operation."}
        is_error, text = compare(
            payload.get("config"),
            today=datetime.date.fromisoformat(payload["today"]),
            sweeps=_as_list(payload.get("sweep")),
            break_evens=_as_list(payload.get("break_even")),
            crash_panel=payload.get("crash_panel"),
            read_back=payload.get("read_back") or "short",
            limits=Limits.from_mapping(payload.get("limits") or {}),
        )
        return {"is_error": is_error, "outcome": "refused" if is_error else "ok", "text": text}
    except Exception as e:  # noqa: BLE001 - the class is all that leaves
        return {"is_error": True, "outcome": "error",
                "text": f"The engine failed on this input ({type(e).__name__}); nothing "
                        f"was computed."}


def main() -> None:
    """Read one request on stdin, write one response on stdout. The server
    starts this with its stderr discarded, so nothing the run prints (a
    numpy warning that quotes a figure) reaches a log."""
    import warnings
    warnings.simplefilter("ignore")
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    out = handle(payload)
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
