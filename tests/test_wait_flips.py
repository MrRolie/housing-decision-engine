"""A flip point beside a wait is where the cheapest of EVERY option changes
(round-2 cold trials 2026-12-07). The threshold used to solve buying now
against waiting, and to name the cheapest option on each side of that pair's
crossing: one answer read "prices above 3.2% make buying now cheapest" where
buying now was already cheapest at 2.6% (renting leads below about 2.4%), and
called a renewal rate a flip where renting led on both sides of it. Now the
crossings of every pair are solved, the overall cheapest is read between
them, and each side of this run's own region names the nearest value where the
cheapest changes, and to which option, or that nothing changes up to the
bracket's end."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.break_even import read_back_block, solve_break_even, threshold_sentences
from hde.deterministic import compute_deterministic
from hde.run import run_document
from hde.sweep import _fmt_value, load_at

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 7)
TIGHT = "examples/wait_then_buy_tight.yaml"
COMFORTABLE = "examples/wait_then_buy_comfortable.yaml"
LADDER = {"mortgage_renewal_years": 5, "mortgage_renewal_rates": 0.045}
GROWTH = "house.value_growth_rate"


def _raw(rel, **house):
    raw = yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))
    raw["house"].update(copy.deepcopy(house))
    # rev-r17 S2: a typed figure that gets a row once listed is listed
    raw["sources"].update({f"house.{k}": raw["sources"].get(f"house.{k}", "assistant")
                           for k in house})
    return raw


def _verdict_at(raw, key, value):
    """The verdict a whole run prints at that value: the independent reading."""
    raw = copy.deepcopy(raw)
    block, leaf = key.split(".")
    raw[block][leaf] = value
    raw.setdefault("sources", {})[key] = "assistant"  # judge11 C3: a typed figure is listed
    return run_document(raw, today=TODAY, monte_carlo=False)["verdict"]


def _bisect(raw, key, a, b, lo, hi):
    """Where option a's and option b's totals meet, by plain bisection: an
    independent reading of the crossing the solver reports."""
    def gap(v):
        det = compute_deterministic(load_at(raw, key, v))
        return getattr(det, a).total_pv - getattr(det, b).total_pv
    g_lo = gap(lo)
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if (gap(mid) > 0) == (g_lo > 0):
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _pairwise(key, result, raw=None):
    """The ranked sentence's pairwise form (`cheapest_sentence`), which an
    `across` row and an unsettled search still print; a run beside a wait
    says the lead's words (`answer_tables.lead_sentence`, trial 15 A K3)."""
    from hde.break_even import cheapest_sentence
    from hde.sweep import rate_convention
    changes = result["cheapest_changes"]
    return cheapest_sentence(key, changes, result.get("base_value"),
                             rate_convention(raw) if raw is not None else None, raw)


def _side(result, direction):
    return next(s for s in result["cheapest_changes"]["sides"] if s["direction"] == direction)


def test_the_growth_flip_is_where_renting_and_buying_now_meet_not_the_pair():
    """The tight household (buying now cheapest at its 3.1%): below about
    2.4% renting is cheapest (2.5% until the Québec first-time-buyer credit,
    judge round 6, took ~$5,700 off buying now). The buy-now/wait crossing
    near 2.1% lies inside renting's region and is no flip of the cheapest."""
    raw = _raw(TIGHT)
    result = solve_break_even(raw, GROWTH)
    changes = result["cheapest_changes"]
    assert changes["stated"] == "house"
    below = _side(result, "below")
    assert below["becomes"] == "rent"
    expected = _bisect(raw, GROWTH, "house", "rent", 0.02, 0.03)
    assert below["value"] == pytest.approx(expected, abs=1e-6)
    assert 0.023 < below["value"] < 0.025
    pair = _bisect(raw, GROWTH, "house", "wait", 0.015, 0.03)
    assert pair < below["value"] - 0.002               # the pair crosses deeper in rent's region
    assert "break_evens" not in result and result["options"] == ["house", "rent", "wait"]
    above = _side(result, "above")
    assert above["becomes"] is None                    # buying now holds to the bracket's end


