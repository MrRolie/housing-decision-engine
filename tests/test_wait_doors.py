"""Rent now, buy later at the doors (spec A.11, A.12): the answer flow's casual
shape, and the connector and skill carrying the wait, the take-home and the
series. Every phrase pinned here is one the flow's reader acts on; every
document key the flow names is read off a run of the shipped examples."""
from __future__ import annotations

import copy
import datetime
import json
import re
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.config import load_config_dict
from hde.run import document, dumps, run_document, run_pipeline
from hde.sources import best_guess_leads

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
COMFORTABLE = "examples/wait_then_buy_comfortable.yaml"
MORTGAGE = "examples/mortgage_house_vs_rent.yaml"

TIE = ("Buying, now or later, beats renting by at least $X; now against later is too close "
       "to call.")
BANNED = ('"PV"', '"P("', '"GDS"', '"Monte Carlo"', '"floor"', '"tie band"')


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _answer():
    return work.answer_flow_section("The answer")


def _document_of(text):
    return json.loads(text[text.index(work.SHORT_DOCUMENT_NOTE) + len(work.SHORT_DOCUMENT_NOTE):])


# --- the flow ------------------------------------------------------------------------

def test_the_lead_sends_warnings_in_everyday_words_and_the_read_back_on_request():
    lead = work.answer_flow_lead()
    assert "everyday words" in lead and "only on request" in lead
    # the read-back is never pasted whole by default; the one "verbatim" the
    # lead says is the not-advice line's (judge round 8, item 7)
    assert lead.count("verbatim") == lead.count("the not-advice line, verbatim,") == 1


def test_the_answer_bans_the_specialists_words_by_name():
    ban = next(s for s in re.split(r"(?<=\.)\s", _answer()) if s.startswith("Never say"))
    for word in BANNED:
        assert word in ban, word
    assert "config key" in ban and "anchor name" in ban


def test_the_answer_keeps_its_casual_shape():
    answer = _answer()
    # judge round 6 ruling: 300 sat below what the parts require, so it checked
    # nothing; 400, and the cap never drops a warning, verdict figure or flip;
    # the shape rebuild (2026-12-08): about 500, the table and the plain lines
    # the friend's voice (2026-12-09): the prose only; tables do not count
    assert ("the prose under about 500 words, tables aside (no warning, verdict figure or flip "
            "dropped to meet it)") in answer
    # the owner's own words ("a casual informant … with data backing it and
    # figures to support visually"): a cut of it fails here (round 5 cut it once)
    assert answer.split("\n\n")[1].startswith(
        "A friend explaining from scratch, casual, with tables and charts;")
    # the two words it needed came from the intake's source line
    intake = work.answer_flow_section("Before calling housing_compare")
    assert "never 0; an FHSA amount not given: leave the key out; sources: assistant for what you type." in intake
    # the shape rebuild: the table and its lead replace the tie sentence
    assert TIE not in answer
    assert "years 1, wait.years, series.stretch.wait.year and the last" in answer
    assert '"Also worth knowing:", at most three warnings not said above' in answer   # judge10 R1
    assert "\"if prices swing\"" in answer
    # the read-back is the fine print, offered in the last line, never pasted
    # by default (the lead keeps it "only on request")
    items = [l for l in answer.splitlines() if re.match(r"\d\. ", l)]
    # judge round 4 (J3): one answer closed on a first-time-buyer question;
    # the shape rebuild (ruled 2026-12-08) kept exactly one, the FHSA amount,
    # on the J3 condition, which is when its warning fires; judge round 8
    # (item 7) adds the first-home question when that is unknown, both in
    # one sentence
    assert items[-1] == ("9. Last line: offer the fine print (the read-back, verbatim), smaller standard "
                         "figures included; then one "
                         "sentence, only: \"is this your first home?\" if the First home row's source isn't \"you\", and, when a "
                         "warning begins \"wait FHSA:\", how much a year goes into the FHSA.")
    # the warning the rule keys on, as a run prints it (no FHSA stated)
    assert any(w.startswith("wait FHSA: no yearly FHSA contribution is stated")
               for w in run_pipeline(_raw(TIGHT), today=TODAY, monte_carlo=False).warnings)
    # retired 2026-12-09: "unasked facts are guesses here" was the old
    # guesses part's; the table of numbers marks each guess "my guess"


