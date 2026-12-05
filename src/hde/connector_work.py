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
from .run import RunRefused, run_pipeline
from .run import document as document_of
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

def caps_text(limits: Limits) -> str:
    """The caps one call runs under, as the answer flow and the compare
    description state them before a call."""
    def n(count: int, one: str, many: str) -> str:
        return f"{count:,} {one if count == 1 else many}"
    return (f"{n(limits.num_sims, 'Monte Carlo path', 'Monte Carlo paths')}, "
            f"{n(limits.years, 'year', 'years')}, "
            f"{n(limits.sweep_points, 'sweep point', 'sweep points')} in all, "
            f"{n(limits.break_evens, 'break-even key', 'break-even keys')} and "
            f"{n(limits.crash_cells, 'crash cell', 'crash cells')}")


def answer_flow(limits: Limits = Limits()) -> str:
    """The rules a correct answer depends on, packaged with the engine: the
    server's instructions, and the source of the lead every response carries.
    `{caps}` in the file becomes the caps this server runs with."""
    text = files("hde").joinpath("answer_flow.md").read_text(encoding="utf-8")
    return text.replace("{caps}", caps_text(limits))


def answer_flow_lead() -> str:
    """The answer flow's first paragraph: it stands alone in 512 characters,
    which is what a client that truncates the instructions keeps."""
    return answer_flow().split("\n\n", 1)[0]


def answer_flow_section(title: str, limits: Limits = Limits()) -> str:
    """One `## title` section of the answer flow, heading included."""
    text = answer_flow(limits)
    start = text.index(f"\n## {title}\n") + 1
    end = text.find("\n## ", start)
    return text[start:end if end != -1 else len(text)].rstrip()


# --- the compact input contract ------------------------------------------------------
#
# One home for every default, unit and accepted value: the schema's notes
# (`input_schema()`, what --print-schema prints). An entry quotes whole
# sentences of its key's note; nothing here states one of its own.

