"""
The answer in a friend's voice (docs/specs/2026-12-09-friend-voice.md): the
numbers a run rests on as a table the person can push back on, the guesses
that could make the losing plan win, and what the run adds up, built here
from the run so the answer quotes them instead of composing them.

    assumptions(spec, raw, det, break_evens) -> [{label, figure, source, if_different, keys}]
    losing_line(spec, raw, rows, break_evens, order, within) -> str | None
    method_line(spec, det) -> str
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .money import money, percent

_OWNED = ("condo", "house")
# zero real price growth, in words (warning_notes reads it as a figure of 0)
ZERO_REAL = "rise only with inflation, no faster"


def _typed(raw: Dict[str, Any], key: str) -> Any:
    """The figure as typed, or None; a cost line is found in its list by
    name (rev-r15 S1)."""
    node: Any = raw
    for part in key.split("."):
        if isinstance(node, list):
            node = next((item for item in node
                         if isinstance(item, dict) and item.get("name") == part), None)
            if node is None:
                return None
            continue
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _said(raw: Dict[str, Any], key: str) -> Any:
    """The `sources` entry for a key, or for the nearest block holding it
    (a cost line's source is its list's)."""
    sources = raw.get("sources") or {}
    parts = key.split(".")
    for i in range(len(parts), 0, -1):
        said = sources.get(".".join(parts[:i]))
        if said is not None:
            return said
    return None


def _value(raw: Dict[str, Any], key: str) -> Any:
    """The figure a key runs at: as typed, else the one it inherits."""
    from .sweep import inherited_value
    typed = _typed(raw, key)
    if typed is not None:
        return typed
    inherits = inherited_value(raw, key)
    return inherits[0] if inherits is not None else None


def source(spec: Any, raw: Dict[str, Any], key: str) -> str:
    """Where a figure comes from, in the person's words, from `sources`:
    theirs, the assistant's guess, a published figure it names, an engine
    default, or a typed figure nobody sourced."""
    from .serialization import default_anchor
    from .sweep import inherited_value
    said = _said(raw, key)
    if said == "user":
        return "you"
    if said == "assistant":
        return "my guess"
    if isinstance(said, str) and said.startswith("anchor:"):
        # never an anchor's name in a cell: the citation is the fine print's
        return "a published figure"
    if _typed(raw, key) is not None:
        return "no source given"
    inherits = inherited_value(raw, key)
    if inherits is not None and not inherits[1].startswith("the engine's default"):
        return inherits[1]                       # "the condo's rate"
    anchor = default_anchor(spec, key) if spec is not None else None
    if anchor is None or anchor.kind == "neutral":
        # a neutral default stands for no view at all ("just inflation")
        if key.endswith(".value_growth_rate"):
            return "my guess: no source for where prices are headed"
        return "my guess: no source behind it"
    return "a standard planning figure"


def tied_ladder(raw: Dict[str, Any], key: str) -> Optional[str]:
    """The renewal ladder a plan's typed rate stands for too, or None
    (judge12 J3): one typed renewal figure equal to the rate, from the same
    source. The table says them as one row ("4.01%, now and at renewal"), so
    a break-even on the rate moves both (`sweep.with_value`; a sweep moves
    the rate alone)."""
    option, _, leaf = key.rpartition(".")
    if leaf != "mortgage_rate" or option not in _OWNED:
        return None
    ladder_key = f"{option}.mortgage_renewal_rates"
    rate, ladder = _typed(raw, key), _typed(raw, ladder_key)
    if isinstance(ladder, list) and len(ladder) == 1:
        ladder = ladder[0]
    numbers = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (rate, ladder))
    if not numbers or abs(ladder - rate) >= 1e-12:
        return None
    return ladder_key if source(None, raw, ladder_key) == source(None, raw, key) else None


def _pct(v: float) -> str:
    return percent(v)


def _years(n: Any) -> str:
    return f"{n} year" if n == 1 else f"{n} years"


def _owned(raw: Dict[str, Any]) -> List[str]:
    return [o for o in _OWNED if isinstance(raw.get(o), dict)]


def _kind(raw: Dict[str, Any], option: str, word: str) -> str:
    """"Condo price", or "Price" alone is never said: the kind names the row."""
    return f"{option.capitalize()} {word}"


def _row(label: str, figure: str, keys: Sequence[str], spec: Any,
         raw: Dict[str, Any]) -> Dict[str, Any]:
    sources = [source(spec, raw, k) for k in keys]
    theirs = next((s for s in sources if s != "you"), "you")
    return {"label": label, "figure": figure, "source": theirs, "if_different": None,
            "keys": list(keys)}


def _split(spec: Any, raw: Dict[str, Any], label: str, figure: str,
           parts: Sequence[Tuple[str, str, Sequence[str]]]) -> List[Dict[str, Any]]:
    """One row over its parts when they share a source; else a row per part,
    so the person's figure is never called a guess nor a guess theirs
    (rev-r14 B2). Each part: its own label, its own figure, its keys."""
    parts = [p for p in parts if p[2]]
    if len({source(spec, raw, k) for _, _, keys in parts for k in keys}) <= 1:
        return [_row(label, figure, [k for _, _, keys in parts for k in keys], spec, raw)]
    return [_row(words, said, keys, spec, raw) for words, said, keys in parts]


def _people_rows(spec: Any, raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The fixed rows over the person's own kind of figures, in the order the
    sample reads them, each present when its first key is."""
    rows: List[Dict[str, Any]] = []
    owned = _owned(raw)
    for o in owned:
        price = _typed(raw, f"{o}.initial_value")
        if isinstance(price, (int, float)):
            rows.append(_row(_kind(raw, o, "price"), money(price), [f"{o}.initial_value"],
                             spec, raw))
    years = _typed(raw, "years")
    if years is None:
        years = _typed(raw, "simulation.years")
    if years is not None:
        rows.append(_row("How long you'd stay", _years(years),
                         ["years" if _typed(raw, "years") is not None else "simulation.years"],
                         spec, raw))
    for o in owned:
        cash = _typed(raw, f"{o}.cash_available")
        if not isinstance(cash, (int, float)):
            continue
        words = "Savings" if len(owned) == 1 else _kind(raw, o, "savings")
        keys, figure = [f"{o}.cash_available"], money(cash)
        accounts = [(k, name) for k, name in (
            ("tax.fhsa.balance", "FHSA"), ("tax.renter_capital.fhsa", "FHSA"),
            ("tax.renter_capital.tfsa", "TFSA"), ("tax.renter_capital.rrsp", "RRSP"),
            ("tax.renter_capital.taxable", "taxable")) if isinstance(_typed(raw, k), (int, float))]
        held: List[str] = []
        split = ""
        parts: List[Tuple[str, str, Sequence[str]]] = [(words, figure, keys)]
        # the accounts only when they make up the figure exactly (a sum asserted)
        if accounts and abs(sum(_typed(raw, k) for k, _ in accounts) - cash) < 0.5:
            split = (f"all {accounts[0][1]}" if len(accounts) == 1 else
                     ", ".join(f"{money(_typed(raw, k))} {name}" for k, name in accounts))
            held = [k for k, _ in accounts]
            if len({source(spec, raw, k) for k in held}) == 1:
                parts.append(("Where the savings sit", split, held))
            else:
                # accounts of two sources: each its own row (rev-r14 B2's class)
                parts += [(f"In the {name}", money(_typed(raw, k)), [k]) for k, name in accounts]
        # the renter's invested pile, when it is the same savings
        pile = _typed(raw, "rent.invested_down_payment")
        if isinstance(pile, (int, float)) and abs(pile - cash) < 0.5:
            parts.append(("Kept invested if you rent", money(pile), ["rent.invested_down_payment"]))
        rows += _split(spec, raw, words, figure + (f" ({split})" if split else ""), parts)
    if owned:
        # judge12 J1: on every run that buys, typed or not (untyped is the
        # engine's "no"); its cell is ranking's, from a run with it flipped
        o = next((x for x in owned if isinstance(_typed(raw, f"{x}.first_time_buyer"), bool)),
                 owned[0])
        typed = _typed(raw, f"{o}.first_time_buyer")
        first = typed is True
        # untyped, it is nobody's: no source lookup (it would re-enter the loader)
        row = (_row("First home", "yes" if first else "no", [f"{o}.first_time_buyer"], spec, raw)
               if typed is not None else
               {"label": "First home", "figure": "no", "source": "", "if_different": None,
                "keys": [f"{o}.first_time_buyer"]})
        if row["source"] != "you":
            # judge10 T4: never given; the closing asks it
            row["source"] = "my guess: you didn't say" + (
                "; a first home adds a Québec credit"
                if not first and str(raw.get("province", "")).upper() == "QC" else "")
        rows.append(row)
    rent, moved = _typed(raw, "rent.monthly_rent"), _typed(raw, "rent.move_out_year")
    if isinstance(rent, (int, float)):
        if moved is not None:
            rows += _split(spec, raw, "Paid at home",
                           f"{money(rent)} a month, {moved} more year{'' if moved == 1 else 's'}",
                           [("Paid at home", f"{money(rent)} a month", ["rent.monthly_rent"]),
                            ("When you'd move out", f"in {_years(moved)}",
                             ["rent.move_out_year"])])
        else:
            rows.append(_row("Rent", f"{money(rent)} a month", ["rent.monthly_rent"], spec, raw))
    apartment = _typed(raw, "rent.reset_to_monthly_rent")
    if isinstance(apartment, (int, float)):
        rows.append(_row("The apartment after that", f"{money(apartment)} a month",
                         ["rent.reset_to_monthly_rent"], spec, raw))
    saving, wait = _typed(raw, "wait.monthly_saving"), _typed(raw, "wait.years")
    if isinstance(saving, (int, float)):
        rows += _split(spec, raw, "Put aside each month", money(saving) + (
            f", for {_years(wait)}, then buy" if wait is not None else ""),
            [("Put aside each month", money(saving), ["wait.monthly_saving"]),
             ("How long you'd save", f"{_years(wait)}, then buy",
              ["wait.years"] if wait is not None else [])])
    elif wait is not None:
        rows.append(_row("How long you'd save", f"{_years(wait)}, then buy", ["wait.years"],
                         spec, raw))
    pay, home = _typed(raw, "income.annual_income"), _typed(raw, "income.monthly_take_home")
    parts = [p for p in (
        ("Income", f"{money(pay)} a year", ["income.annual_income"]) if pay is not None else None,
        ("Take-home pay", f"{money(home)} a month after tax", ["income.monthly_take_home"])
        if home is not None else None) if p is not None]
    if parts:
        rows += _split(spec, raw, "Income", ", ".join(p[1] for p in parts), parts)
    return rows