def test_the_table_and_its_lead_replace_the_tie_sentence():
    """Round-2 trials 2026-12-07 led with an in-band gap and gave the tie
    sentence later; the shape rebuild (2026-12-08) puts the engine's table
    first and its one lead sentence after it, both quoted as printed."""
    # the friend's voice (2026-12-09): the short version leads, the
    # comparison is part 5
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert rule["5"] == ("5. The comparison: ranking.columns as its header, then each row's "
                         "cells verbatim, in order; then ranking.how_to_read, verbatim.")
    # judge10 R3: the lead names the plans by the table's names itself
    assert rule["2"].startswith('2. "The short version:" ranking.lead; if null, ')
    assert TIE not in work.answer_flow()
    doc = run_document(_raw(TIGHT), today=TODAY, monte_carlo=False)
    assert doc["ranking"]["lead"] == (
        "Buying now and saving then buying come out about even, so close that a small change "
        "could flip it; renting costs clearly more than the cheapest.")


def test_the_answer_labels_the_assistants_own_sums():
    """Cold trials 2026-12-07: "$1,200 short of 20% down plus closing" was in
    no output, and nothing said whose sum it was."""
    opener = _answer().split("\n\n")[1]
    # round 2: one answer put "my arithmetic" on an engine figure, and "at
    # least" on a figure that was not a lower bound
    # round 3: two own sums went unlabelled; every own sum carries it
    assert '"My arithmetic" on each own sum, only there;' in opener
    # round 3: an 84-word "Not modelled" section outside the parts; judge
    # round 4 (J6): titles printed 8.85% and 29.38%. Shares only: a flip
    # between 5.02% and 5.03% read at one decimal is no stretch at all
    # the lead's correction: one decimal was wrong; a figure is quoted as the
    # engine rounds it (a down share 8.85%, as its financing warning prints)
    # judge round 9 (item 2): said once, by the answer itself
    # cold trial 10 D: the Quebec credit rides it
    # retired 2026-12-09: "in today's money" is said once by
    # ranking.method_line (tests/test_friend_voice.py), not by the answer
    assert "these parts only, in this order." in opener
    # judge round 5 (item 6): 8.8% beside the chart's 8.83%, 29% beside
    # 29.38%, and 4.5% beside an unlabelled 4.55%: one printed form per
    # figure, and a rate says which form it is (the engine labels its own)
    # judge10 R2: "quoted" is the fine print's
    assert 'in this order. Figures as printed; "effective" on rates typed so.' in opener
    assert '"at least" only on a figure rounded down.' in opener
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert "at least" not in rule["5"]
    # rev-r6 D2's renting share after the move is retired with the stretch
    # part (2026-12-09): a renting breach is said as its warning, in part 8
    assert "year-1 income share against its line" in rule["6"]


def test_a_flip_beside_a_wait_is_said_with_the_cheapest_of_every_option():
    """Cold trials 2026-12-07: three of three said "waiting wins below X"
    where renting was cheapest there; the engine now says which option is, and
    the answer must carry that clause."""
    item = next(l for l in _answer().splitlines() if l.startswith("3. "))
    # judge round 5 (item 1b): beside the 20%-down variant the engine names
    # the options it ranks ("of house, rent and wait"), so the clause is
    # quoted as printed, whichever form
    # judge round 4 (J2): "below 1.85%, waiting edges ahead" dropped the
    # crossing past it, where renting takes over
    # judge round 6: the clauses-kept rule still lost the scope and the
    # comparison in the retelling; the engine prints both and the answer
    # quotes the sentence whole
    # the shape rebuild: the plain two-plan form, the sweep's own sentence
    # with no plain line (no wait, or an unsettled search) the entry's own
    # sentence, so a run that searched never reads as "not run"
    # judge round 8 (item 4): a sweep's flip line is `plain` too
    # the friend's voice (2026-12-09): the engine writes each flip into the
    # table's "If it's different" cell, naming the plan that takes over
    # (tests/test_friend_voice.py), and the answer quotes the cells
    assert "cells verbatim" in item and '"If it\'s different"' in item


