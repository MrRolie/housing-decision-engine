"""
The answer's two charts, as data: what each draws, read off a run's `series`
block and nothing else (cold trials 2026-12-07: a chart typed out as fenced
number lists is no chart). The skill's runner draws them with matplotlib;
this module imports no plotting library, so the engine runs without one.

    chart_specs(series, buy_now, names=None) -> [{"name", "title", "ylabel", "x", "lines": [...]}, ...]

Each line is `{"label", "color", "dashed", "step", "width", "x", "y"}` (label None: no legend entry;
a dashed line drawn over another is thinner, so the one beneath shows on both sides of it). "money-left" is
the money left each month after housing, per option, each named in the
legend as the table names it (judge11 C4); renting's and buying later's lines
are drawn after the saving through the saving years, as the table's cells
read (judge10 T6); every line is drawn as steps, so buying later's drop lands
in the purchase year. Renting is drawn solid under the others; where buying
later's line covers it, a dashed stretch of renting over just those years is
drawn on top (no legend entry of its own). What a line needs said (the
years at home, the saving years, the dashed years, the years a line meets
buying now's) is the chart's `caption`, drawn under the legend.
"savings" is the savings pile against what buying needs, with a `note` naming
the purchase. A block the series does not carry draws no chart.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .money import money

# Okabe-Ito, as the story plots colour the options; the wait takes the fourth.
# A line's width, and a dashed line's drawn over another (judge round 8,
# item 8: at the full width the after-saving line hid buying now's).
WIDTH, OVER = 2.0, 1.0
COLORS = {"rent": "#0072B2", "condo": "#009E73", "house": "#D55E00", "wait": "#CC79A7",
          "need": "#555555"}


def _years_in_common(a: List[float], b: List[float]) -> int:
    """How many leading years two lines meet, a dollar apart at most."""
    n = 0
    while n < min(len(a), len(b)) and abs(a[n] - b[n]) <= 1:
        n += 1
    return n


def _renting(block: Dict[str, Any], names: Dict[str, str],
             caption: List[str]) -> List[Dict[str, Any]]:
    """Renting's line (judge round 7, J11), solid; and where buying later's
    line covers it, a dashed stretch over just those years (rev-r9 L6),
    drawn on top with no legend entry, the years said in the caption."""
    shared = _years_in_common(block["rent"], block["wait"]) if "wait" in block else 0
    lines = [{"label": names["rent"], "color": COLORS["rent"], "dashed": False, "step": True,
              "width": WIDTH, "x": list(block["years"]), "y": list(block["rent"])}]
    if shared:
        years = "year 1" if shared == 1 else f"years 1–{shared}"
        caption.append(f"{names['rent']} is dashed in {years}, where it is the same as "
                       f"{names['wait'].lower()}.")
        lines.append({"label": None, "color": COLORS["rent"], "dashed": True, "step": True,
                      "width": OVER, "x": list(block["years"][:shared]),
                      "y": list(block["rent"][:shared])})
    return lines


def _money_left(series: Dict[str, Any], buy_now: Optional[str], names: Dict[str, str],
                at_home_until: Optional[int] = None) -> Optional[Dict[str, Any]]:
    block = series.get("money_left")
    if not block:
        return None
    years = block["years"]
    lines: List[Dict[str, Any]] = []
    # judge11 C4 (f): the legend names each path as the table does; what a
    # line needs said goes in the caption
    caption: List[str] = []
    if at_home_until and "rent" in block:
        # judge round 7, J11: the years at home named
        caption.append(f"{names['rent']}: at home to year {at_home_until}, then renting.")

    # Every line steps (round-3 judge, 2026-12-07): with buying later alone
    # stepped, it zigzagged along renting's slope through the renting years.
    def add(label, color, y, x=years, dashed=False, step=True):
        lines.append({"label": label, "color": color, "dashed": dashed, "step": step,
                      "width": OVER if dashed else WIDTH, "x": list(x), "y": list(y)})

    # judge10 T6: the saving paths drawn after the saving, as the table's
    # cells read (keep renting saves what buying later saves, judge round 8
    # item 8); this replaced a dashed after-saving line drawn beside solid
    # lines before it
    if series.get("wait_build") and "of_which_saving" in block and any(block["of_which_saving"]):
        last = max(i for i, s in enumerate(block["of_which_saving"]) if s) + 1
        saved = 'year 1' if last == 1 else f'years 1–{last}'
        drawn = [names[o] for o in ("rent", "wait") if o in block]
        drawn = [drawn[0], *(d.lower() for d in drawn[1:])]
        caption.append(f"{' and '.join(drawn)} {'are' if len(drawn) > 1 else 'is'} drawn "
                       f"after the saving, in {saved}.")
        block = dict(block, **{name: [v - s for v, s in zip(block[name], block["of_which_saving"])]
                               for name in ("rent", "wait") if name in block})
    renting = _renting(block, names, caption) if "rent" in block else []
    lines.extend(renting[:1])
    if "buy_now" in block:
        add(names["buy_now"], COLORS.get(buy_now or "", COLORS["house"]), block["buy_now"])
    if "wait" in block:
        add(names["wait"], COLORS["wait"], block["wait"])
    lines.extend(renting[1:])
    if "buy_now" in block:
        # Round-2 trials 2026-12-07: under a cost_gap saving the renting
        # years leave exactly buying now's room, and a line lay on it unseen;
        # the caption names the years it does (judge10 T6)
        for line in lines:
            if not line["label"] or line["label"] == names["buy_now"]:
                continue
            n = _years_in_common(line["y"], block["buy_now"])
            if not n:
                continue
            when = "" if n == len(line["y"]) else f" in {'year 1' if n == 1 else f'years 1–{n}'}"
            caption.append(f"{line['label']} is the same as {names['buy_now'].lower()}{when}.")
    spec = {"name": "money-left", "title": "Money left each month after housing",
            "ylabel": block["units"], "x": years, "lines": lines}
    if caption:
        spec["caption"] = " ".join(caption)
    return spec


def _savings(series: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    build = series.get("wait_build")
    if not build:
        return None
    years = build["years"]
    lines = [{"label": "Savings", "color": COLORS["wait"], "dashed": False, "step": False,
              "width": WIDTH, "x": list(years), "y": list(build["pile"])},
             {"label": "What buying needs", "color": COLORS["need"], "dashed": False,
              "step": False, "width": WIDTH, "x": list(years)[:len(build["target"])],
              "y": list(build["target"])},
             {"label": "20% down + closing", "color": COLORS["need"], "dashed": True,
              "step": False, "width": WIDTH, "x": list(years), "y": list(build["twenty_target"])}]
    spec = {"name": "savings", "title": "Savings against what buying needs",
            "ylabel": build["units"], "x": years, "lines": lines}
    purchase = build.get("purchase")
    if purchase:
        spec["note"] = (f"buys at year {purchase['year']} with "
                        f"{100 * purchase['down_share']:.2f}% down; "
                        f"{money(purchase['stays_invested'], None)} stays invested")
    return spec


# each path as a one-kind run's table names it, with no move-out year
NAMES = {"rent": "Renting", "buy_now": "Buying now", "wait": "Saving then buying"}


def chart_specs(series: Optional[Dict[str, Any]], buy_now: Optional[str],
                names: Optional[Dict[str, str]] = None,
                at_home_until: Optional[int] = None) -> List[Dict[str, Any]]:
    """The charts `series` can draw, in the answer's order; `names` is each
    path as the table's first column names it (`ranking.plan_label`), keyed
    `rent`, `buy_now` and `wait` (`NAMES` when not given); `at_home_until`
    is the last year at home (`rent.move_out_year`), None for none."""
    if not series:
        return []
    names = {**NAMES, **({"rent": "Moving out later and renting"} if at_home_until else {}),
             **(names or {})}
    return [spec for spec in (_money_left(series, buy_now, names, at_home_until),
                              _savings(series)) if spec]