def _said_form(raw: Dict[str, Any], key: str) -> str:
    """A rate's form beside it in the table: " effective" when typed so;
    "quoted" is the fine print's (judge10 R2)."""
    from .sweep import contract_form
    return " effective" if contract_form(raw, key) == " effective" else ""


def _guess_rows(spec: Any, raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The headline figures a person is likely not to know: the rate, price
    growth, the fee, rent growth, property tax and the extra closing costs."""
    from .sweep import rate_convention
    real = " real" if rate_convention(raw) == "real" else ""
    rows: List[Dict[str, Any]] = []
    owned = _owned(raw)
    both = len(owned) > 1

    def label(o: str, words: str) -> str:
        return f"{o.capitalize()} {words.lower()}" if both else words

    for o in owned:
        rate = _value(raw, f"{o}.mortgage_rate")
        if isinstance(rate, (int, float)):
            keys = [f"{o}.mortgage_rate"]
            # a guessed rate is no one's quote (rev-r14 low)
            guessed = source(spec, raw, keys[0]) == "my guess"
            figure = _pct(rate) + (" (a typical bank rate)" if guessed
                                   else _said_form(raw, keys[0]))
            renewal = _value(raw, f"{o}.mortgage_renewal_rates")
            if isinstance(renewal, list) and len(renewal) == 1:
                renewal = renewal[0]
            ladder_key = f"{o}.mortgage_renewal_rates"
            ladder = _typed(raw, ladder_key)
            form = _said_form(raw, f"{o}.mortgage_rate")
            # "now and at renewal" only when a ladder is typed (rev-r14 B1): an
            # untyped renewal is the engine holding the rate, said by its warning
            again = (ladder is not None and isinstance(renewal, (int, float))
                     and abs(renewal - rate) < 1e-12)
            # the rate and its renewal share a row only when they share a
            # source: a person's quote beside the assistant's renewal stays
            # theirs; shared, a search moves them together (judge12 J3)
            if tied_ladder(raw, f"{o}.mortgage_rate") is not None:
                figure += ", now and at renewal"
                keys.append(ladder_key)
                ladder = None
            row = _row(label(o, "Mortgage rate"), figure, keys, spec, raw)
            wait = raw.get("wait") if isinstance(raw.get("wait"), dict) else None
            if (wait is not None and row["source"] != "you" and wait.get("mortgage_rate") is None
                    and (wait.get("option") or o) == o):
                row["figure"] += ", also used for buying later"   # the wait's loan opens at it
            rows.append(row)
            if ladder is not None:
                # a ladder of its own is a guess of its own
                rates = ladder if isinstance(ladder, list) else [ladder]
                said = (_pct(rate) + form + ", today's rate again" if again
                        else " then ".join(_pct(r) for r in rates) + form)
                rows.append(_row(label(o, "Rate at renewal"), said, [ladder_key], spec, raw))
    for o in owned:
        growth = _value(raw, f"{o}.value_growth_rate")
        if isinstance(growth, (int, float)):
            verb = "rise" if growth > 0 else "fall"
            # prices that do not move stay flat (rev-r14 low); zero real
            # growth rises with inflation, said without "0.00% real" (the
            # lead, 2026-12-09: jargon to the reader; the fine print keeps it)
            figure = ("stay flat" if growth == 0 and not real
                      else ZERO_REAL if growth == 0
                      else f"{verb} {_pct(abs(growth))}{real} a year")
            # inflation as the person types rates: as quoted, the run's
            # inflation; in real terms, zero
            flat = 0.0 if real else getattr(getattr(spec, "economic", None), "inflation_rate", None)
            if isinstance(flat, (int, float)) and abs(growth - flat) < 1e-9 \
                    and figure not in ("stay flat", ZERO_REAL):
                figure += ", just inflation"
            rows.append(_row(f"{o.capitalize()} prices", figure, [f"{o}.value_growth_rate"],
                             spec, raw))
    for o in owned:
        fee = _typed(raw, f"{o}.monthly_fee")
        if isinstance(fee, (int, float)):
            rows.append(_row(f"{o.capitalize()} fee", f"{money(fee)} a month",
                             [f"{o}.monthly_fee"], spec, raw))
    if isinstance(raw.get("rent"), dict):
        key, words = (("rent.reset_market_escalation_rate", "Apartment rent increases")
                      if _typed(raw, "rent.reset_to_monthly_rent") is not None
                      else ("rent.rent_escalation_rate", "Rent increases"))
        growth = _value(raw, key)
        if isinstance(growth, (int, float)):
            rows.append(_row(words, f"{_pct(growth)}{real} a year", [key], spec, raw))
    for o in owned:
        tax = _typed(raw, f"{o}.property_tax_rate")
        if isinstance(tax, (int, float)):
            rows.append(_row(label(o, "Property tax"), f"{_pct(tax)} of the value a year",
                             [f"{o}.property_tax_rate"], spec, raw))
    for o in owned:
        # each cost line a row of its own (rev-r14 S1; judge10 T3): a tax bill
        # typed as lines is a figure like any other
        for line in _typed(raw, f"{o}.other_recurring_costs") or []:
            if not isinstance(line, dict) or not isinstance(line.get("annual_amount"),
                                                            (int, float)):
                continue
            name = str(line.get("name", ""))
            words = re.sub(r"\s*\(.*\)$", "", name).replace("_", " ").strip()
            rows.append(_row(label(o, words[:1].upper() + words[1:]),
                             f"{money(line['annual_amount'])} a year",
                             [f"{o}.other_recurring_costs.{name}.annual_amount"], spec, raw))
    for o in owned:
        costs = _typed(raw, f"{o}.purchase_costs")
        if isinstance(costs, (int, float)):
            rows.append(_row(label(o, "Extra closing costs"), money(costs),
                             [f"{o}.purchase_costs"], spec, raw))
    return rows


def _generic_row(spec: Any, raw: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    """Any other key, in its plain words, at the figure it runs at."""
    from .break_even import MONEY_LEAVES
    from .sweep import _fmt_value, _plain_key, figure_unit, one_year, plain_label, rate_convention
    v = _value(raw, key)
    if isinstance(v, bool):
        figure = "yes" if v else "no"
    elif key.endswith(".annual_maintenance_rate") and isinstance(v, (int, float)):
        figure = f"{_pct(v)} of the price a year"
    elif isinstance(v, (int, float)):
        unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
        # rev-r15 L3: "1 years" said as "1 year"
        figure = one_year(f"{unit}{_fmt_value(key, v)}{plain_label(key, rate_convention(raw), raw)}"
                          f"{figure_unit(key, raw)}")
    else:
        return None
    words = _table_words(key, raw) or _plain_key(key, raw)
    return _row(words[0].upper() + words[1:], figure, [key], spec, raw)


# judge11 C4: a year count's row as a plain question, its owner named only
# beside the other kind
_TABLE_WORDS = {"mortgage_term_years": ("how long the mortgage runs (amortization)",
                                        "how long the {o}'s mortgage runs (amortization)"),
                "mortgage_renewal_years": ("years between rate renewals",
                                           "years between the {o}'s rate renewals")}


def _table_words(key: str, raw: Dict[str, Any]) -> Optional[str]:
    owner, _, leaf = key.rpartition(".")
    if leaf not in _TABLE_WORDS or owner not in _OWNED:
        return None
    alone, beside = _TABLE_WORDS[leaf]
    return beside.format(o=owner) if len(_owned(raw)) > 1 else alone


# --- if it's different: a break-even's nearest step each way ---------------------------

def _entry(break_evens: Sequence[Dict[str, Any]], key: str) -> Optional[Dict[str, Any]]:
    for entry in break_evens or []:
        if entry.get("key") == key and isinstance(entry.get("cheapest_changes"), dict):
            return entry
    return None


def with_changes(raw: Dict[str, Any],
                 break_evens: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each entry with the steps of the cheapest plan along its key. A run
    beside a wait carries them; a two-plan run carries its pair's crossings
    instead, so its steps are read here with the same solver over the same
    searched stretch (a flip left out of the table is one the answer never
    says)."""
    from .break_even import cheapest_changes
    out: List[Dict[str, Any]] = []
    for entry in break_evens or []:
        if (not isinstance(entry.get("cheapest_changes"), dict) and entry.get("key")
                and entry.get("searched")):
            try:
                changes = cheapest_changes(raw, entry["key"], entry["searched"],
                                           entry.get("base_value"))
            except Exception:
                changes = None
            if isinstance(changes, dict):
                entry = {**entry, "cheapest_changes": changes}
        out.append(entry)
    return out


# judge11 C1, coarsened: a side lists this many changes of the short
# version, then says where the answer changes again
_CELL_STEPS = 2


def _cell_unit(key: str) -> str:
    """The unit after a cell's figure, the row's own (judge11, the lead's
    answer: "0.03% of the price a year"); a year count says its own
    (`_with_years`)."""
    leaf = key.rsplit(".", 1)[-1]
    if leaf in ("mortgage_rate", "mortgage_renewal_rates"):
        return ""
    if leaf == "annual_maintenance_rate":
        return " of the price a year"
    if leaf == "property_tax_rate":
        return " of the value a year"
    if leaf.startswith("monthly_"):
        return " a month"
    if leaf in ("annual_amount", "annual_income") or leaf.endswith("_rate"):
        return " a year"
    return ""


def _change_words(before: Dict[str, Any], now: Dict[str, Any], names: Dict[str, str]) -> str:
    """What changes in the short version from `before` to `now` (two lead
    records, their `tie` groups), in transition words, every clause naming
    its subject (rev-r16 B1: no "it", ever):

    - one plan alone: "X is clearly the cheapest";
    - a tie out of one cheapest plan, or one sharing no plan with the tie
      before: "X and Y come out about even";
    - otherwise "Y comes out about even too", "W is no longer about even",
      or both (judge12 J5: the lead's own words; "the tie" was never
      defined where the reader met it).
    """
    from .ranking import _join, said_order
    was, tie = set(before["tie"]), set(now["tie"])

    def join(plans: Any) -> str:
        return _join([names[o] for o in said_order(plans)])

    if len(tie) == 1:
        return f"{join(tie)} is clearly the cheapest"
    if len(was) == 1 or not was & tie:
        return f"{join(tie)} come out about even"
    added, dropped = tie - was, was - tie
    said = []
    if added:
        said.append(f"{join(added)} come{'s' if len(added) == 1 else ''} out about even too")
    if dropped:
        said.append(f"{join(dropped)} {'is' if len(dropped) == 1 else 'are'} no longer about even")
    return " and ".join(said)


def _merged(key: str, holds: Dict[str, Any], chain: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """judge12 J5: two steps on one side closer than 0.05 points (or $5)
    are one clause, at the farther, saying the change across both ("above
    1.08%: buying now drops out…; above 1.09%: renting is clearly the
    cheapest" read as two moves where a person sees one); a pair that ends
    where it began says nothing (a count of years, a whole step apart,
    never merges)."""
    from .break_even import MONEY_LEAVES
    close = 5.0 if key.rsplit(".", 1)[-1] in MONEY_LEAVES else 0.0005
    out: List[Dict[str, Any]] = []
    start = None                 # the nearest value of the clause being merged into
    for step in chain:
        if start is not None and abs(step["value"] - start) < close:
            # within the span of the clause's first step: a run of near steps
            # never stretches one clause past 0.05 points (or $5)
            out[-1] = step
            before = out[-2] if len(out) > 1 else holds
            if set(step["tie"]) == set(before["tie"]):
                out.pop()
                start = None     # nothing left to merge into: the next step stands alone
        else:
            out.append(step)
            start = step["value"]
    return out


def if_different(raw: Dict[str, Any], key: str, changes: Dict[str, Any], base: Any,
                 today_only: bool = False, loser: Optional[str] = None,
                 figure: Optional[str] = None) -> Optional[str]:
    """The cell, or None for an unsettled search or one with no steps: each
    point along the key where the short version (`ranking.lead`) would
    change, in order outward from the run's value, each said in plain words
    (judge11 C1), from the same reads the lead is written from
    (`break_even.verdict_steps`, `lead_steps`)."""
    from .break_even import _inside, _names_at, _step_decimals
    from .ranking import table_name
    from .sweep import inherited_value
    from .sources import MONEY_LEAVES
    if "unsettled" in changes or "steps" not in changes or "lead_steps" not in changes:
        return None
    figure = figure or ("today's rate" if today_only else None)
    lead_steps = changes["lead_steps"]
    unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
    after = _cell_unit(key)
    numeric = isinstance(base, (int, float)) and not isinstance(base, bool)
    inherits = inherited_value(raw, key) if base is None else None
    at = float(base) if numeric else inherits[0] if inherits is not None else None
    lo, hi = changes["searched"]
    holds = lead_steps["holds"]
    if not (lead_steps["below"] or lead_steps["above"]):
        # rev-r15 B1: a refusal ends a search with no step as it ends one with
        refused = [r for r in (_refusal(raw, key, changes, d, e, unit)
                               for d, e in (("below", lo), ("above", hi))) if r is not None]
        named = f" with {figure}" if figure else ""
        return _with_years(key, "; ".join([
            f"same answer{named} anywhere from {unit}{_edge(key, lo)}{after} to "
            f"{unit}{_edge(key, hi)}{after}", *refused]))
    sides: List[str] = []
    for direction, edge in (("below", lo), ("above", hi)):
        chain = _merged(key, holds, lead_steps[direction])
        if chain:
            # rev-r16 S4: the decimals the shown figures need, not the whole chain's
            extra, chain = _step_decimals(key, chain[:_CELL_STEPS + 1], at)
        if not chain:
            refused = _refusal(raw, key, changes, direction, edge, unit)
            sides.append(refused if refused is not None else
                         f"same answer even at {unit}{_edge(key, edge)}{after}")
            continue
        before = holds
        for n, step in enumerate(chain):
            said_at = _said_at(key, step, extra, direction, unit, after)
            if n == _CELL_STEPS:
                at_word = "at " if said_at[0].isdigit() else ""
                sides.append(f"…and the answer changes again {at_word}{said_at}: ask me")
                break
            names = _names_at(raw, key, _inside(key, *step["interval"]), table_name)
            if names is None:
                return None
            words = _change_words(before, step, names)
            sides.append(f"{said_at}: {words}")
            before = step
        else:
            refused = _refusal(raw, key, changes, direction, edge, unit)
            if refused is not None:
                sides.append(refused)   # judge10 T2: a cell that runs into a refusal says so
    if figure:
        # each clause names the figure it moves, in its own words
        sides = [s.replace("same answer even at ", f"same answer even with {figure} at ")
                 if s.startswith("same answer even at ")
                 else s.replace("changes again ", f"changes again with {figure} ")
                 if s.startswith("…") else f"{figure} {'at ' if s[0].isdigit() else ''}{s}"
                 for s in sides]
    return "; ".join(_with_years(key, s) for s in sides)


def lead_sentence(raw: Dict[str, Any], key: str, changes: Dict[str, Any],
                  base: Any) -> Optional[str]:
    """A ranked break-even in the lead's words, or None where the search
    carries no lead steps: the plans it ranks, the run's own tie group at the
    run's value, then the cell. It said "house is cheapest at this run's
    2.10%" beside a lead saying buying now and saving then buying come out
    about even, and "rent is cheapest (…: too close to call)" beside a cell
    saying renting comes out about even too (trial 15 A K3, the read-back)."""
    from .break_even import _COUNT_WORDS, _names_at
    from .ranking import _join, table_name
    from .sweep import inherited_value
    from .sources import MONEY_LEAVES
    if "unsettled" in changes or "lead_steps" not in changes:
        return None
    cell = if_different(raw, key, changes, base)
    numeric = isinstance(base, (int, float)) and not isinstance(base, bool)
    inherits = inherited_value(raw, key) if not numeric else None
    at = float(base) if numeric else inherits[0] if inherits is not None else None
    names = _names_at(raw, key, at, table_name) if at is not None else None
    if cell is None or names is None:
        return None
    options = changes["options"]
    among = (f"the {_COUNT_WORDS.get(len(options), str(len(options)))} plans ranked "
             f"({_join([names.get(o, o) for o in options])}; the 20%-down plan is not ranked)"
             if changes.get("named") else "every plan")
    from .sweep import INT_KEYS, _fmt_value
    unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
    # the run's value as the table's row prints it ("2.10%", "25 years",
    # "4.55% effective": the form a rate was typed in, said once, as the row says it)
    shown = (str(int(round(at))) if key in INT_KEYS
             else percent(at) if _fmt_value(key, at).endswith("%") else _edge(key, at))
    own = _with_years(key, f"at {unit}{shown}{_said_form(raw, key)}{_cell_unit(key)}")[3:]
    if inherits is not None:
        own += f" ({inherits[1]})"
    words = _change_words({"tie": []}, changes["lead_steps"]["holds"], names)
    # the read-back is the engine's voice: no "ask me" (the table's is the assistant's)
    return f"of {among}, at this run's {own}: {words}; {cell.replace(': ask me', '')}"


def lead_points(raw: Dict[str, Any], key: str, changes: Dict[str, Any],
                base: Any) -> List[Tuple[str, Any]]:
    """(label, value) for the point `lead_sentence` names first on each
    side: the nearest change of the short version, said as its clause says
    it ("below 3.01% a year", "at 24 years or less"), or the searched end the
    same answer holds to ("at the high end 5% a year"). The affordability
    beside the sentence is priced at these, so it names no point the
    sentence does not say (it said "at the flip below 1.9849% quoted")."""
    from .break_even import _step_decimals
    from .sweep import INT_KEYS, inherited_value
    from .sources import MONEY_LEAVES
    lead_steps = changes["lead_steps"]
    unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
    after = _cell_unit(key)
    numeric = isinstance(base, (int, float)) and not isinstance(base, bool)
    inherits = inherited_value(raw, key) if not numeric else None
    at = float(base) if numeric else inherits[0] if inherits is not None else None
    out: List[Tuple[str, Any]] = []
    for direction, edge, end in (("below", changes["searched"][0], "low"),
                                 ("above", changes["searched"][1], "high")):
        chain = _merged(key, lead_steps["holds"], lead_steps[direction])
        if chain:
            extra, chain = _step_decimals(key, chain[:_CELL_STEPS + 1], at)
        if chain:
            step = chain[0]
            said = _with_years(key, _said_at(key, step, extra, direction, unit, after))
            if key in INT_KEYS:
                lo, hi = step["interval"]
                value: Any = int(round(hi if direction == "below" else lo))
            else:
                value = step["value"]
            out.append((f"at {said}" if said[0].isdigit() else said, value))
        else:
            shown = _with_years(key, f"at {unit}{_edge(key, edge)}{after}")[3:]
            out.append((f"at the {end} end {shown}", edge))
    return out


def _year_count(key: str) -> bool:
    from .sweep import INT_KEYS
    return key in INT_KEYS and (key.endswith("years") or key.endswith("_year"))


def _with_years(key: str, clause: str) -> str:
    """A count of years says so (rev-r15 B2, L2: "below 2" on the saving
    time): each whole figure after "below", "above" or "at" in a year-count
    key's clause, unless it says so already."""
    if not _year_count(key):
        return clause
    return re.sub(r"\b(below|above|at|from|to) (\d+)\b(?![\d.%]| years?\b)",
                  lambda m: f"{m.group(1)} {_years(int(m.group(2)))}", clause)


def _said_at(key: str, step: Dict[str, Any], extra: int, direction: str, unit: str,
             after: str) -> str:
    """Where a step's stretch begins, as a cell and the losing line print it.
    A whole-number key names the first whole figure past the step, inclusive
    (trial 15 A: "below 25 years: …; above 25 years: …" with the run at 25,
    each threshold the run's own value): "24 years or less", "26 years or
    more"; a step's value is the last figure on the near side, its interval
    the stretch past it."""
    from .sweep import INT_KEYS
    if key not in INT_KEYS:
        return f"{direction} {unit}{_threshold(key, step['value'], extra, direction)}{after}"
    lo, hi = step["interval"]
    n = int(round(hi if direction == "below" else lo))
    return f"{_years(n) if _year_count(key) else n} or {'less' if direction == 'below' else 'more'}"


# the figure a clause moves, in a row that holds more than one (rev-r15 B2)
FIGURE_WORDS = {
    "mortgage_rate": "today's rate", "mortgage_renewal_rates": "the renewal rate",
    "wait.monthly_saving": "the monthly saving", "wait.years": "the saving time",
    "rent.monthly_rent": "the rent at home", "rent.move_out_year": "the time at home",
    "income.annual_income": "the income", "income.monthly_take_home": "the take-home pay",
    "cash_available": "the savings", "rent.invested_down_payment": "the savings kept invested",
}


def _figure_words(key: str) -> str:
    leaf = key.rsplit(".", 1)[-1]
    return FIGURE_WORDS.get(key) or FIGURE_WORDS.get(leaf) or f"the {leaf.replace('_', ' ')}"


def _trimmed(said: str) -> str:
    """A percentage without its trailing zeros (rev-r15 L1, the lead's
    answer: thresholds keep two decimals, "3.10%" printed "3.1%")."""
    if said.endswith("%") and "." in said:
        return said[:-1].rstrip("0").rstrip(".") + "%"
    return said


def _threshold(key: str, value: float, extra: int, direction: str) -> str:
    """A step's threshold as a cell prints it: two decimals on a rate less
    trailing zeros (rev-r15 L1); a dollar figure in whole dollars (cents where
    the steps need them to stay apart) rounded away from the run's value, so
    every figure past the printed one is past the step (rev-r16 L3)."""
    from .break_even import fmt_threshold
    return _trimmed(fmt_threshold(key, value, extra, direction))


def _edge(key: str, value: float) -> str:
    """A searched end as printed, its trailing zeros dropped: the ends are
    exact, so "10%" says no less than "10.00%" (judge10 R4)."""
    from .sweep import _fmt_value
    return _trimmed(_fmt_value(key, value))


def _refusal(raw: Dict[str, Any], key: str, changes: Dict[str, Any], direction: str,
             edge: float, unit: str) -> Optional[str]:
    """The clause for a side whose search a refusal ends at `edge` (judge10
    T2): past the last accepted point the loader refuses; None when it does
    not, or when the cause is neither a plan's cash nor a wait that never buys."""
    from .break_even import _names_at
    from .sweep import _fmt_value
    from .ranking import table_name
    # a cause is set only where a refusal ends the side (`refused_past`)
    cause = (changes.get("refused_cause") or {}).get(direction) or {}
    names = _names_at(raw, key, edge, table_name) or {}
    head = f"{direction} {unit}{_edge(key, edge)}, "   # rev-r16 L2: the ends' own format
    if cause.get("kind") == "cash":
        option = cause["option"]
        return head + f"{names.get(option, option)} isn't possible with your savings"
    if cause.get("kind") == "never_buys":
        return head + "the saving never covers the purchase"
    return None


def _nearness(changes: Dict[str, Any], base: Any) -> float:
    """How near the nearer side's first step sits, as a share of the run's
    value (the guesses' order: nearest flip first)."""
    steps = changes.get("steps") or {}
    gaps = [abs(side[0]["value"] - base) / max(abs(base), 1e-9)
            for side in (steps.get("below"), steps.get("above")) if side]
    return min(gaps) if gaps else float("inf")


def assumptions(spec: Any, raw: Dict[str, Any], break_evens: Sequence[Dict[str, Any]],
                loser: Optional[str] = None) -> List[Dict[str, Any]]:
    """The table's rows: the person's figures first, then the guesses this
    call broke even on, nearest flip first, then the other headline guesses;
    every other key the person stated, and every key broken even on, has a
    row too."""
    rows = table_rows(spec, raw, [e.get("key") for e in break_evens or []])
    return _with_cells(spec, raw, rows, break_evens, loser)


def table_rows(spec: Any, raw: Dict[str, Any], searched: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    """The rows alone, before any cell: they read only the config and the
    keys broken even on, so a check before the run reads the same rows."""
    rows = _people_rows(spec, raw) + _guess_rows(spec, raw)
    held = {k for row in rows for k in row["keys"]}
    for key in searched:
        if key and key not in held:
            row = _generic_row(spec, raw, key)
            if row is not None:
                rows.append(row)
                held.add(key)
    for key, said in (raw.get("sources") or {}).items():
        if said in ("user", "assistant") and key not in held:
            row = row_when_listed(spec, raw, key)
            if row is not None:
                rows.append(row)
                held.add(key)
    return rows


def row_when_listed(spec: Any, raw: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    """The row a key the person or the assistant listed gets beyond the
    headline rows, or None; the one predicate the refusal of an unlisted
    figure reads too (rev-r17 S2: a figure whose row came only from being
    listed dodged the refusal by staying unlisted). judge10 T3: every figure
    typed has a row, so a guess's break-even can reach the person; the run's
    own settings (mode, paths, seed, volatilities) and the crash inputs stay
    in the fine print (switches such as "auto" are no figure: `_generic_row`
    skips them). With a wait, its years are the FHSA's saving years: "the
    time until you buy: 0 years" beside "for 3 years, then buy" reads as a
    contradiction."""
    if key == "tax.fhsa.years_until_purchase" and isinstance(raw.get("wait"), dict):
        return None
    if key.startswith(("simulation.", "economic.", "market_scenario")) or ".price_shock." in key:
        return None
    return _generic_row(spec, raw, key)


def _with_cells(spec: Any, raw: Dict[str, Any], rows: List[Dict[str, Any]],
                break_evens: Sequence[Dict[str, Any]], loser: Optional[str]) -> List[Dict[str, Any]]:
    near: Dict[int, float] = {}
    for i, row in enumerate(rows):
        # every key of the row (rev-r14 S2); the ruling: the person's own
        # figures have no flip cell
        # ("you" is the sources block's "user", read there: source() would
        # re-enter the loader for an untyped key's default)
        found = [(k, _entry(break_evens, k)) for k in row["keys"] if _said(raw, k) != "user"]
        found = [(k, e) for k, e in found if e is not None]
        tied = tied_ladder(raw, row["keys"][0])
        if tied is not None:
            # judge12 J3: the rate's search moved its renewal too: one clause
            # (the renewal searched alone still says its own, named)
            found = found[:1]
        if not found or row["source"] == "you":
            continue
        # rev-r15 B2: every key broken even has its say, each clause naming
        # the figure it moves where the row holds more than one
        cells: List[str] = []
        for key, entry in found:
            changes = entry["cheapest_changes"]
            # a typed renewal stays put while the rate moves
            today_only = (key.endswith(".mortgage_rate") and tied is None
                          and _typed(raw, f"{key.rsplit('.', 1)[0]}.mortgage_renewal_rates")
                          is not None)
            joint = tied is not None and key == row["keys"][0]
            figure = _figure_words(key) if len(row["keys"]) > 1 and not joint else None
            cell = if_different(raw, key, changes, entry.get("base_value"), today_only, loser,
                                figure)
            if cell is None:
                continue
            cells.append(cell)
            base = _value(raw, key)
            if isinstance(base, (int, float)):
                near[i] = min(near.get(i, float("inf")), _nearness(changes, base))
        row["if_different"] = "; ".join(cells) if cells else None
    mine = [r for r in rows if r["source"] == "you"]
    others = [(i, r) for i, r in enumerate(rows) if r["source"] != "you"]
    flipped = sorted((x for x in others if x[0] in near), key=lambda x: (near[x[0]], x[0]))
    rest = [x for x in others if x[0] not in near]
    return mine + [r for _, r in flipped] + [r for _, r in rest]


# --- the call that fills the cells this one left empty (judge11 C2) --------------------

NEXT_CALL = "[next call] break even: "


def next_call(raw: Dict[str, Any], rows: Sequence[Dict[str, Any]],
              break_evens: Sequence[Dict[str, Any]], cap: int) -> List[List[str]]:
    """The keys a second call breaks even on, `cap` to a call: every guess
    or default the table prints with no search in this call (a row with
    nothing there read "not tested"; judge11 C2). The rent's growth the Québec-lease warning names is such a default, so
    it is among them whenever the warning fires. Only keys with a default
    bracket."""
    from .break_even import _priced_options, default_bracket
    if len(_priced_options(raw)) != 2:
        return []                        # a break-even here is refused: three plans, no wait
    searched = {e.get("key") for e in break_evens or []}
    keys: List[str] = []
    for row in rows:
        # the person's own figures, published ones, a typed figure nobody
        # sourced and one that follows another ("the condo's rate") have none;
        # by key, not by row (rev-r16 S1): a cell on the rate leaves the
        # renewal sharing its row unsearched
        if row["source"].startswith(("my guess", "a standard")):
            # judge12 J3: a tied row is searched on its rate, the renewal with it
            keys.extend(row["keys"][:1] if tied_ladder(raw, row["keys"][0]) else row["keys"])
    wanted: List[str] = []
    for key in dict.fromkeys(keys):
        if key in searched:
            continue
        try:
            default_bracket(raw, key)
        except ValueError:
            continue
        wanted.append(key)
    return [wanted[i:i + cap] for i in range(0, len(wanted), cap)]


# --- the guesses that could make the losing plan win -------------------------------------

_COUNT = {2: "two", 3: "three", 4: "four", 5: "five"}
# judge12 J2: a call after another (break_even_done) says only what it found,
# as the other guesses; "None…" is a lone call's, which searched them all
LOSING_NONE, LOSING_SOME = "None of the guesses I tested", "Of the guesses I tested"
LOSING_OTHER = "Of the other guesses I tested"


def losing_line(spec: Any, raw: Dict[str, Any], rows: Sequence[Dict[str, Any]],
                break_evens: Sequence[Dict[str, Any]], loser: Optional[str],
                loser_name: str) -> Optional[str]:
    """Which of the guesses this call searched could make the dearest plan
    clearly the cheapest, at the nearest threshold each way where it turns
    so (judge12 J4), read off every step of each search; None when no plan is
    clearly dearest, no guess was searched, or a search did not settle."""
    from .break_even import MONEY_LEAVES, _step_decimals
    if loser is None:
        return None
    found: List[str] = []
    searched = 0
    for row in rows:
        if row["source"] == "you":
            continue
        key, entry = next(((k, _entry(break_evens, k)) for k in row["keys"]
                           if _entry(break_evens, k) is not None), (row["keys"][0], None))
        if entry is None:
            continue
        changes = entry["cheapest_changes"]
        if "unsettled" in changes or "steps" not in changes:
            return None
        searched += 1
        unit = "$" if key.rsplit(".", 1)[-1] in MONEY_LEAVES else ""
        base = _value(raw, key)
        at = float(base) if isinstance(base, (int, float)) else None
        said: List[str] = []
        for direction in ("below", "above"):
            chain = changes["steps"].get(direction) or []
            if not chain:
                continue
            extra, chain = _step_decimals(key, chain, at)
            # judge12 J4: the cells' language: only where it turns clearly the
            # cheapest, never a "cheapest" inside a tie
            clear = next((s for s in chain if s["best"] == loser and s["decisive"]), None)
            if clear is None:
                continue
            # the cells' own figures (rev-r16 L3), so a threshold reads alike in both
            said.append(_said_at(key, clear, extra, direction, unit, ""))
        if said:
            words = row["label"][0].lower() + row["label"][1:]
            found.append(f"{words} {' or '.join(said)}")
    if not searched:
        return None
    if not found:
        return (f"{LOSING_NONE} makes {loser_name} clearly the cheapest, within the "
                f"ranges searched.")
    head = "only one" if len(found) == 1 else _COUNT.get(len(found), str(len(found)))
    return (f"{LOSING_SOME}, {head} could make {loser_name} clearly the cheapest: "
            f"{'; '.join(found)}.")


# --- how I worked it out ---------------------------------------------------------------

def _join(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _line_words(name: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", name).replace("_", " ").strip()


def method_line(spec: Any, det: Any) -> str:
    """What the run adds up, each part only when the run prices it, the
    credit for what is owned at the end, each Québec credit in today's
    dollars by plan, and the dollars it is all in."""
    from .ranking import table_name
    from .series import _today, buy_now_option
    parts: List[str] = []
    rent = spec.rent
    if rent is not None:
        parts.append("what you pay at home, then rent" if rent.move_out_year else "rent")
    owned = [o for o in _OWNED if getattr(spec, o, None) is not None]
    lines: List[str] = []
    for o in owned:
        params = getattr(spec, o)
        breakdown = getattr(det, o).breakdown if getattr(det, o, None) is not None else {}
        if breakdown.get("downpayment_pv", 0) > 0 and "the down payment" not in parts:
            parts.append("the down payment")
        if breakdown.get("mortgage_pv", 0) >= 1 and "the mortgage" not in parts:
            parts.append("the mortgage")
        insurance = getattr(params, "mortgage_insurance", None)
        if insurance is not None and insurance.required and insurance.premium > 0 \
                and "mortgage insurance" not in parts:
            parts.append("mortgage insurance")
        if getattr(params, "monthly_fee", 0) and f"{o} fees" not in parts:
            parts.append(f"{o} fees")
        if getattr(params, "annual_maintenance_rate", 0) and "upkeep" not in parts:
            parts.append("upkeep")
        for line in params.other_recurring_costs:
            words = _line_words(line.name)
            if line.annual_amount and words not in lines:
                lines.append(words)
    parts += [w for w in lines if w not in parts]
    if any((getattr(det, o).breakdown.get("purchase_costs_pv", 0) > 0)
           for o in owned if getattr(det, o, None) is not None):
        parts.append("closing costs")
    head = (f"For each path I added up what it would cost you over the "
            f"{_years(spec.simulation.years)}: {_join(parts)}.") if parts else ""
    owns: List[str] = []
    for o in owned:
        # each "minus" only where the run has it: an all-cash buyer owes nothing
        minus = (["selling costs"] if getattr(spec, o).selling_cost_rate else []) + (
            ["what's left on the mortgage"]
            if getattr(det, o, None) is not None and getattr(det, o).breakdown.get(
                "mortgage_pv", 0) >= 1 else [])
        said = "{kind} sold" + (f", minus {_join(minus)}" if minus else "")
        if said not in owns:
            owns.append(said)
    owns = [w.format(kind="the home" if len(owns) < len(owned) else f"the {o}")
            for w, o in zip(owns, owned)]
    credit = ""
    if owns:
        # one home is sold, never both (rev-r14 S3)
        either = owns[0] if len(owns) == 1 else ", or ".join(owns)
        credit = f" Then each path gets credit for what you'd own at the end: {either}"
        if rent is not None:
            credit += ", or, if you rented, your savings and what they earned"
        credit += "."
    elif rent is not None:
        credit = " Then renting gets credit for your savings and what they earned."
    credits: List[str] = []
    option = buy_now_option(spec)
    if option is not None and getattr(spec, option).purchase_credit > 0:
        credits.append(f"{money(getattr(spec, option).purchase_credit)} "
                       f"for {table_name(spec, option)}")
    central = getattr(det, "wait_central", None)
    if central is not None and central.record.purchase_year is not None:
        transfer = central.record.closing_records[0] if central.record.closing_records else None
        if transfer is not None and transfer.credit:
            k = central.record.purchase_year
            credits.append(f"{money(transfer.credit / _today(spec) ** k)} "
                           f"for {table_name(spec, 'wait', k)}")
    counted = (f" It also counts Québec's first-time-buyer credit: {', '.join(credits)}."
               if credits else "")
    return (f"{head}{credit}{counted} Everything is in today's dollars, so money from "
            f"different years compares fairly.").strip()