def test_a_guessed_maintenance_rate_gets_its_own_flip_line():
    """Judge round 4 (J4): two answers guessed maintenance (0.6%, 1%) and the
    cheapest option flips near 0.82%; rule 5 runs that key beside price
    growth when the assistant typed it, and the engine solves it beside a
    wait like any other key."""
    intake = work.answer_flow_section("Before calling housing_compare")
    # judge round 5 (item 3): one answer typed maintenance and skipped its
    # flip, reading "guessed" as not its own; and the guess differed (0.6%,
    # 1%) between answers: one guess, the schema note's reference point
    # judge round 9 (item 1): a typed maintenance is a part-7 guess, and
    # rule 5 breaks even on every part-7 guess; the friend's voice
    # (2026-12-09): the intake breaks even on each guess that moves it
    assert "Break even on every guess you typed" in intake
    assert '"No idea" is a labelled guess (maintenance 0.006) or not modelled' in intake
    from hde.input_schema import input_schema
    assert "0.6% of value/yr" in input_schema()["house"]["annual_maintenance_rate"]["note"]
    raw = _raw(TIGHT)
    assert raw["sources"]["house.annual_maintenance_rate"] == "assistant"
    doc = run_document(raw, today=TODAY, monte_carlo=False,
                       break_evens=["house.annual_maintenance_rate"])
    (entry,) = doc["break_evens"]
    assert entry["cheapest_changes"]["sentence"].startswith(
        "of the three plans ranked (buying now, renting and saving then buying; the 20%-down "
        "plan is not ranked), ")
    assert "unsettled" not in entry["cheapest_changes"]


def test_the_intake_asks_at_most_four_questions_and_names_the_keys_they_fill():
    intake = work.answer_flow_section("Before calling housing_compare")
    line = next(l for l in intake.splitlines() if "At most four questions" in l)
    assert [int(n) for n in re.findall(r"\((\d)\)", line)][:4] == [1, 2, 3, 4]
    assert not re.search(r"\(5\)", line)
    for key in ("wait.monthly_saving", "income.monthly_take_home", "cost_gap"):
        assert key in line, key
    from hde.input_schema import input_schema
    schema = input_schema()
    assert "cost_gap" in schema["wait"]["monthly_saving"]["note"]
    assert "monthly_take_home" in schema["income"]


def test_the_intake_asks_where_the_cash_sits():
    """Round-2 trials 2026-12-07: with no tax block the renter's pile is
    taxed as nothing in particular; the intake asks which account holds it,
    in the key the contract names."""
    intake = work.answer_flow_section("Before calling housing_compare")
    line = next(l for l in intake.splitlines() if "At most four questions" in l)
    question = line[line.index("(2)"):line.index("(3)")]
    assert "its account (TFSA, RRSP, taxable: tax.renter_capital)" in question
    from hde.input_schema import input_schema
    note = input_schema()["tax"]["renter_capital"]["note"]
    assert all(k in note for k in ("tfsa", "rrsp", "taxable"))


def _resolve(doc, dotted):
    node = doc
    for part in dotted.split("."):
        assert isinstance(node, dict) and part in node, dotted
        node = node[part]
    return node


