"""
The plans the person asked about, ranked in plain words (judge round 7, the
answer's shape; docs/specs/2026-12-05-wait-then-buy.md, "The answer shape").

    ranking(spec, det, verdict) -> {"rows": [...], "settled_year", "columns", "lead"}

One row per priced option (buy now, the wait, keep renting; the 20%-down plan
is never a row: the owner's 12-07 card keeps it out of the verdict), cheapest
first. Each row carries a plain label built from the inputs, its gap to the
cheapest in dollars and as `gap_fraction` measures the verdict's margin, whether
that gap is inside the tie band, and, with a take-home figure, its money left
in year 1 (with the saving it holds) and in one settled year, the same year for
every row. `cells` is the row as the answer's table prints it; `lead` is one
sentence from the bands, printed only when the ranking agrees with the verdict.

The names a sentence uses for a plan (`plan_name`) and the table's labels
(`plan_label`) live here, so every plain sentence names a plan one way.
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from .money import money
from .anchors import ANCHORS
from .models import ComparisonDeterministicResult, ComparisonSpec, gap_fraction

RANKED = ("condo", "house", "rent", "wait")


def _buy_now(spec: ComparisonSpec) -> Optional[str]:
    from .series import buy_now_option
    return buy_now_option(spec)


def _kind(spec: ComparisonSpec, name: str) -> str:
    """" the house" / " the condo" when both kinds are priced (rev-r9 L2:
    "buying now" beside "buying the condo now" left the reader to guess),
    else nothing; the wait names the kind it buys."""
    if sum(getattr(spec, o, None) is not None for o in ("condo", "house")) < 2:
        return ""
    if name == "wait":
        return f" the {spec.wait.option}" if getattr(spec, "wait", None) is not None else ""
    return f" the {name}"


def plan_name(spec: ComparisonSpec, name: str, purchase_year: Optional[int] = None) -> str:
    """The one way a sentence names a plan (rev-r9 L2: the table, the
    20%-down line, the flips and the lender sentence): "renting", "buying
    now", "buying after year k"; with a condo and a house both priced, each
    by its kind ("buying the condo now", "buying the house after year k")."""
    if name == "rent":
        return "renting"
    if name == "wait":
        # a wait whose pile never reaches a purchase is renting while saving
        return ("saving without ever buying" if purchase_year is None
                else f"buying{_kind(spec, name)} after year {purchase_year}")
    return f"buying{_kind(spec, name)} now"


def plan_label(spec: ComparisonSpec, name: str, purchase_year: Optional[int] = None) -> str:
    """A plan as the table's first column names it, capitalized: the one
    name a path has everywhere (judge11 C4), with no number in it, so no
    name changes along a range a cell reads (rev-r15 B2): "Buying now",
    "Saving then buying", "Renting" or "Moving out later and renting",
    "Saving without buying"; with both kinds priced, each owned plan by its
    kind ("Buying the condo now", "Saving then buying the house")."""
    name_ = table_name(spec, name, purchase_year)
    return name_[0].upper() + name_[1:]


def table_name(spec: ComparisonSpec, name: str, purchase_year: Optional[int] = None) -> str:
    """The one name of a path in every line the answer quotes, unquoted and
    in lower case (judge11 C4, replacing judge10 R3's quoted labels). The
    read-back's lines keep `plan_name`. `purchase_year` says only whether
    the wait buys at all (None: it never does)."""
    if name == "rent":
        moved = spec.rent.move_out_year if spec.rent is not None else None
        return "moving out later and renting" if moved else "renting"
    if name == "wait":
        if purchase_year is None:      # a pile that never reaches a purchase
            return "saving without buying"
        return f"saving then buying{_kind(spec, name)}"
    return f"buying{_kind(spec, name)} now"


def cap(text: str) -> str:
    """A sentence's first letter up, past an opening quote."""
    for i, ch in enumerate(text):
        if ch.isalpha():
            return text[:i] + ch.upper() + text[i + 1:]
    return text


def _whole(dollars: float) -> int:
    return int(f"{dollars:.0f}")


def _money(dollars: float) -> str:
    whole = _whole(dollars)
    return f"-{money(-whole, None)}" if whole < 0 else f"{money(whole, None)}"


def _join(names: Sequence[str]) -> str:
    """Plan names as a list ending in "and"; where a name holds "and" itself
    every name is quoted (rev-r17 L3: "saving then buying and moving out
    later and renting" read as three plans)."""
    if len(names) == 1:
        return names[0]
    if any(" and " in n for n in names):
        names = [f'"{n}"' for n in names]
    return ", ".join(names[:-1]) + " and " + names[-1]


_SAID_ORDER = ("house", "condo", "wait", "rent")


def said_order(plans: Any) -> List[str]:
    """The order plans are named in a sentence of the short version, one
    fixed order, so the words are a function of the state alone (judge11
    C1); inside a tie nothing is ranked (judge11 coarsening)."""
    return sorted(plans, key=lambda o: (_SAID_ORDER.index(o) if o in _SAID_ORDER
                                        else len(_SAID_ORDER), o))


def lead_state(totals: Dict[str, float], band: float) -> FrozenSet[str]:
    """What the short version says, as a value: the tie group, the plans
    within the band of the cheapest, unordered; every other plan costs
    clearly more (judge11 coarsening of C1: no shade a reader does not need,
    so no step a cell must list for it). The lead is written from it
    (`_lead`), and the cells list where it changes along a key
    (`break_even.verdict_steps`), so the two cannot disagree."""
    best = min(totals, key=totals.get)
    return frozenset(o for o in totals if gap_fraction(totals[o], totals[best]) < band)


def _lead(names: Dict[str, str], band: float, totals: Dict[str, float]) -> str:
    """One sentence, written from `lead_state` alone:

    - a group of one: "X is clearly the cheapest; Y and Z cost clearly more
      than the cheapest.";
    - two or more: "X and Y come out about even, so close that a small change
      could flip it; Z costs clearly more than the cheapest." (the rest only
      when there is one).
    """
    tie = lead_state(totals, band)
    group = [names[o] for o in said_order(tie)]
    rest = [names[o] for o in said_order(set(totals) - tie)]
    said = (f"{cap(group[0])} is clearly the cheapest" if len(group) == 1 else
            f"{cap(_join(group))} come out about even, so close that a small change could "
            f"flip it")
    if rest:
        # rev-r17 S1: "than the cheapest", since a plan outside the tie can
        # sit inside the band of a plan in it (tight at 2.9% growth)
        said += (f"; {_join(rest)} cost{'s' if len(rest) == 1 else ''} clearly more than "
                 f"the cheapest")
    return said + "."


def _how_to_read(left: bool, settled: bool, saving: bool) -> str:
    """What the table's columns mean, as the sample's line says it."""
    text = ("How to read it: the second column is the bottom line. A smaller number is better, "
            "and \"the cheapest\" means that path wins.")
    if left:
        count = "two" if settled else "one"
        text += (f" The last {count} column{'s are' if settled else ' is'} your monthly breathing "
                 f"room: your pay after tax, minus housing costs"
                 + (", minus what you're putting aside." if saving else "."))
    return text


def _first_home_cell(raw: Dict[str, Any], rows: List[Dict[str, Any]],
                     totals: Dict[str, float], band: float, names: Dict[str, str]) -> None:
    """judge12 J1: the First home row's cell, computed: the short version's
    change from a run with every owned plan's first_time_buyer flipped (in A
    a first home moved renting from 4.39% to 6.00% behind, and nothing said
    so). None on the person's own answer, as for every figure of theirs."""
    import copy

    from .answer_tables import _change_words
    from .config import ConfigValidationError, load_config_dict
    from .deterministic import compute_deterministic
    row = next((r for r in rows if r["label"] == "First home"), None)
    if row is None or row["source"] == "you":
        return
    now = row["figure"] == "yes"
    flipped = copy.deepcopy(raw)
    for o in ("house", "condo"):
        if isinstance(flipped.get(o), dict):
            flipped[o]["first_time_buyer"] = not now
    try:
        det = compute_deterministic(load_config_dict(flipped))
    except (ConfigValidationError, ValueError):
        # the flipped config refused (an FHSA with no first home): no cell; a
        # path file that changed between loads is not a refusal, it surfaces
        return
    other = {name: getattr(det, name).total_pv for name in totals
             if getattr(det, name, None) is not None}
    if set(other) != set(totals):
        return
    before, after = lead_state(totals, band), lead_state(other, band)
    words = ("same answer" if before == after else
             _change_words({"tie": sorted(before)}, {"tie": sorted(after)}, names))
    row["if_different"] = f"{'no' if now else 'yes'}: {words}"


def ranking(spec: ComparisonSpec, det: ComparisonDeterministicResult,
            verdict: Any, futures: bool = False, raw: Optional[Dict[str, Any]] = None,
            break_evens: Sequence[Dict[str, Any]] = ()) -> Optional[Dict[str, Any]]:
    """The ranked rows; None with fewer than two plans priced. `futures`:
    whether a Monte Carlo ran (the wait's down line then names the price it
    reads). With the run's `raw` config, the friend-voice fields too
    (docs/specs/2026-12-09-friend-voice.md), the break-evens this call ran
    giving the "if it's different" cells."""
    totals = {name: getattr(det, name).total_pv for name in RANKED
              if getattr(det, name, None) is not None}
    if len(totals) < 2:
        return None
    band = ANCHORS["verdict.tie_band"].value
    k = det.wait_central.record.purchase_year if "wait" in totals else None
    order = sorted(totals, key=totals.get)
    best = order[0]
    names = {o: table_name(spec, o, k) for o in order}

    from .series import money_left, owned_money_left
    left = money_left(spec, det)
    settled = k + 1 if k is not None and left is not None else None

    rows: List[Dict[str, Any]] = []
    for o in order:
        gap = totals[o] - totals[best]
        frac = gap_fraction(totals[o], totals[best])
        row: Dict[str, Any] = {
            "option": o, "label": plan_label(spec, o, k),
            "gap": _whole(gap), "gap_frac": round(frac, 4),
            "within_band": frac < band,
        }
        cells = [row["label"]]
        if o == best:
            cells.append("the cheapest")
        else:
            # the friend's voice (2026-12-09): the band's call in words, the
            # share left to the fine print
            cells.append(f"{_money(gap)} more" + (": basically a tie" if row["within_band"] else ""))
        key = {"rent": "rent", "wait": "wait", _buy_now(spec): "buy_now"}.get(o)
        # rev-r10 S1: every owned row, the kind the wait does not buy too
        per_year = (left[key] if left is not None and key in left
                    else owned_money_left(spec, o)
                    if left is not None and o in ("condo", "house") else None)
        if per_year is not None:
            room = per_year[0]
            # the wait's saving sits in its renting years, and keep renting is
            # counted with the same deposits (spec A.2): both rows hold it
            saving = left["of_which_saving"][0] if o in ("wait", "rent") and k else 0.0
            row["money_left_y1"] = _whole(room - saving)
            row["saving_y1"] = _whole(saving)
            cells.append(_money(room - saving)
                         + (f" (after putting {_money(saving)} aside)" if row["saving_y1"] else ""))
            if settled is not None:
                row["money_left_settled"] = _whole(per_year[settled - 1])
                cells.append(_money(per_year[settled - 1]))
        row["cells"] = cells
        rows.append(row)

    n = spec.simulation.years
    columns = ["If you...", f"Over {n} year{'' if n == 1 else 's'}, compared with the cheapest path"]
    if left is not None:
        columns.append("Left each month for everything else, year 1")
        if settled is not None:
            columns.append(f"Year {settled}")
    lead = _lead(names, band, totals)
    # rev-r10 B2: where the futures make the call and call no plan (a tie by
    # them, or the best guess and most futures disagreeing), the bands' lead
    # would speak for them, and could say a plan most futures favour is
    # clearly the dearest; the answer then gives both figures (flow rule 3)
    futures_undecided = getattr(verdict, "rule", None) == "mc_floor" and not verdict.decisive
    agrees = (verdict is not None and verdict.best == best and not futures_undecided
              and bool(verdict.decisive) == (sum(r["within_band"] for r in rows) == 1))
    out = {"settled_year": settled, "columns": columns, "rows": rows,
           "lead": lead if agrees else None,
           "how_to_read": _how_to_read(left is not None, settled is not None,
                                       any(r.get("saving_y1") for r in rows))}
    if raw is not None:
        from .answer_tables import assumptions, losing_line, method_line, with_changes
        break_evens = with_changes(raw, break_evens)
        out["numbers"] = assumptions(spec, raw, break_evens)
        dearest = order[-1] if not rows[-1]["within_band"] else None
        losing = losing_line(spec, raw, out["numbers"], break_evens, dearest,
                             names.get(dearest, ""))
        if losing is not None:
            out["losing_line"] = losing
            # the dearest plan's farther wins are the losing line's to say
            out["numbers"] = assumptions(spec, raw, break_evens, dearest)
        out["method_line"] = method_line(spec, det)
        _first_home_cell(raw, out["numbers"], totals, band, names)
    from .series import fhsa_line
    if "wait" in totals:
        from .series import down_line, squeeze_line, twenty_down_line, wait_down_line
        down = wait_down_line(spec, det, futures, monthly=left is not None)
        if down is not None:
            out["wait_down_line"] = down
        line = twenty_down_line(spec, det, futures)
        if line is not None:
            # after the lead, never a row (the owner's 12-07 card)
            out["twenty_down_line"] = line
        both = down_line(down, line)
        if both is not None:
            out["down_line"] = both          # judge11 C4: the causes quote this one
        # judge round 9, item 6: the tightest saving year the table's
        # columns miss, when buying now leaves more that year
        squeeze = squeeze_line(spec, det, [1] + ([settled] if settled is not None else []))
        if squeeze is not None:
            out["squeeze_line"] = squeeze
    # judge round 9, item 5: the FHSA rollover in words
    rollover = fhsa_line(spec)
    if rollover is not None:
        out["fhsa_line"] = rollover
    return out