def test_each_side_names_the_new_cheapest_with_its_margin_where_it_is_read():
    raw = _raw(TIGHT)
    result = solve_break_even(raw, GROWTH)
    below = _side(result, "below")
    verdict = _verdict_at(raw, GROWTH, below["at"])
    assert below["at"] < below["value"]
    assert (below["best"], below["runner_up"]) == (verdict["best"], verdict["runner_up"])
    assert below["margin_pv"] == pytest.approx(verdict["margin_pv"], rel=1e-9)
    sentence = _pairwise(GROWTH, result, raw)
    assert sentence.startswith("of the three plans ranked (house, rent and wait; the 20%-down plan is not ranked), house is cheapest at this run's 3.10% quoted; ")
    assert below["decisive"] is verdict["decisive"] is False
    assert (f"below {_fmt_value(GROWTH, below['value'])} quoted, rent is cheapest "
            f"(by ${below['margin_pv']:,.0f} over {below['runner_up']} at "
            f"{_fmt_value(GROWTH, below['at'])} quoted: too close to call)") in sentence
    assert "above, house stays cheapest to " in sentence
    # the pair's crossing is no longer said
    assert "cheaper than" not in sentence
    (said,) = threshold_sentences(GROWTH, result, result["tie_band_fraction"])
    assert any(said in line for line in read_back_block(result))


def test_the_margin_names_the_runner_up_read_there_even_a_third_option():
    """Review r2 (R2): past the flip, the verdict at the margin's point may rank
    a third option second, so the sentence names the runner-up that verdict
    read, never the run's own cheapest. No example variant searched (2
    households, several hundred rent, wait-year and key variants) reached one, so the sentence is
    read off a constructed side."""
    from hde.break_even import cheapest_sentence
    changes = {"stated": "house", "options": ["house", "rent", "wait"], "searched": [-0.05, 0.08],
               "sides": [{"direction": "below", "value": 0.0062, "becomes": "wait",
                          "then": [{"value": 0.0005, "becomes": "rent"}], "at": 0.0015,
                          "best": "wait",
                          "runner_up": "rent", "margin_pv": 1234.0, "decisive": False},
                         {"direction": "above", "becomes": None, "to": 0.08}],
               "ambiguous": False}
    sentence = cheapest_sentence(GROWTH, changes)
    assert (f"below {_fmt_value(GROWTH, 0.0062)}, wait is cheapest (by $1,234 over rent at "
            f"{_fmt_value(GROWTH, 0.0015)}: too close to call), then rent is cheapest below "
            f"{_fmt_value(GROWTH, 0.0005)}") in sentence
    assert "over house" not in sentence


def test_a_renewal_rate_where_renting_leads_on_both_sides_is_no_flip():
    """Round 2: "renewal 7.2%" was reported as a flip where renting already
    led. A run whose own cheapest is renting reads renting's region."""
    raw = _raw(TIGHT, value_growth_rate=0.0, **LADDER)
    result = solve_break_even(raw, "house.mortgage_renewal_rates")
    changes = result["cheapest_changes"]
    assert changes["stated"] == "rent"
    # the pair never crosses in this bracket; its record is not carried either
    assert not {"break_evens", "no_crossing", "cheaper_throughout"} & set(result)
    above = _side(result, "above")
    assert above["becomes"] is None
    lo, hi = result["bracket"]
    assert _verdict_at(raw, "house.mortgage_renewal_rates", hi)["best"] == "rent"


def test_a_sliver_where_waiting_leads_is_the_nearest_change_not_skipped():
    """Measured: the comfortable household's house leads above about 1.93%
    growth, waiting leads in a sliver just below that, and renting below about
    1.89%. The nearest change is the sliver, and the side names renting as the
    change past it rather than jumping to renting."""
    raw = _raw(COMFORTABLE)
    result = solve_break_even(raw, GROWTH)
    assert result["cheapest_changes"]["stated"] == "house"
    below = _side(result, "below")
    assert below["becomes"] == "wait" and [t["becomes"] for t in below["then"]] == ["rent"]
    assert 0.018 < below["at"] < below["value"] < 0.020
    assert _verdict_at(raw, GROWTH, below["at"])["best"] == "wait"
    assert _verdict_at(raw, GROWTH, 0.017)["best"] == "rent"