def test_every_document_key_the_flow_names_is_in_the_default_document():
    """A key the flow tells the reader to read must be in what the connector
    returns by default, on the stretched example (which carries every block)."""
    flow = work.answer_flow()
    named = set(re.findall(r"\b((?:series|verdict|ranking)\.[a-z_]+(?:\.[a-z_]+)*)", flow))
    assert {"ranking.columns", "ranking.lead", "ranking.down_line",
            "series.stretch.wait.year", "ranking.numbers",
            "ranking.method_line", "ranking.how_to_read"} <= named
    # judge round 9: two lines only some runs carry, read on a run that has
    # them (at home, an FHSA, a squeezed saving year); the losing line needs
    # a break-even on a guess (2026-12-09)
    sometimes = {"ranking.fhsa_line", "ranking.squeeze_line", "ranking.losing_line"}
    assert sometimes <= named
    _, text = work.compare(_raw(TIGHT), today=TODAY)
    doc = _document_of(text)
    for dotted in sorted(named - sometimes):
        _resolve(doc, dotted)
    home = _raw("examples/living_with_family.yaml")
    home["wait"]["years"] = 3
    home["condo"]["monthly_fee"] = 350
    home["condo"]["value_growth_rate"] = home["economic"]["inflation_rate"]
    home["sources"]["condo.value_growth_rate"] = "assistant"
    _, text = work.compare(home, today=TODAY, break_evens=["condo.value_growth_rate"])
    for dotted in sorted(sometimes):
        _resolve(_document_of(text), dotted)
    assert "warning_notes" in flow and "warning_notes" in doc


def test_the_table_of_numbers_says_whose_each_figure_is():
    """The old "What I guessed" read the read-back's label; retired with that
    part (2026-12-09). The table's "Where it comes from" column says it."""
    assert "assistant-typed or defaulted figures (" not in _answer()
    assert '"Where it comes from"' in _answer()


# --- the uncertainty rule: the flow keys on the engine's warning ---------------------

PREFIX = "decisiveness rests on"


def _with_sources(raw, source):
    raw = copy.deepcopy(raw)
    vols = {f"simulation.{k}": source for k in raw["simulation"] if k.endswith("_vol")}
    # rev-r16 B2: a block lists every figure the table prints; the vols are the case
    from hde.config import load_config_dict
    from hde.run import unlisted_keys
    figures = {k: "user" for k in unlisted_keys({**raw, "sources": vols},
                                                 load_config_dict(copy.deepcopy(raw)))}
    raw["sources"] = {**figures, **raw.get("sources", {}), **vols}
    return raw


@pytest.mark.parametrize("source", ["user", "assistant", None])
def test_the_warning_the_flow_keys_on_fires_exactly_when_the_best_guess_leads(source):
    """The flow tells the reader to lead with the best guess when a warning
    begins with PREFIX; that warning must fire exactly when
    `sources.best_guess_leads` says so, under the rule where they could differ."""
    raw = _raw(MORTGAGE)
    raw["simulation"]["num_sims"] = 400
    if source is not None:
        raw = _with_sources(raw, source)
    run = run_pipeline(raw, today=TODAY)
    assert run.verdict.rule == "mc_floor"
    fired = any(w.startswith(PREFIX) for w in run.warnings)
    assert fired is best_guess_leads(run.spec, run.verdict)
    assert fired is (source != "user")
    assert f'begins "{PREFIX}"' in work.answer_flow()


# --- the doors -----------------------------------------------------------------------

def test_the_contract_carries_the_wait_and_the_take_home_from_the_schema():
    contract = work.compact_contract()
    from hde.input_schema import input_schema
    wait = contract[contract.index("\nwait:\n"):]
    for key in input_schema()["wait"]:
        assert f"\n- {key}: " in wait, key
    assert "\n- years: required." in wait
    assert "\n- monthly_take_home: optional." in contract


@pytest.mark.parametrize("rel", [TIGHT, COMFORTABLE])
def test_the_series_rides_the_default_document(rel):
    is_error, text = work.compare(_raw(rel), today=TODAY)
    assert is_error is False
    whole = run_document(_raw(rel), today=TODAY)
    assert _document_of(text) == work.short_document(whole)
    assert _document_of(text)["series"] == whole["series"]


def test_both_doors_print_each_numeric_array_on_one_line():
    _, text = work.compare(_raw(TIGHT), today=TODAY)
    left = run_document(_raw(TIGHT), today=TODAY)["series"]["money_left"]["buy_now"]
    assert f'"buy_now": {json.dumps(left)}' in text
    assert dumps(run_document(_raw(TIGHT), today=TODAY)) in _cli_json(TIGHT)


