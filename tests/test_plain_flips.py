"""What would change the answer: the steps a break-even finds beside a wait,
each checked against runs of its own, and a sweep's flip in its two-plan
sentence ("If condo prices grow 4.00% a year rather than …, buying after year
3 beats renting, still too close to call."). A break-even's own plain line
(judge round 7) is gone (trial 15 A K3): the table's cells say its steps."""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.break_even import load_at
from hde.deterministic import compute_deterministic
from hde.models import compute_verdict
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _d_shape():
    """Trial D's shape: at home two more years, a condo after three, growth
    typed flat after inflation and the renewal ladder at today's rate."""
    raw = _raw("examples/living_with_family.yaml")
    raw["wait"]["years"] = 3
    raw["condo"].update(monthly_fee=400, mortgage_renewal_years=5,
                        mortgage_renewal_rates=raw["condo"]["mortgage_rate"],
                        value_growth_rate=raw["economic"]["inflation_rate"])
    raw["sources"].update({"condo.mortgage_renewal_years": "assistant",
                           "condo.mortgage_renewal_rates": "assistant",
                           "condo.value_growth_rate": "assistant"})
    return raw


def _changes(raw, key):
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, break_evens=[key])
    return doc["break_evens"][0]["cheapest_changes"]


def test_without_a_wait_the_flow_falls_back_to_the_pairs_own_sentence():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=["house.value_growth_rate"])
    (entry,) = doc["break_evens"]
    assert "cheapest_changes" not in entry and entry["break_evens"][0]["sentence"]
    # the friend's voice (2026-12-09): the table's row says the pair's flip,
    # read with the same solver (tests/test_friend_voice.py)
    (row,) = [r for r in doc["ranking"]["numbers"] if "house.value_growth_rate" in r["keys"]]
    assert row["if_different"]


@pytest.mark.parametrize("key, figure", [("rent.monthly_rent", r"\$\d{1,2},\d{3} a month"),
                                         ("house.mortgage_rate", r"\d\.\d\d%")])
def test_the_affordability_clause_prints_figures_as_the_sentence_does(key, figure):
    """rev-r9 L4: beside the wait, "below $2,280" in the sentence and
    "below 2,280" in its affordability clause; each point carries the
    sentence's "$" and form. Since trial 15 A K3 the sentence is the lead's,
    and each point is a clause it says, word for word."""
    run = __import__("hde.run", fromlist=["run_pipeline"]).run_pipeline(
        _raw("examples/wait_then_buy_tight.yaml"), today=TODAY, monte_carlo=False,
        break_evens=[key])
    (line,) = [l for l in run.read_back if l.startswith(f"break-even {key}: ")]
    said, clause = line.split("; affordability ", 1)
    points = re.findall(r"(?:^| · )((?:below|above) [^:]+):", clause)
    assert points, clause
    assert all(re.fullmatch(f"(?:below|above) {figure}", p) for p in points), points
    assert all(f"; {p}: " in said for p in points), (points, said)


def test_an_omitted_key_names_the_value_it_inherits():
    """rev-r9 L5: "at this run's value" and "(the engine's default)" named
    no figure; an omitted key says the value the run uses and where it comes
    from: the anchored default (composed with inflation in a nominal run),
    or the option's rate a wait or a renewal inherits."""
    raw = _raw("examples/living_with_family.yaml")
    raw["wait"]["years"] = 3
    raw["condo"]["monthly_fee"] = 400
    assert "value_growth_rate" not in raw["condo"]
    changes = _changes(raw, "condo.value_growth_rate")
    # in the lead's words (trial 15 A K3), the whence still beside the figure
    assert ("at this run's 2.10% a year (the engine's default, just inflation): "
            in changes["sentence"]), changes["sentence"]
    raw = _raw("examples/wait_then_buy_tight.yaml")
    assert "mortgage_rate" not in raw["wait"]
    changes = _changes(raw, "wait.mortgage_rate")
    rate = raw["house"]["mortgage_rate"]
    assert f"at this run's {rate:.2%} (the house's rate): " in changes["sentence"]