def test_the_crossing_past_the_flip_is_solved_and_named():
    """Judge round 4 (J2): "below 1.93%, wait is cheapest, changing again
    further below" read as waiting being cheapest all the way down; renting
    leads a few hundredths of a point lower. The side carries every later
    change inside the bracket, each with its value and the new cheapest, and
    the sentence prints it: "then rent is cheapest below <v>"."""
    raw = _raw(COMFORTABLE)
    result = solve_break_even(raw, GROWTH)
    below = _side(result, "below")
    (then,) = below["then"]
    assert then["becomes"] == "rent"
    expected = _bisect(raw, GROWTH, "wait", "rent", 0.015, below["value"])
    assert then["value"] == pytest.approx(expected, abs=1e-6)
    assert then["value"] < below["at"] < below["value"]
    assert _verdict_at(raw, GROWTH, then["value"] - 1e-4)["best"] == "rent"
    assert _verdict_at(raw, GROWTH, then["value"] + 1e-4)["best"] == "wait"
    assert _side(result, "above")["becomes"] is None
    sentence = _pairwise(GROWTH, result, raw)
    assert (f"wait is cheapest (by ${below['margin_pv']:,.0f} over house at "
            f"{_fmt_value(GROWTH, below['at'])} quoted: too close to call), then rent is "
            f"cheapest below {_fmt_value(GROWTH, then['value'])} quoted; above, house stays "
            f"cheapest") in sentence
    assert "further" not in sentence
    # the value is the last at which waiting still leads, the side's own convention
    assert _verdict_at(raw, GROWTH, then["value"])["best"] == "wait"


def test_a_later_change_above_the_flip_is_named_too():
    """The comfortable household at 2.1% growth, 3,400 rent, escalations left
    to their defaults and renewals at today's 4.5%: house leads; above about
    5.5% at renewal waiting does, and renting a little higher still."""
    raw = _raw(COMFORTABLE, value_growth_rate=0.021, **LADDER)
    raw["rent"]["monthly_rent"] = 3400
    for cost in raw["house"]["other_recurring_costs"]:
        cost.pop("escalation_rate")
    raw["rent"].pop("rent_escalation_rate")
    raw["sources"].pop("rent.rent_escalation_rate")
    key = "house.mortgage_renewal_rates"
    result = solve_break_even(raw, key)
    assert result["cheapest_changes"]["stated"] == "house"
    above = _side(result, "above")
    assert above["becomes"] == "wait"
    (then,) = above["then"]
    assert then["becomes"] == "rent"
    expected = _bisect(raw, key, "wait", "rent", above["value"], 0.10)
    assert then["value"] == pytest.approx(expected, abs=1e-6)
    assert above["value"] < above["at"] < then["value"]
    assert _verdict_at(raw, key, then["value"])["best"] == "wait"
    assert _verdict_at(raw, key, then["value"] + 1e-4)["best"] == "rent"
    sentence = _pairwise(key, result, raw)
    assert sentence.endswith(f", then rent is cheapest above {_fmt_value(key, then['value'])} "
                             f"quoted")


def test_a_flip_with_nothing_past_it_names_no_later_change():
    """The tight household: renting leads from the flip down to the bracket's
    low end, though the buy-now/wait pair crosses inside that stretch."""
    raw = _raw(TIGHT)
    result = solve_break_even(raw, GROWTH)
    below = _side(result, "below")
    assert below["becomes"] == "rent" and below["then"] == []
    lo = result["cheapest_changes"]["searched"][0]
    assert _verdict_at(raw, GROWTH, lo)["best"] == "rent"
    (sentence,) = threshold_sentences(GROWTH, result, result["tie_band_fraction"])
    assert ", then " not in sentence