def _cli_json(rel):
    import contextlib
    import io
    import os
    import sys

    import hde.cli as cli
    out, saved = io.StringIO(), (os.getcwd(), sys.argv)
    try:
        os.chdir(REPO)
        sys.argv = ["hde", rel, "--json"]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            assert cli.main() == 0
    finally:
        os.chdir(saved[0])
        sys.argv = saved[1]
    return out.getvalue()


@pytest.mark.parametrize("sweep, points", [
    ("wait.years=1,2,3,4", 4), ("wait.years=1:4:4", 4)])
def test_each_wait_years_point_counts_toward_the_sweep_cap(sweep, points):
    refusal = work.cap_refusal(_raw(TIGHT), sweeps=[sweep])
    assert refusal is not None and f"{points:,} points" in refusal
    assert work.cap_refusal(_raw(TIGHT), sweeps=["wait.years=2,3,4"]) is None
    assert work.cap_refusal(_raw(TIGHT), sweeps=["wait.years=2,3", "years=15,20"]) is not None


# --- the two households through the worker ------------------------------------------

def _handled(rel):
    out = work.handle({"op": "compare", "config": _raw(rel), "today": TODAY.isoformat()})
    assert out["is_error"] is False and out["outcome"] == "ok", out["text"][-400:]
    return _document_of(out["text"])


def test_the_stretched_household_leads_with_money_left_and_ties_now_against_later():
    doc = _handled(TIGHT)
    series = doc["series"]
    assert series["stretch"]["binds"] is True
    assert set(series) >= {"money_left", "wait_build", "stretch", "tied_up"}
    gap = doc["verdict"]["rent_gap_pv"]
    assert gap is not None and gap > 0
    assert doc["verdict"]["state"] == "tie"


def test_the_well_funded_household_leads_with_the_margin_and_tied_up():
    doc = _handled(COMFORTABLE)
    series = doc["series"]
    assert series["stretch"]["binds"] is False
    assert "money_left" not in series
    assert doc["verdict"]["rent_gap_pv"] is None
    assert doc["verdict"]["decisive"] is True
    assert series["tied_up"]["cash_year0"] > 0