def test_what_each_omitted_key_inherits():
    from hde.sweep import inherited_value
    raw = _raw("examples/wait_then_buy_tight.yaml")
    rate = raw["house"]["mortgage_rate"]
    assert inherited_value(raw, "house.mortgage_renewal_rates") == (rate, "the house's rate")
    assert inherited_value(raw, "wait.mortgage_rate") == (rate, "the house's rate")
    assert inherited_value(raw, "house.value_growth_rate") is None          # stated
    raw["economic"] = {"mode": "real"}
    raw["rates"] = "real"
    raw["house"].pop("value_growth_rate")
    value, whence = inherited_value(raw, "house.value_growth_rate")
    from hde.anchors import ANCHORS
    assert (value, whence) == (ANCHORS["house.value_growth_rate"].value, "the engine's default")


# --- a sweep's flips, in the same two-plan form (the lead, after rev-r9 L2) ---------------

def _sweep(raw, spec):
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, sweeps=[spec])
    return doc["sweeps"][0]


@pytest.mark.parametrize("points, changes", [("0.01,0.03,0.05", 2), ("0.03,0.04", 1)])
def test_a_sweep_says_each_change_of_the_short_version_in_its_words(points, changes):
    """The sweep's flip said "buying after year 3 beats renting, still too
    close to call" beside a table that says "about even" (trial 15 A K3): each
    change of the short version between two points now says what the short
    version says at the far point, read off that point's own run."""
    raw = _d_shape()
    sweep = _sweep(raw, f"condo.value_growth_rate={points}")
    assert len(sweep["lead_changes"]) == changes
    for change in sweep["lead_changes"]:
        head = (f"If condo prices grow {change['to_value']:.2%} a year rather than "
                f"{change['from_value']:.2%} (assumed 2.10%, just inflation): ")
        assert change["plain"].startswith(head), change["plain"]
        words = change["plain"][len(head):-1]
        point = copy.deepcopy(raw)
        point["condo"]["value_growth_rate"] = change["to_value"]
        lead = run_document(point, today=TODAY, monte_carlo=False)["ranking"]["lead"]
        assert lead.lower().startswith(words.lower()), (words, lead)


def test_a_sweep_change_names_a_dollar_figure_with_its_unit():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    (change,) = _sweep(raw, "rent.monthly_rent=1800,2550")["lead_changes"]
    assert change["plain"] == ("If rent is $2,550 a month rather than $1,800 (you said $2,550): "
                               "buying now and saving then buying come out about even."), change


# --- rev-r10 B1 + judge8 J3: every crossing, the cheapest's and the band's ---------------
#
# A side's call was read at one point past its flip and said of the whole
# half-line: "above 5.27% renting clearly beats buying now" though rent leads
# by 0.48%-3.30% at 5.3%-5.5%, and "slower than 2.39% ... still too close to
# call" though it is clear at 1.5%. Each clause now claims only what holds to
# the next crossing, a tie turning clear (both ways) among them; each is
# checked here on a grid of its own, denser than and apart from the solver's.

def _state_at(raw, key, value):
    from hde.break_even import INT_KEYS
    spec = load_at(raw, key, int(round(value)) if key in INT_KEYS else value)
    det = compute_deterministic(spec)
    v = compute_verdict(det, None, years=spec.simulation.years,
                        discount_rate=spec.simulation.discount_rate, single_path=True)
    return v.best, v.decisive, v.runner_up, det.wait_central.record.purchase_year


def _segments(changes):
    """The run's own stretch and every step on each side, lowest first."""
    steps = changes["steps"]
    return [*reversed(steps["below"]), steps["holds"], *steps["above"]]


def _home_shape():
    raw = _raw("examples/living_with_family.yaml")
    raw["wait"]["years"] = 3
    raw["condo"]["monthly_fee"] = 400
    return raw