def test_an_integer_key_flips_on_a_whole_number():
    """Measured: at 1.9% growth the comfortable household's wait is cheapest
    for 1 to 3 years and renting from 4 on. The value printed is the last one
    at which the run's own cheapest holds: "above 3 years, rent"."""
    raw = _raw(COMFORTABLE, value_growth_rate=0.019)
    changes = solve_break_even(raw, "wait.years", 1, 10)["cheapest_changes"]
    assert changes["stated"] == "wait"
    below, above = (_side({"cheapest_changes": changes}, d) for d in ("below", "above"))
    assert below == {"direction": "below", "becomes": None, "to": 1}
    assert above["becomes"] == "rent" and above["value"] == 3
    assert isinstance(above["at"], int) and above["at"] >= 4
    assert _verdict_at(raw, "wait.years", above["at"])["best"] == "rent"
    sentence = _pairwise("wait.years", {"cheapest_changes": changes})
    assert "below, wait stays cheapest to 1;" in sentence and "above 3, rent is cheapest" in sentence
    note = solve_break_even(raw, "wait.years", 1, 10)["note"]
    assert note == ("the flip between 3 and 4 is where the wait's purchase year moves — year 3 "
                    "just below it, year 4 just above — not a smooth cost crossing")


def test_a_decisive_margin_carries_no_too_close_tag():
    raw = _raw(TIGHT)
    result = solve_break_even(raw, "rent.monthly_rent")
    below = _side(result, "below")
    assert _verdict_at(raw, "rent.monthly_rent", below["at"])["decisive"] is True
    sentence = _pairwise("rent.monthly_rent", result, raw)
    assert (f"at ${_fmt_value('rent.monthly_rent', below['at'])}); above, house stays "
            f"cheapest to ") in sentence


def test_a_refused_tail_bounds_the_side_at_the_searched_end():
    """The price bracket runs past what the cash can insure: the claim that
    renting holds stops where the search did, not at the bracket's end."""
    raw = _raw(TIGHT)
    result = solve_break_even(raw, "house.initial_value")
    (searched,) = result["searched"]
    assert searched[1] < result["bracket"][1] and result["refused"]["count"] > 0
    assert result["cheapest_changes"]["searched"] == list(searched)
    below = _side(result, "below")
    assert below == {"direction": "below", "becomes": None, "to": searched[0]}


def test_the_whole_document_never_quotes_the_pair_crossing():
    """Rendered, not just solved: the buy-now/wait crossing (about 2.17% on the
    tight household) appears nowhere in the run's JSON or its read-back."""
    import json

    raw = _raw(TIGHT)
    pair = _bisect(raw, GROWTH, "house", "wait", 0.015, 0.03)
    shown = _fmt_value(GROWTH, pair)
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=[GROWTH])
    text = json.dumps(doc)
    assert shown not in text and f"{pair:.4f}" not in text
    assert shown not in "\n".join(read_back_block(doc["break_evens"][0]))


def test_a_sweep_row_re_solved_says_the_cheapest_changes_too():
    from hde.break_even import across_row_sentence, solve_break_even_across
    raw = _raw(TIGHT)
    across = solve_break_even_across(raw, GROWTH, None, None, "rent.monthly_rent", [2550, 3000])
    for row in across["rows"]:
        assert "cheapest_changes" in row
        text = across_row_sentence(GROWTH, "rent.monthly_rent", row, 0.05)
        assert ("of every option, " in text or "of the three plans ranked (house, rent and wait; the 20%-down plan is not ranked), " in text)
        assert "cheaper than" not in text


def test_without_a_wait_a_threshold_is_unchanged():
    raw = yaml.safe_load((REPO / "examples/mortgage_house_vs_rent.yaml").read_text())
    result = solve_break_even(raw, "rent.monthly_rent")
    assert "cheapest_changes" not in result
    assert "of every option" not in result["break_evens"][0]["sentence"]
    assert " than " not in result["break_evens"][0]["sentence"]


def test_a_flip_below_on_an_integer_key_is_probed_across_its_own_step():
    """At six years the comfortable household (1.9% growth) rents; waiting
    leads at three years and under."""
    raw = _raw(COMFORTABLE, value_growth_rate=0.019)
    raw["wait"]["years"] = 6
    result = solve_break_even(raw, "wait.years", 1, 10)
    below = _side(result, "below")
    assert result["cheapest_changes"]["stated"] == "rent"
    assert (below["value"], below["becomes"]) == (4, "wait")
    assert result["note"].startswith("the flip between 3 and 4 is where the wait's purchase year "
                                     "moves")