# One level down, the keys the engine validates against.
_NESTED = {
    "price_shock": _engine._PRICE_SHOCK_KEYS, "renter_capital": _engine._RENTER_CAPITAL_KEYS,
    "fhsa": _engine._FHSA_KEYS, "events": _engine._EVENT_KEYS,
    "other_recurring_costs": _engine._RECURRING_COST_KEYS,
    "pay_drop_events": _engine._PAY_DROP_EVENT_KEYS,
    "maintenance_curve": _engine._MAINTENANCE_CURVE_KEYS,
}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`'\"(])")
_ABOUT_DEFAULT = re.compile(r"default|\bomit(?:ted)?\b|\babsent\b", re.I)
_ABOUT_VALUES = re.compile(r" \| |['\"](?: \([^)]*\))?,? or ['\"]")
_ABOUT_UNIT = re.compile(r"\$|decimal|fraction|\byears?\b|\bmonths?\b|%|DOLLARS|\bannual\b"
                         r"|\bvol\b|\bpaths\b", re.I)


def _quote(note: str) -> str:
    """The note's sentences about a default (by that word, or what an omitted
    or absent key means) or the accepted values, whole and in order. A note
    with neither gives its first sentence when that states a unit. What is
    left out is in the key's section."""
    sentences = _SENTENCE.split(note)
    kept = [x for x in sentences if _ABOUT_DEFAULT.search(x) or _ABOUT_VALUES.search(x)]
    if not kept and _ABOUT_UNIT.search(sentences[0]):
        kept = sentences[:1]
    return " ".join(kept)


def _entry(key: str, entry: Dict[str, Any]) -> str:
    if entry["required"]:
        need = "required"
    elif entry.get("required_if"):
        need = "required in some cases"
    else:
        need = "optional"
    line = f"- {key}: {need}."
    quote = _quote(entry["note"])
    if quote:
        line += f" {quote}"
    missing = [f for f in sorted(_NESTED.get(key, ())) if not re.search(rf"\b{f}\b", quote)]
    if missing:
        line += f" Fields: {', '.join(missing)}." if quote else f" Fields: {', '.join(sorted(_NESTED[key]))}."
    return line


def _file_blocks(schema: Dict[str, Any]) -> List[str]:
    """The blocks that read a file (they hold a `path`): refused here."""
    return [section for section, block in schema.items() if "path" in block]


def compact_contract(schema: Optional[Dict[str, Any]] = None) -> str:
    """Every key the connector accepts, one line each: whether it is required
    and the sentences of its note about a default, unit or accepted value.
    The keys condo and house share, word for word, are listed once.
    `contract_section` serves a block whole."""
    if schema is None:
        from .input_schema import input_schema
        schema = input_schema()
    files = _file_blocks(schema)
    owned = ("condo", "house")
    shared = [k for k, e in schema["condo"].items() if schema["house"].get(k) == e]
    lines: List[str] = ["condo and house:", *(_entry(k, schema["condo"][k]) for k in shared)]
    for section, block in schema.items():
        if section in files:
            continue
        lines.append("top level:" if section == "top_level" else f"{section}:")
        for key, entry in block.items():
            if (section == "top_level" and key in schema) or (section in owned and key in shared):
                continue
            lines.append(_entry(key, entry))
    lines.append("Not accepted here, since they read local files: " + " and ".join(
        f"{section} ({', '.join(schema[section])})" for section in files) + ".")
    names = list(schema)
    lines.append(f'One block in full, every rule included: housing_input_contract with '
                 f'section="{names[0]}" (or {", ".join(names[1:])}).')
    return "\n".join(lines)


def contract_section(name: str) -> Tuple[bool, str]:
    """`(is_error, text)`: one section of the input contract, as `--print-schema`
    prints it, or the refusal naming the sections. A block that reads a file
    says its path is refused here."""
    from .input_schema import input_schema
    schema = input_schema()
    if name not in schema:
        return True, (f"No section is named {name!r}. The sections: "
                      f"{', '.join(schema)}.")
    text = json.dumps({name: schema[name]}, indent=2)
    if name in _file_blocks(schema):
        text += ("\n\nThis connector reads no files: path is refused here, and with it "
                 "this block.")
    return False, text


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
                    f"{limits.sweep_points} in total. Split it across calls.")
        try:
            key, values = parse_sweep(arg)
        except ValueError:
            continue  # the run refuses it
        points += len(values)
        if points > limits.sweep_points:
            return (f"{REFUSED} the sweeps ask for {points:,} points; the cap here is "
                    f"{limits.sweep_points} in total. Split it across calls.")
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
                f"is {limits.break_evens}. Split it across calls.")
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
                    f"{limits.crash_cells}. Split it across calls.")
    return None


# --- the comparison ------------------------------------------------------------------

def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


# The default result leaves out what the client's tool-result budget cannot
# carry: the `assumptions` block; `warnings`, which the read-back block above
# the document carries line for line; every per-year affordability series
# (incomes, ratios, the years over the threshold) wherever it sits; and each
# sweep or break-even point's detail beyond what its read-back line quotes.
SHORT_DOCUMENT_NOTE = (
    'The result document, without its "assumptions" and "warnings" blocks (the read-back '
    'above carries every warning) or any per-year affordability series (incomes, ratios, the '
    'years over the threshold), and with each sweep point cut to its value, sentence and '
    'reason and each break-even point to its sentences: document="full" returns it whole.')
_LEFT_OUT = ("assumptions", "warnings")
_PER_YEAR = ("annual_incomes", "ratios", "years_exceeding")
_SWEEP_POINT = ("value", "sentence", "reason")
_CROSSING = ("sentence", "value")


def _only(row: Dict[str, Any], keys: Sequence[str]) -> Dict[str, Any]:
    return {k: v for k, v in row.items() if k in keys}


def _without(row: Dict[str, Any], keys: Sequence[str]) -> Dict[str, Any]:
    return {k: v for k, v in row.items() if k not in keys}


def _no_series(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _no_series(v) for k, v in node.items() if k not in _PER_YEAR}
    if isinstance(node, list):
        return [_no_series(v) for v in node]
    return node


def short_document(doc: Dict[str, Any]) -> Dict[str, Any]:
    """run_document's document less what SHORT_DOCUMENT_NOTE names: every
    part kept is the document's own, unchanged and in its order."""
    out = _no_series(_without(doc, _LEFT_OUT))
    if out.get("sweeps"):
        out["sweeps"] = [{**sweep, "rows": [_only(r, _SWEEP_POINT) for r in sweep["rows"]]}
                         for sweep in out["sweeps"]]
    if out.get("break_evens"):
        out["break_evens"] = [
            {**be, "across": [
                {**across, "rows": [
                    {**_only(r, ("value", "break_evens")),
                     "break_evens": [_only(x, _CROSSING) for x in r.get("break_evens") or []]}
                    for r in across["rows"]]}
                for across in be["across"]]} if be.get("across") else be
            for be in out["break_evens"]]
    return out


def compare(raw: Any, *, today: datetime.date, sweeps: Sequence[str] = (),
            break_evens: Sequence[str] = (), crash_panel: Optional[str] = None,
            read_back: str = "short", document: str = "short",
            limits: Limits = Limits()) -> Tuple[bool, str]:
    """`(is_error, text)` for one comparison. The text is the answer flow's
    lead, the read-back block (short or full) and the `--json` document (by
    default `short_document`'s cut, after the line saying what it leaves
    out), each separated by a blank line; a refusal is the refusal alone."""
    if read_back not in ("short", "full"):
        return True, f"{REFUSED} read_back is 'short' or 'full', got {read_back!r}."
    if document not in ("short", "full"):
        return True, f"{REFUSED} document is 'short' or 'full', got {document!r}."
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
    whole = document_of(run)
    parts = [answer_flow_lead(), "\n".join([READ_BACK_HEADER, *lines])]
    if document == "short":
        parts.append(SHORT_DOCUMENT_NOTE)
        whole = short_document(whole)
    parts.append(json.dumps(whole, indent=2, ensure_ascii=False))
    return False, "\n\n".join(parts)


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
            document=payload.get("document") or "short",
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