def _real_all_cash():
    """rev-r10's real-mode case: an all-cash condo bought after saving, the
    price growth omitted, typed rates read as quoted in a real run."""
    raw = _raw("examples/living_with_family.yaml")
    raw.pop("sources")
    raw["economic"] = {"mode": "real"}
    condo = raw["condo"]
    for k in ("cash_available", "mortgage_rate", "mortgage_term_years", "mortgage_insurance"):
        condo.pop(k)
    condo.update(initial_value=250_000, all_cash=True)
    for line in condo["other_recurring_costs"]:
        line["escalation_rate"] = 0.0
    raw["rent"].update(rent_escalation_rate=0.01, invested_down_payment=200_000)
    raw["tax"] = {"renter_capital": {"tfsa": 200_000}}
    return raw


CASES = [
    ("tight", "house.value_growth_rate"),     # rev-r10: tie said where it is clear
    ("tight", "house.mortgage_rate"),         # rev-r10: clear said where it is a tie
    ("tight", "wait.mortgage_rate"),
    ("home", "condo.value_growth_rate"),
    ("home", "condo.mortgage_rate"),
    ("home", "rent.reset_to_monthly_rent"),
    ("d", "condo.value_growth_rate"),
    ("d", "condo.mortgage_rate"),
    ("d", "condo.mortgage_renewal_rates"),    # J3: renting holds, the band moves
    ("tight", "wait.years=1:8"),              # a whole-number key
    ("real", "condo.value_growth_rate"),      # rev-r10 S2: the wait's year moves inside
]
SHAPES = {"tight": lambda: _raw("examples/wait_then_buy_tight.yaml"),
          "home": _home_shape, "d": _d_shape, "real": _real_all_cash}


@pytest.mark.parametrize("shape, key", CASES)
def test_every_claimed_stretch_holds_on_a_grid_of_its_own(shape, key):
    import math
    raw = SHAPES[shape]()
    changes = _changes(raw, key)
    key = key.split("=")[0]
    segments = _segments(changes)
    lo, hi = changes["searched"]
    # they tile the bracket, end to end, each next to the one before
    assert segments[0]["interval"][0] == lo and segments[-1]["interval"][1] == hi
    from hde.break_even import INT_KEYS
    for a, b in zip(segments, segments[1:]):
        assert b["interval"][0] == (a["interval"][1] + 1 if key in INT_KEYS
                                    else math.nextafter(a["interval"][1], math.inf))
        # a crossing changes the cheapest, the call, or the year a wait it
        # names buys; never none of them
        assert ((a["best"], a["decisive"], a.get("purchase_year"))
                != (b["best"], b["decisive"], b.get("purchase_year")))
    # every point of a grid the solver never saw reads as its stretch claims
    n = 157
    for i in range(n + 1):
        x = lo + (hi - lo) * (i + 0.37) / (n + 1)
        x = round(x) if key in INT_KEYS else x
        (seg,) = [s for s in segments if s["interval"][0] <= x <= s["interval"][1]]
        best, decisive, runner, year = _state_at(raw, key, x)
        assert (best, decisive) == (seg["best"], seg["decisive"]), (x, seg)
        if seg.get("runner_up") is not None:
            assert runner == seg["runner_up"], (x, seg)
        # the wait a clause names buys in the year it is named by, throughout
        if "wait" in (seg["best"], seg.get("runner_up")):
            assert year == seg["purchase_year"], (x, seg)
    # and both ends and the middle of each, as rev-r10's rerun reads them
    for seg in segments:
        x0, x1 = seg["interval"]
        for x in (x0, 0.5 * (x0 + x1), x1):
            assert _state_at(raw, key, x)[:2] == (seg["best"], seg["decisive"]), (x, seg)


def test_tight_growth_says_the_tie_then_where_renting_turns_clear():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    changes = _changes(raw, "house.value_growth_rate")
    below = changes["steps"]["below"]
    assert below[0]["best"] == "rent" and below[0]["decisive"] is False
    assert below[-1]["best"] == "rent" and below[-1]["decisive"] is True
    assert _state_at(raw, "house.value_growth_rate", 0.015)[:2] == ("rent", True)
    # the base's own call moves too: buying now turns clear above it (J3)
    assert changes["steps"]["above"][0]["best"] == "house"
    assert changes["steps"]["above"][0]["decisive"] is True