# --- what is not settled is not claimed ---------------------------------------------------

def test_a_flip_on_a_money_key_is_probed_a_hair_either_side_of_it():
    """Review r2 (R3): the float path of flip_step_note. With rent at 2,150 (2,200
    until the Québec first-time-buyer credit, judge round 6) and
    150,000 of cash, the cash break-even flips twice: below the 20%-down line
    (closing costs netted out), where both purchases lose their mortgage
    insurance, a step; and higher up, where rent and buying now really meet.
    The note names the step for each option it moves and says nothing of the
    smooth flip."""
    from hde.break_even import flip_step_note
    raw = _raw(TIGHT, cash_available=150_000)
    raw["rent"]["monthly_rent"] = 2_150
    result = solve_break_even(raw, "house.cash_available", 100_000, 200_000)
    below, above = _side(result, "below"), _side(result, "above")
    assert below["becomes"] == above["becomes"] == "rent"
    cliff = _fmt_value("house.cash_available", below["value"])
    clauses = flip_step_note(raw, "house.cash_available", result["cheapest_changes"]).split("; ")
    # at 2,150 the same cash also moves the wait's purchase year (a smaller
    # cost gap saves less), which the note names before the wait's cliff
    assert clauses == [
        f"the flip at {cliff} is the mortgage-insurance cliff — house insured (2.80% premium "
        f"on the loan) just below it, uninsured just above — not a smooth cost crossing",
        f"the flip at {cliff} is where the wait's purchase year moves — year 3 just below it, "
        f"year 4 just above — not a smooth cost crossing"]
    assert result["note"] == "; ".join(clauses)
    assert _fmt_value("house.cash_available", above["value"]) not in result["note"]


def test_a_stretch_refused_inside_the_range_settles_nothing_without_a_base():
    from hde.break_even import cheapest_changes
    raw = _raw(TIGHT)
    changes = cheapest_changes(raw, GROWTH, [[-0.02, 0.0], [0.01, 0.05]], None)
    assert "sides" not in changes and changes["unsettled"]
    (sentence,) = threshold_sentences(GROWTH, {"cheapest_changes": changes}, 0.05)
    assert sentence == ("of the three plans ranked (house, rent and wait; the 20%-down plan is not ranked), house is cheapest at this run's value; where that "
                        "changes between -2.00% and 5.00% is not settled: the config refuses a "
                        "stretch inside that range")


def test_the_stretch_holding_the_base_value_is_the_one_read():
    from hde.break_even import cheapest_changes
    raw = _raw(TIGHT)
    changes = cheapest_changes(raw, GROWTH, [[-0.02, 0.0], [0.01, 0.05]], 0.031)
    assert changes["searched"] == [0.01, 0.05] and "unsettled" not in changes


def _boundaries_with(monkeypatch, **found):
    import hde.break_even as be
    real = be.deterministic_boundaries

    def fake(*a, **kw):
        out = real(*a, **kw)
        out.update(found)
        return out
    monkeypatch.setattr(be, "deterministic_boundaries", fake)


def test_a_scan_that_disagrees_with_the_crossings_settles_nothing(monkeypatch):
    _boundaries_with(monkeypatch, boundaries=[], mismatched=[{"attribute": "best"}])
    changes = solve_break_even(_raw(TIGHT), GROWTH)["cheapest_changes"]
    assert changes["unsettled"] == "the scan disagrees with the solved crossings"
    assert "sides" not in changes


def test_a_pair_the_solver_refused_settles_nothing(monkeypatch):
    _boundaries_with(monkeypatch, refused=[{"pair": ["rent", "wait"], "why": "no reading"}])
    changes = solve_break_even(_raw(TIGHT), GROWTH)["cheapest_changes"]
    assert changes["unsettled"] == "a pair's crossings could not be solved: no reading"


