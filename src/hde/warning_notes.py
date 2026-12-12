"""
Which answer section already states each warning's figure (cold trials
2026-12-07: warnings and guesses took half of every casual answer, most of it
repeating the stretch or the guesses).

`warning_notes(doc, buy_now)` reads a finished `--json` document and returns
one note per warning, in the warnings' own order:

    {"covered_by": "numbers" | "causes" | "none"}

A warning is covered only when the part of the answer its tag names carries
the warning's own figure in THIS document (the friend's voice, 2026-12-09):
`causes` for buy-now's stretch at the warning's peak (or at the lender's
qualifying rate, for a stress-test line), the lender test and buy-now's
mortgage insurance, which "Why buying now costs more" states; `numbers` for a
warning whose figures the table of numbers (`ranking.numbers`) states:
the price growth it rests on, or input keys the assistant typed, each with a
row. Anything else is "none", and the answer restates the warning itself,
from its text: the warning is the one home of its wording (a plain-line
rewording here was cut after its first review found four false or misleading
lines).

A tag names the part whose figure covers the warning, not a promise that the
answer said it: the flow counts a tagged warning as covered only once the
answer stated it, and lists every other.

The notes ride the document only beside the series (a wait or a take-home),
so no document without them moves.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .unpriced import share_beside

Cover = Callable[["re.Match[str]", Dict[str, Any], Optional[str]], str]


def _stretch_block(doc: Dict[str, Any], option: str, buy_now: Optional[str]) -> Optional[dict]:
    stretch = (doc.get("series") or {}).get("stretch") or {}
    if option == "wait":
        return stretch.get("wait")
    if option == "rent":
        return stretch.get("renting")
    if option == buy_now:
        return stretch.get("buy_now")
    return None


def _breach(m, doc, buy_now):
    """The friend's voice (2026-12-09): only buy-now's stretch is said, in
    "Why buying now costs more"; the others are warnings of their own."""
    option, peak = m.group(1), m.group(2)
    if option != buy_now:
        return "none"
    block = _stretch_block(doc, option, buy_now)
    share = block.get("housing_share") if block else None
    if share is None:
        return "none"
    # as the warning prints a peak beside its line (rev-r9 L7)
    shown = share_beside(share, block["threshold"]) if "threshold" in block else f"{100 * share:.1f}"
    return "causes" if f"{shown}%" == peak else "none"


def _stress(m, doc, buy_now):
    """Buy-now's qualifying-rate line is covered when its stretch block
    carries the line's own figure (`stress_share`), which "Why buying now
    costs more" states (the friend's voice, 2026-12-09)."""
    option, figure = m.group(1), m.group(2)
    if option != buy_now:
        return "none"
    block = _stretch_block(doc, option, buy_now)
    share = block.get("stress_share") if block else None
    if share is None or f"{100 * share:.1f}%" != figure:
        return "none"
    # rev-r15 S2: the line's direction ("toward buying") reaches the person
    # only where the lender sentence says leaving the test out flatters
    # buy-now; with every share under the line it says no direction
    label = next((r["label"] for r in ((doc.get("ranking") or {}).get("rows") or [])
                  if r.get("option") == buy_now), None)
    flatters = [w.split("which flatters", 1)[1] for w in doc.get("warnings") or []
                if w.startswith("lender test:") and "which flatters" in w]
    said = label is not None and any(f"{label[0].lower()}{label[1:]}" in f for f in flatters)
    return "causes" if said else "none"


def _lender(m, doc, buy_now):
    """The one lender-test sentence (judge round 7, J8): the causes part
    says it, so it is covered wherever the stretch block is."""
    return "causes" if (doc.get("series") or {}).get("stretch") else "none"


def _insured(m, doc, buy_now):
    """Buy-now's mortgage insurance is said in "Why buying now costs more"."""
    return "causes" if m.group(1) == buy_now else "none"


def _rows(doc: Dict[str, Any]) -> set:
    """The keys the answer's table of numbers states (`ranking.numbers`)."""
    return {k for row in ((doc.get("ranking") or {}).get("numbers") or [])
            for k in row.get("keys") or []}


def _flip(m, doc, buy_now):
    """Covered only when this call's sweep or break-even on the warning's key
    prints the warning's own figure: its base value, as the warning shows it.
    An omitted (defaulted) key has no base value, so its warning is never
    covered (review 2026-12-07)."""
    key, label = m.group(1), m.group(2)
    # the friend's voice (2026-12-09): covered when the table of numbers'
    # growth row prints the warning's own figure
    for row in (doc.get("ranking") or {}).get("numbers") or []:
        if key not in (row.get("keys") or []):
            continue
        sign = -1 if row["figure"].startswith("fall") else 1
        # "stay flat", and zero real growth in words, are a figure of 0
        from .answer_tables import ZERO_REAL
        figures = re.findall(r"([\d.]+)%", row["figure"]) or (
            ["0"] if row["figure"] in ("stay flat", ZERO_REAL) else [])
        # each figure the label prints, read at its own decimals ("2.1%" and,
        # since one formatter prints both, "2.10%": trial 15 A)
        said = re.findall(r"(?<![\d.-])(-?\d+(?:\.(\d+))?)%", label)
        for figure in figures:
            if any(abs(float(n) - round(sign * float(figure), len(d))) < 1e-9 for n, d in said):
                return "numbers"
    return "none"