def test_tight_rate_says_renting_leads_inside_the_band_before_it_is_clear():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    changes = _changes(raw, "house.mortgage_rate")
    above = changes["steps"]["above"]
    renting = [s for s in above if s["best"] == "rent"]
    assert renting[0]["decisive"] is False and renting[-1]["decisive"] is True
    assert _state_at(raw, "house.mortgage_rate", 0.054)[:2] == ("rent", False)


def test_a_band_change_alone_is_a_flip():
    """J3: renting stays cheapest across the renewal bracket, and turns from
    a tie to clear inside it; the old line said only "renting stays
    cheapest"."""
    changes = _changes(_d_shape(), "condo.mortgage_renewal_rates")
    (step,) = changes["steps"]["below"]
    assert step["best"] == "rent" and step["decisive"] is False
    assert changes["steps"]["holds"]["best"] == "rent"
    assert changes["steps"]["holds"]["decisive"] is True


def _d_regions():
    from hde.break_even import deterministic_boundaries
    raw = _d_shape()
    key = "condo.value_growth_rate"
    found = deterministic_boundaries(raw, key, -0.02, 0.05,
                                     options=["condo", "rent", "wait"])
    return raw, key, found["regions"]


def test_two_changes_of_the_call_inside_one_region_are_both_found():
    """A region fixes the plans' order, not the call: the gap to the
    runner-up need not be monotone, so the call is read inside it, not only
    at its ends. One region over the wait's whole lead (tie, clear, tie)."""
    from hde.break_even import verdict_steps
    raw, key, regions = _d_regions()
    waits = [r for r in regions if r["best"] == "wait"]
    one = [{**waits[0], "to": waits[-1]["to"]}]
    steps = verdict_steps(raw, key, one, 0.033, ("wait", False))
    assert steps["holds"]["decisive"] is False
    assert [s["decisive"] for s in steps["above"]] == [True, False]


def test_a_region_whose_cheapest_moves_inside_it_is_refused():
    from hde.break_even import verdict_steps
    raw, key, regions = _d_regions()
    rent, wait = (next(r for r in regions if r["best"] == b) for b in ("rent", "wait"))
    assert verdict_steps(raw, key, [{**rent, "to": wait["to"]}], 0.02, ("rent", False)) is None


def test_with_no_value_on_the_axis_the_runs_own_stretch_must_be_one():
    """A typed ladder or a path is no point of the axis: the stretch whose
    cheapest and call are the run's own is home, and only when there is one."""
    from hde.break_even import verdict_steps
    raw, key, regions = _d_regions()
    assert verdict_steps(raw, key, regions, None, ("wait", False)) is None   # two such
    steps = verdict_steps(raw, key, regions, None, ("rent", False))
    assert steps["holds"]["best"] == "rent" and steps["holds"]["decisive"] is False


def test_real_mode_names_the_default_the_quoted_axis_runs_at():
    """rev-r10 S2: in a real run reading typed rates as quoted the axis is
    quoted, so the omitted growth's 0% real is 2.10% on it; it printed
    "(0.00%, the engine's default)" beside quoted thresholds, and the plans
    were named in a run at 0.00% quoted (after year 2) where the table's run
    buys after year 3."""
    from hde.sweep import inherited_value
    raw = _real_all_cash()
    assert inherited_value(raw, "condo.value_growth_rate") == (
        pytest.approx(0.021), "the engine's default, just inflation")
    changes = _changes(raw, "condo.value_growth_rate")
    assert ("at this run's 2.10% a year (the engine's default, just inflation): "
            in changes["sentence"]), changes["sentence"]
    holds = changes["steps"]["holds"]
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert holds["best"] == "wait" and holds["purchase_year"] == 3
    assert doc["ranking"]["rows"][0]["label"] == "Saving then buying"   # 2026-12-09