def test_with_two_regions_the_one_holding_the_base_value_is_read(monkeypatch):
    """A run's cheapest can hold in two stretches of the bracket; with a base
    value, only the stretch holding it has the flips."""
    def edge(direction, value, upper, holds, was, becomes):
        return {"attribute": "best", "direction": direction, "value": value,
                "upper_end": upper, "holds": holds, "was": was, "becomes": becomes,
                "further": None}
    regions = [{"from": -0.02, "to": 0.0, "best": "house"},
               {"from": 0.0001, "to": 0.02, "best": "rent"},
               {"from": 0.0201, "to": 0.05, "best": "house"}]
    _boundaries_with(monkeypatch, regions=regions, boundaries=[
        edge("above", 0.0, 0.0001, [-0.02, 0.0], "house", "rent"),
        edge("below", 0.02, 0.0201, [0.0201, 0.05], "rent", "house")])
    changes = solve_break_even(_raw(TIGHT), GROWTH)["cheapest_changes"]
    assert changes["ambiguous"] is False
    assert [(s["direction"], s.get("value"), s["becomes"]) for s in changes["sides"]] == [
        ("below", 0.0201, "rent"), ("above", None, None)]
    # past the flip the run's own cheapest returns, and that change is named too
    assert changes["sides"][0]["then"] == [{"value": 0.0001, "becomes": "house"}]


# --- the CLI's text block ------------------------------------------------------------------

def test_the_text_block_beside_a_wait_names_every_option_and_says_the_flip():
    """Review 2026-12-07: the text door unpacked a pair from `options`, which
    beside a wait now lists every option, and the CLI raised."""
    from hde.break_even import format_break_even
    result = solve_break_even(_raw(TIGHT), GROWTH)
    text = format_break_even(result)
    head = text.strip().splitlines()[0]
    assert head.startswith(f"Break-even {GROWTH} across every option (house, rent, wait) "
                           f"(deterministic line")
    assert "between house and wait" not in text
    (sentence,) = threshold_sentences(GROWTH, result, result["tie_band_fraction"])
    assert f"  {sentence}" in text.splitlines()
    # its affordability names the points the sentence says (trial 15 A K3)
    assert "  affordability at the nearest change each way (" in text
    first = sentence.split("; ")[2].split(":")[0]   # past the scope and the run's own
    assert any(line.startswith(f"    {first}: ") for line in text.splitlines()), text


def test_the_cli_prints_a_threshold_beside_a_wait(tmp_path):
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-c", "import sys; from hde.cli import main; "
                          "sys.exit(main())", str(REPO / TIGHT), "--break-even", GROWTH,
                          "--no-monte-carlo"], capture_output=True, text=True, timeout=300,
                         cwd=REPO)
    assert out.returncode == 0, out.stderr[-500:]
    assert ("of the three plans ranked (buying now, renting and saving then buying; the "
            "20%-down plan is not ranked), at this run's 3.10% a year: ") in out.stdout


def test_the_json_carries_the_sentence_an_answer_quotes():
    """The skill quotes the block's `sentence`; beside a wait the pair's
    entries are gone, so the one sentence rides `cheapest_changes`, the same
    text every door prints."""
    result = solve_break_even(_raw(TIGHT), GROWTH)
    (sentence,) = threshold_sentences(GROWTH, result, result["tie_band_fraction"])
    assert result["cheapest_changes"]["sentence"] == sentence
    assert sentence.startswith("of the three plans ranked (buying now, renting and saving then "
                               "buying; the 20%-down plan is not ranked), ")


def test_beside_a_variant_the_superlative_names_the_options_it_ranks():
    """Judge round 5 (item 1): buying later at 20% down, priced beside the
    wait and kept out of the verdict, was cheaper than all three options, so
    "of every option, house is cheapest" was untrue against a path the answer
    prices. With the variant present the sentence names the options it
    ranks; without it (the comfortable household, over 20% down) it is
    unchanged."""
    raw = _raw(TIGHT)
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert doc["series"]["wait_build"].get("twenty_down") is not None
    (sentence,) = threshold_sentences(GROWTH, solve_break_even(raw, GROWTH), 0.05)
    assert sentence.startswith("of the three plans ranked (buying now, renting and saving then "
                               "buying; the 20%-down plan is not ranked), at this run's 3.10% "
                               "a year: ")
    assert "every plan" not in sentence
    plain = _raw(COMFORTABLE)
    (sentence,) = threshold_sentences(GROWTH, solve_break_even(plain, GROWTH), 0.05)
    assert sentence.startswith("of every plan, at this run's ")