@pytest.mark.parametrize("rel", [TIGHT, COMFORTABLE])
def test_the_examples_are_illustrative_and_declare_every_value(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert "ILLUSTRATIVE FIGURES" in text and "no real person's numbers" in text
    raw = _raw(rel)
    spec = load_config_dict(copy.deepcopy(raw))
    assert spec.wait is not None
    assert not [e.key for e in spec.sources.of_class("unattributed")]


# --- left to live on (cold trials 2026-12-07) ----------------------------------------

def test_the_renting_years_state_what_is_left_to_live_on_after_the_saving():
    """Trial C called renting-and-saving "$1,800 a month less than renting"
    when it left $800 a month MORE to live on than buying now: the engine
    states the figure, money left less the planned saving, so nobody computes it."""
    doc = run_document(_raw(TIGHT), today=TODAY)
    left, stretch = doc["series"]["money_left"], doc["series"]["stretch"]
    renting = stretch["renting"]
    assert set(renting) == {"money_left", "saving", "left_to_live_on", "housing_share",
                            "threshold"}  # year 1's
    assert renting["saving"] == left["of_which_saving"][0] > 0
    # Round-3 judge: the lead states renting's money left with the saving
    # inside it ("$4,850, of which $2,039 goes to savings"), read here.
    assert renting["money_left"] == left["wait"][0] == left["rent"][0]
    assert abs(renting["money_left"] - renting["saving"] - renting["left_to_live_on"]) <= 1
    assert abs(renting["left_to_live_on"] - (left["wait"][0] - left["of_which_saving"][0])) <= 1
    # under cost_gap, what renting-and-saving leaves to live on is buying now's room
    assert abs(renting["left_to_live_on"] - stretch["buy_now"]["money_left"]) <= 1


def test_a_disagreement_and_a_decisiveness_warning_each_keep_their_rule():
    """The verdict's disagreement state (best guess against most futures)
    and the "decisiveness rests on" warning are different conditions
    (models.py Verdict.state); folding one into the other dropped the first."""
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert "if the best guess and the futures disagree, give both" in rule["2"]
    assert f'If a warning begins "{PREFIX}"' in rule["2"]


def test_without_a_chart_command_the_table_stands_in():
    """The connector has no chart command; "if it fails" alone left that
    door with no instruction."""
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert "; else, or if it fails, a table of" in rule["7"]


def test_the_money_left_lead_counts_the_saving_inside_it():
    """Round-3 judge: the lead used what renting leaves to live on while its
    chart showed money left, against the ruling that money left counts the
    planned saving inside it. The table's year-1 cell says renting's money
    left with the saving named inside it ("$2,600 after saving $1,500"), and
    the answer quotes the cell."""
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert "breathing room" not in rule["5"] and "$G" not in rule["5"]
    assert "cells verbatim" in rule["5"]
    raw = _raw(TIGHT)
    raw["house"]["annual_maintenance_rate"] = 0.006
    raw["wait"]["monthly_saving"] = 2_500
    raw["sources"]["wait.monthly_saving"] = "user"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    stretch = doc["series"]["stretch"]
    renting, buy_now = stretch["renting"], stretch["buy_now"]
    # rev-r5 D3: a stated saving above the gap to buying now
    assert renting["saving"] > renting["money_left"] - buy_now["money_left"] > 0
    rows = {r["option"]: r for r in doc["ranking"]["rows"]}
    # what is left to live on once the saving is put aside, the saving named
    assert rows["rent"]["cells"][2] == (f"${renting['left_to_live_on']:,.0f} (after putting "
                                        f"${renting['saving']:,.0f} aside)")
    assert rows["house"]["cells"][2] == f"${buy_now['money_left']:,.0f}"


def test_the_year_after_the_purchase_states_buying_nows_room_that_same_year():
    doc = run_document(_raw(TIGHT), today=TODAY)
    left, wait = doc["series"]["money_left"], doc["series"]["stretch"]["wait"]
    assert wait["buy_now_money_left"] == left["buy_now"][wait["year"] - 1]
    assert wait["money_left"] == left["wait"][wait["year"] - 1]
    # judge round 7 (J6): renting's own room in the settled year, beside
    # buying now's; renting saves nothing there ($4,999 against $3,229)
    assert wait["rent_money_left"] == left["rent"][wait["year"] - 1] == 4_999
    assert left["of_which_saving"][wait["year"] - 1] == 0


def test_a_stated_saving_leaves_less_to_live_on_than_the_room():
    raw = _raw(TIGHT)
    raw["wait"]["monthly_saving"] = 1_000
    raw.setdefault("sources", {})["wait.monthly_saving"] = "user"
    series = run_document(raw, today=TODAY, monte_carlo=False)["series"]
    renting = series["stretch"]["renting"]
    assert renting["saving"] == 1_000
    assert renting["left_to_live_on"] == series["money_left"]["wait"][0] - 1_000


def test_renting_states_its_own_share_of_income_beside_buying_nows():
    """Round-2 trials 2026-12-07: the stretch named buying now's and the
    wait's share of income, and renting's was the assistant's sum."""
    raw = _raw(TIGHT)
    stretch = run_document(raw, today=TODAY, monte_carlo=False)["series"]["stretch"]
    renting = stretch["renting"]
    assert renting["housing_share"] == round(12 * raw["rent"]["monthly_rent"]
                                             / raw["income"]["annual_income"], 4) == 0.255
    assert renting["threshold"] == stretch["buy_now"]["threshold"]
    del raw["income"]["monthly_take_home"], raw["sources"]["income.monthly_take_home"]
    renting = run_document(raw, today=TODAY, monte_carlo=False)["series"]["stretch"]["renting"]
    assert renting == {"housing_share": 0.255, "threshold": stretch["buy_now"]["threshold"]}


def test_without_a_take_home_there_is_nothing_to_live_on_to_state():
    stretch = run_document(_raw(COMFORTABLE), today=TODAY)["series"]["stretch"]
    assert "renting" not in stretch and "buy_now_money_left" not in stretch["wait"]
    assert "rent_money_left" not in stretch["wait"]


def test_a_purchase_that_keeps_money_invested_is_disclosed():
    """Round-3 judge: buying later put under 10% down and kept a sum
    invested, and the answer never said so. Rule 6 quotes the engine's line
    that says both (judge round 8, item 6; tests/test_judge8_flow.py)."""
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    assert "ranking.down_line" in rule["6"] and rule["6"].endswith(" verbatim.")   # judge11 C4
    purchase = run_document(_raw(TIGHT), today=TODAY, monte_carlo=False)["series"][
        "wait_build"]["purchase"]
    assert purchase["stays_invested"] > 0 and 0 < purchase["down_share"] < 0.2


def test_a_guessed_maintenance_rate_broken_even_gets_its_own_row():
    """Round-3 judge: one answer typed maintenance at 0.6% unlabelled, and
    at another trial's 1% the verdict flipped to renting. The old guesses
    part kept maintenance among its three (retired 2026-12-09); upkeep is a
    minor default the table leaves out, unless the intake broke even on it
    because it moves the verdict: then it has a row, its flip in it."""
    raw = _raw(TIGHT)
    assert raw["sources"]["house.annual_maintenance_rate"] == "assistant"
    # judge10 T3: every guess has a row; its flip only once broken even
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (row,) = [r for r in rows if "house.annual_maintenance_rate" in r["keys"]]
    assert row["source"] == "my guess" and row["if_different"] is None
    rows = run_document(raw, today=TODAY, monte_carlo=False,
                        break_evens=["house.annual_maintenance_rate"])["ranking"]["numbers"]
    (row,) = [r for r in rows if "house.annual_maintenance_rate" in r["keys"]]
    assert row["figure"] == "1.00% of the price a year" and row["source"] == "my guess"
    assert row["if_different"].startswith(
        "below 0.98% of the price a year: buying now is clearly the cheapest; ")   # coarsened


def test_the_insurance_floor_is_named_only_for_a_line_sourced_from_its_anchor():
    """rev-r3 D3: the engine applies no insurance figure of its own; its
    home_insurance.* anchor (an all-household average, a floor) reaches a run
    only through a line declared anchor:home_insurance.<province>. Rule 7's
    clause is conditioned on that declaration, and the declaration is one the
    loader takes (by line name) and the document echoes; the tight
    household's $1,400 is the user's quote, which no rule calls a floor."""
    rule = {l[0]: l for l in _answer().splitlines() if re.match(r"\d\. ", l)}
    # judge round 5 (item 7) capped rule 7 at three guesses in all; the
    # clause left with the cap, and the anchor's own unit says it, in the
    # fine print and housing_source: "a floor, not a typical premium"
    assert "insurance" not in rule["7"]
    from hde.anchors import ANCHORS
    assert "a floor, not a typical premium" in ANCHORS["home_insurance.qc"].unit
    raw = _raw(TIGHT)
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert not any(a.startswith("home_insurance.")
                   for a in doc["assumptions"]["sources"]["anchor"].values())
    raw["house"]["other_recurring_costs"][2]["annual_amount"] = 813
    raw["sources"]["house.other_recurring_costs.home_insurance.annual_amount"] = (
        "anchor:home_insurance.qc")
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert doc["assumptions"]["sources"]["anchor"][
        "house.other_recurring_costs.home_insurance.annual_amount"] == "home_insurance.qc"


def test_the_lead_reads_renting_and_buying_later_only_beside_a_wait():
    """rev-r3 D5: with a take-home and no wait, a renting clause ("$M, of
    which $S goes to savings") invited an invented saving. The table carries
    a saving and a buying-later row only beside the wait that builds them."""
    raw = _raw(TIGHT)
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    series, ranking = doc["series"], doc["ranking"]
    assert "money_left" in series and set(series["stretch"]) == {"binds", "buy_now"}
    assert "money_left" in series["stretch"]["buy_now"]
    assert [r["label"] for r in ranking["rows"]] == ["Buying now", "Renting"]
    assert all(r["saving_y1"] == 0 and "saving" not in r["cells"][2] for r in ranking["rows"])
    assert ranking["settled_year"] is None and len(ranking["columns"]) == 3