# --- rev-r10 L2, judge8 item 6: one rate form in the answer's lines --------------

def test_quoted_is_said_on_a_mortgage_rate_only():
    """Judge round 9, item 5 (replacing rev-r10 L2): "quoted" ran eleven
    times in an answer, on growth too ("2.10% quoted, just inflation"). A
    sweep's flip says it on a contract rate only, as a lender quotes it; a
    growth rate is said bare, as a person says it."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    changes = _sweep(raw, "house.value_growth_rate=0.01,0.031")["lead_changes"]
    assert changes and all("(assumed 3.10%)" in c["plain"] and "quoted" not in c["plain"]
                           for c in changes), changes
    rates = _sweep(raw, "house.mortgage_rate=0.03,0.07")["lead_changes"]
    assert rates and all(re.search(r"\d% quoted", c["plain"]) for c in rates), rates


def test_the_keys_beside_them_keep_their_own_words():
    """The other side of L3: buying now's rate and the monthly rent keep
    their words (a rename keyed on the leaf would take them too)."""
    from hde.sweep import _plain_key
    # rev-r13 2: " a month" rides the figures ("anywhere from $75 to $1,200 a month")
    assert _plain_key("rent.monthly_rent") == "the rent"
    assert _plain_key("house.mortgage_rate") == "the house's mortgage rate"
    # the line with no step names the key by these words too
    assert _plain_key("wait.mortgage_rate") == "the rate when buying later"
    assert _plain_key("rent.reset_to_monthly_rent") == "the apartment rent"


# --- judge round 8, item 4: a sweep flip's plain line in the text read-back ---------------

def test_a_sweep_carries_its_plain_lines_once():
    """A sweep's flip had its two-plan line under `sentence`, where the
    break-even keeps the technical one; an answer read the sweep as having no
    plain line and reworded it. The line is `plain`, one per change of the
    short version (`lead_changes`, trial 15 A K3), and a flip carries none."""
    sweep = _sweep(_raw("examples/wait_then_buy_tight.yaml"), "rent.monthly_rent=1800,2550")
    (flip,) = sweep["flips"]
    assert "plain" not in flip and "sentence" not in flip
    (change,) = sweep["lead_changes"]
    assert change["plain"].startswith("If rent is ")


def test_the_text_read_back_carries_a_sweeps_plain_lines():
    """C copied the technical sentence because `plain` was in the JSON only:
    the read-back carries each of a sweep's plain lines; a break-even has
    none (trial 15 A K3: its cells say the search)."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    rate = raw["house"]["mortgage_rate"]
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=[rate])
    raw["sources"].update({"house.mortgage_renewal_rates": "assistant",   # judge11 C3, rev-r17 S2:
                           "house.mortgage_renewal_years": "assistant"})  # a typed figure is listed
    is_error, text = work.compare(copy.deepcopy(raw), today=TODAY,
                                  break_evens=["house.value_growth_rate"],
                                  sweeps=["house.mortgage_renewal_rates=0.035,0.055,0.075"])
    assert not is_error, text
    import json
    doc = json.loads(text[text.index("\n{") + 1:])
    lines = text.splitlines()
    assert not any(line.startswith("break-even ") and " plain: " in line for line in lines)
    changes = doc["sweeps"][0]["lead_changes"]
    assert changes and all(f"sweep house.mortgage_renewal_rates plain: {c['plain']}" in lines
                           for c in changes)


def test_the_text_block_prints_a_sweeps_plain_lines():
    from hde.break_even import format_break_even
    from hde.sweep import format_sweep
    raw = _raw("examples/wait_then_buy_tight.yaml")
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                       break_evens=["house.value_growth_rate"],
                       sweeps=["rent.monthly_rent=1800,2550"])
    assert "plain: " not in format_break_even(doc["break_evens"][0])
    (change,) = doc["sweeps"][0]["lead_changes"]
    assert f"sweep rent.monthly_rent plain: {change['plain']}" in format_sweep(doc["sweeps"][0])