# --- rev-r5 D2: a figure never reads as its neighbour ---------------------------------

def _comfortable_at_rent(rent):
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent
                          / "examples/wait_then_buy_comfortable.yaml").read_text(encoding="utf-8"))
    raw["rent"]["monthly_rent"] = rent
    doc = run_document(raw, today=datetime.date(2026, 12, 1), monte_carlo=False,
                       break_evens=["house.value_growth_rate"])
    return doc["break_evens"][0]["cheapest_changes"]


@pytest.mark.parametrize("rent, decimals", [(3266, 4), (3267, 4), (3268, 4), (3269, 3)])
def test_a_flip_and_the_figures_beside_it_never_print_as_one_value(rent, decimals):
    """rev-r5 D2: "below 1.98%, wait is cheapest …, then rent is cheapest
    below 1.98%" (and "at 1.98%" for the flip's own value): a sliver narrower
    than the printed decimals. Extra decimals, at most two more, separate the
    figures; a then-clause they still cannot separate is dropped."""
    import re
    changes = _comfortable_at_rent(rent)
    sentence = _pairwise(GROWTH, {"cheapest_changes": changes})
    (side,) = [s for s in changes["sides"] if s["becomes"] is not None]
    below = sentence[sentence.index("below "):].split(";")[0]
    figures = re.findall(r"(-?\d+\.\d+)%", below)
    assert len(figures) == 2 + len(side["then"])          # the flip, `at`, each then
    assert len(set(figures)) == len(figures), sentence
    # the fewest extra decimals that separate them (measured)
    assert {len(f.split(".")[1]) for f in figures} == {decimals}
    # the flip and its at, rounded at the extra decimals, are the solver's own
    assert figures[0] == f"{100 * side['value']:.{len(figures[0].split('.')[1])}f}"


def test_a_flip_far_from_its_neighbours_keeps_two_decimals():
    """Silent elsewhere: the comfortable example's own flips print as before."""
    changes = _comfortable_at_rent(3_100)
    sentence = _pairwise(GROWTH, {"cheapest_changes": changes})
    assert "%" in sentence
    import re
    assert all(len(f.split(".")[1]) == 2 for f in re.findall(r"(-?\d+\.\d+)%", sentence))


def test_a_then_clause_no_figure_can_separate_is_dropped():
    """At two extra decimals a later change still printing as the flip's own
    value is a sliver no printed figure can show: its clause goes, the rest
    stays (a synthetic side: the solver's slivers are rarely that thin)."""
    from hde.break_even import cheapest_sentence
    side = {"direction": "below", "value": 0.0198280, "becomes": "wait", "best": "wait",
            "runner_up": "house", "margin_pv": 3.0, "at": 0.0198200, "decisive": False,
            "then": [{"value": 0.01982799, "becomes": "rent"},
                     {"value": 0.0150, "becomes": "condo"}]}
    changes = {"stated": "house", "options": ["condo", "house", "rent", "wait"],
               "sides": [side, {"direction": "above", "becomes": None, "to": 0.05}]}
    sentence = cheapest_sentence("house.value_growth_rate", changes)
    assert sentence == ("of every option, house is cheapest at this run's value; below 1.9828%, "
                        "wait is cheapest (by $3 over house at 1.9820%: too close to call), then "
                        "condo is cheapest below 1.5000%; above, house stays cheapest to 5.00%")