def _assistant_typed(doc: Dict[str, Any], key: str) -> bool:
    sources = (doc.get("assumptions") or {}).get("sources") or {}
    return any(entry.get("key") == key for entry in sources.get("assistant") or [])


def guessed(keys: Sequence[str], doc: Dict[str, Any]) -> str:
    """The one rule for "guessed" (rev-r3, 2026-12-07, after three rounds of
    per-warning heuristics each tagged a warning whose figure was the user's):
    a warning is the assistant's guess iff it declares the input keys behind
    the figures it prints and the assistant typed every one. A warning that
    declares none is never guessed."""
    held = _rows(doc)
    return ("numbers" if keys and all(_assistant_typed(doc, key) and key in held for key in keys)
            else "none")


def _named_inputs(m, doc, buy_now):
    """The best-guess warning prints each input it names: `key=value`."""
    return re.findall(r"(?:: |, )([a-z_]+(?:\.[a-z_0-9]+)+)=", m.string[m.end() - 1:])


def _ladder(m, doc, buy_now):
    """The first renewal rate repeats today's: the ladder's own figure."""
    return [f"{m.group(1)}.mortgage_renewal_rates"]


def _renewal_years(doc: Dict[str, Any], option: Optional[str]) -> Optional[int]:
    for entry in (doc.get("assumptions") or {}).get("mortgage_renewals") or []:
        if entry.get("option") == option:
            return entry.get("renewal_years")
    return None


def _rates_in_force(m, doc, buy_now):
    """The wait's loan opens at the rate the bought option's path holds in
    each year the warning names: the earliest loan's, and the central
    purchase's (`the rate in force in year Y`) when it names one. Inside the
    first term that rate is `mortgage_rate`; past the first renewal, the
    ladder's."""
    if buy_now is None:
        return []
    years = [int(m.group(1))] + [int(y) for y in
                                 re.findall(r"the rate in force in year (\d+)", m.string)]
    renewal = _renewal_years(doc, buy_now)
    keys = []
    for year in years:
        key = ("mortgage_renewal_rates" if renewal is not None and year > renewal
               else "mortgage_rate")
        if f"{buy_now}.{key}" not in keys:
            keys.append(f"{buy_now}.{key}")
    return keys


def _tfsa_share(m, doc, buy_now):
    """The TFSA room warning prints the TFSA share alone."""
    return ["tax.renter_capital.tfsa"]


def _declares(keys_of: Callable[..., List[str]]) -> Cover:
    return lambda m, doc, buy_now: guessed(keys_of(m, doc, buy_now), doc)


_OPT = r"(condo|house|rent|wait)"
_PCT = r"(-?[\d.]+%)"

KINDS: List[Tuple[str, "re.Pattern[str]", Cover]] = [
    ("breach", re.compile(rf"^affordability: {_OPT} housing cost exceeds -?[\d.]+% of income in "
                          rf"years \[[\d, ]*\] \(max {_PCT}\)"), _breach),
    ("no_growth", re.compile(r"^((?:condo|house)\.value_growth_rate)=(.+?) — no appreciation "
                             r"modelled"), _flip),
    ("best_guess", re.compile(r"^decisiveness rests on uncertainty inputs (the user did not "
                              r"state|[^:]*):"), _declares(_named_inputs)),
    ("renewal_same", re.compile(r"^(condo|house)\.mortgage_renewal_rates opens at -?[\d.]+% (?:quoted|effective), the "
                                r"same figure as mortgage_rate"), _declares(_ladder)),
    ("today_rate", re.compile(r"^wait: the earliest loan, in year (\d+), opens at today's quote"),
     _declares(_rates_in_force)),
    ("insured", re.compile(r"^(condo|house): down payment [\d.]+% of price is under the 20% "
                           r"mortgage-insurance line"), _insured),
    ("stress", re.compile(rf"^{_OPT}: unpriced — at the minimum qualifying rate .*?housing cost "
                          rf"runs {_PCT} of income"), _stress),
    ("lender", re.compile(r"^lender test: "), _lender),
    ("tfsa_room", re.compile(r"^tax\.renter_capital\.tfsa=\$[\d,]+ exceeds the cumulative TFSA "
                             r"room"), _declares(_tfsa_share)),
]


def note(text: str, doc: Dict[str, Any], buy_now: Optional[str]) -> Dict[str, str]:
    """One warning's note: the first kind whose pattern matches decides; any
    other warning is `none`."""
    for _, pattern, cover in KINDS:
        m = pattern.search(text)
        if m:
            return {"covered_by": cover(m, doc, buy_now)}
    return {"covered_by": "none"}


def warning_notes(doc: Dict[str, Any], buy_now: Optional[str]) -> List[Dict[str, str]]:
    """One note per warning of the document, in its order."""
    return [note(w, doc, buy_now) for w in doc.get("warnings") or []]