@pytest.mark.parametrize("rent", [3266, 3267, 3269])
def test_the_affordability_line_names_the_points_the_sentence_says(rent):
    """D2's sibling (judge round 5 follow-up), carried to the lead's words:
    the sentence says where the short version changes, so the affordability
    beside it is priced at those points and names each as the sentence
    does; "at the flip below 1.9849% quoted" named a point the sentence no
    longer says (trial 15 A K3)."""
    import re
    from hde.run import run_pipeline
    raw = yaml.safe_load((Path(__file__).resolve().parent.parent
                          / "examples/wait_then_buy_comfortable.yaml").read_text(encoding="utf-8"))
    raw["rent"]["monthly_rent"] = rent
    raw["income"] = {"annual_income": 150_000}
    raw["sources"]["income.annual_income"] = "user"   # rev-r16 B2: a figure the table prints is listed
    run = run_pipeline(raw, today=datetime.date(2026, 12, 1),
                       break_evens=["house.value_growth_rate"])
    (line,) = [l for l in run.read_back if l.startswith("break-even house.value_growth_rate: ")]
    said, tail = line.split("; affordability ", 1)
    first = re.search(r"; (below -?[\d.]+% a year): ", said).group(1)
    assert tail.startswith(f"{first}: "), line
    assert "at the flip" not in line and " quoted" not in line, line
    end = re.search(r"same answer even at (-?[\d.]+% a year)", said)
    if end is not None:
        assert f" · at the high end {end.group(1)}: " in tail, line


def test_a_flip_and_the_assumed_value_print_in_one_convention():
    """Judge round 7 (J7): "above 4.55%" (a quoted rate) beside "today's 4.55%
    effective" read as already flipped. The sentence prints the run's own
    value and every threshold in the convention the key is typed in."""
    raw = _raw(TIGHT)
    out = solve_break_even(raw, "house.mortgage_rate", 0.01, 0.10, iterations=60)
    # the lead's words print the run's value as the table's row does, bare
    assert "at this run's 4.50%: " in out["cheapest_changes"]["sentence"]
    sentence = _pairwise("house.mortgage_rate", out, raw)
    assert "house is cheapest at this run's 4.50% quoted;" in sentence
    assert "stays cheapest to 1.00% quoted;" in sentence
    assert "above 5.27% quoted, rent is cheapest (by $" in sentence
    assert sentence.endswith("% quoted)")


def test_a_dollar_flip_names_the_runs_own_amount():
    from hde.break_even import cheapest_sentence
    changes = {"stated": "house", "options": ["house", "rent"],
               "sides": [{"direction": "above", "becomes": None, "to": 900_000}]}
    assert cheapest_sentence("house.initial_value", changes, 650_000) == (
        "of every option, house is cheapest at this run's $650,000; above, house stays "
        "cheapest to $900,000")


@pytest.mark.parametrize("key", [GROWTH, "house.mortgage_term_years", "rent.monthly_rent"])
def test_each_lead_point_is_priced_where_its_label_says(key):
    """Trial 15 A K3: the affordability beside the lead's sentence is priced
    at the point each label names: the nearest change's figure (a whole
    number at the figure the clause says, "24 years or less" at 24), or the
    searched end it names, read here off a single run at that value."""
    import re
    raw = _raw(TIGHT)
    result = solve_break_even(raw, key)
    changes = result["cheapest_changes"]
    points, aff = changes["lead_points"], changes["affordability"]["sides"]
    lo, hi = changes["searched"]
    for point, per in zip(points, aff):
        label, value = point["label"], point["value"]
        if "low end" in label or "high end" in label:
            assert value == (lo if "low end" in label else hi), point
            assert not key.endswith("years") or label.endswith(" years"), point
        else:
            whole = re.search(r"(\d+) years? or (less|more)", label)
            if whole is not None:
                assert value == int(whole.group(1)), point
            else:
                figure = re.search(r"\$?(-?[\d,.]+)%?", label.split(" ", 1)[1]).group(1)
                shown = float(figure.replace(",", ""))
                scale = 100 if "%" in label else 1
                assert abs(value * scale - shown) <= 10 ** -len(figure.partition(".")[2]), point
        det = compute_deterministic(load_at(raw, key, value))
        rpt = det.income_report
        assert per["house"]["max_ratio"] == pytest.approx(max(rpt.house_ratios)), point
