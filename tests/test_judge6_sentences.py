"""Judge round 6 (2026-12-08): the assistant rewrote engine sentences and lost
their scope and their comparison. Trial C said "below 1.98% renting is
cheapest" three times where the 20%-down plan, which the verdict does not
rank, was cheaper still, and quoted three sweep margins against the wrong
option. The engine prints the scope in plain words and names the option
each margin is measured against; the flow says to quote them verbatim.
"""
from __future__ import annotations

import copy as _copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
SCOPE = ("of the three plans ranked (house, rent and wait; the 20%-down plan is not "
         "ranked), ")


def _raw():
    raw = yaml.safe_load((REPO / TIGHT).read_text(encoding="utf-8"))
    raw["house"]["mortgage_renewal_years"] = 5
    raw["house"]["mortgage_renewal_rates"] = [0.045]
    raw["sources"]["house.mortgage_renewal_years"] = "assistant"
    raw["sources"]["house.mortgage_renewal_rates"] = "assistant"
    return raw


@pytest.mark.parametrize("key", ["house.value_growth_rate", "house.annual_maintenance_rate",
                                 "house.mortgage_renewal_rates=0.02:0.10"])
def test_a_flip_beside_the_20_down_plan_says_its_scope_in_plain_words(key):
    doc = run_document(_raw(), today=TODAY, monte_carlo=False, break_evens=[key])
    (entry,) = doc["break_evens"]
    assert doc["series"]["wait_build"]["twenty_down"]
    changes = entry["cheapest_changes"]
    if "lead_steps" in changes:
        # the lead's words (trial 15 A K3): the plans in the table's names
        assert changes["sentence"].startswith(
            "of the three plans ranked (buying now, renting and saving then buying; the "
            "20%-down plan is not ranked), at this run's "), changes["sentence"]
    else:
        raise AssertionError(("no lead steps", key, changes["sentence"]))


def test_without_the_20_down_plan_the_scope_is_every_option():
    raw = _raw()
    raw["house"]["annual_maintenance_rate"] = 0.006    # 20% down only in year 4 ...
    raw["years"] = 4                                    # ... past this horizon
    doc = run_document(raw, today=TODAY, monte_carlo=False,
                       break_evens=["house.value_growth_rate"])
    assert "twenty_down" not in doc["series"]["wait_build"]
    (entry,) = doc["break_evens"]
    assert entry["cheapest_changes"]["sentence"].startswith("of every plan, at this run's ")


def test_every_sweep_margin_names_the_option_it_is_measured_against():
    doc = run_document(_raw(), today=TODAY, monte_carlo=False,
                       sweeps=["house.value_growth_rate=0.0,0.021,0.04"])
    rows = doc["sweeps"][0]["rows"]
    assert len(rows) == 3
    for row in rows:
        assert (f"best {row['best']} by ${row['margin_pv']:,.0f} over {row['runner_up']} "
                f"({row['margin_frac']:.1%} of {row['best']} PV)") in row["sentence"]


def test_the_flow_quotes_the_engines_flip_cells_verbatim():
    """The flip sentences were quoted verbatim (judge round 6); the friend's
    voice (2026-12-09) quotes the engine's "If it's different" cell built
    from the same break-even, and no longer restates the sentence."""
    item = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("3. "))
    assert "cells verbatim" in item
    assert "cheapest_changes.plain" not in work.answer_flow_section("The answer")


def _unpriced(doc):
    return [w for w in doc["warnings"] if ": unpriced — at the minimum qualifying rate" in w]


def _lender(doc):
    (line,) = [w for w in doc["warnings"] if w.startswith("lender test: ")]
    return line


def _shares(doc):
    stretch = doc["series"]["stretch"]
    return stretch["buy_now"]["stress_share"], stretch["wait"]["stress_share"]


def test_one_lender_sentence_covers_both_plans():
    """Judge round 6, item 3: 51.7% at the test rate read as a number to note,
    so above CMHC's 39% cap the engine says what it means. Judge round 7
    (J8): one sentence for both plans, not a clause on each line; it carries
    no anchor or config name (rev-r8 S3)."""
    doc = run_document(_raw(), today=TODAY, monte_carlo=False)
    now, later = _shares(doc)
    assert now > 0.39 and later > 0.39
    # judge round 8, item 5: in plain words, no "CMHC" or "cap"
    assert _lender(doc) == (
        f'lender test: a lender checks you at 6.50%: buying now would take '
        f'{now:.1%} of your income, saving then buying {later:.1%}. An insured loan '
        f"is held to 39%, so a lender may say no to either. The comparison leaves this test out, "
        f'which flatters buying now and saving then buying.')   # judge10 T5
    assert "CMHC" not in _lender(doc) and "cap" not in _lender(doc)
    lines = _unpriced(doc)
    assert len(lines) == 2                      # buying now, and the wait's loan
    for line in lines:
        assert "39%" not in line and "approve" not in line and "would rule" not in line
        assert line.endswith("[income.affordability_threshold].")


def test_an_uninsured_loan_is_not_told_cmhcs_cap_applies():
    """rev-r7 L2: CMHC's 39% cap governs insured loans; for an uninsured one
    it is the line lenders commonly use, and the sentence says which."""
    raw = _raw()
    raw["house"]["cash_available"] = 200_000           # 30% down: uninsured
    raw["rent"]["invested_down_payment"] = 200_000
    raw["income"]["annual_income"] = 90_000
    if "tax" in raw and "renter_capital" in raw["tax"]:
        raw["tax"]["renter_capital"] = {"tfsa": 200_000}
        for key in [k for k in raw["sources"] if k.startswith("tax.renter_capital.")]:
            raw["sources"].pop(key)
        raw["sources"]["tax.renter_capital.tfsa"] = "user"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    stretch = doc["series"]["stretch"]
    assert not stretch["buy_now"]["insured"] and not stretch["wait"]["insured"]
    line = _lender(doc)
    assert "insured" not in line and "CMHC" not in line
    assert line.endswith(". Lenders usually stop near 39%, so a lender may say no to either. The "
                         'comparison leaves this test out, which flatters buying now and saving '
                         'then buying.')


def test_under_the_cap_the_run_cannot_say():
    raw = _raw()
    raw["income"]["annual_income"] = 260_000
    raw["income"]["monthly_take_home"] = 14_000
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert all(share <= 0.39 for share in _shares(doc))
    line = _lender(doc)
    assert "say no" not in line
    assert line.endswith(". An insured loan is held to 39%; both are under it, so this run "
                         "cannot say how a lender would rule on you.")


def _loads():
    from hde.config import load_config_dict
    from hde.deterministic import compute_deterministic
    from hde.unpriced import qualifying_loads
    raw = _raw()
    spec = load_config_dict(_copy.deepcopy(raw))
    loads = qualifying_loads(spec, compute_deterministic(spec), raw)
    now = next(l for l in loads if l.option != "wait")
    later = next(l for l in loads if l.option == "wait")
    return now, later, spec


def test_the_lender_sentence_names_mixed_verdicts_rates_and_lines():
    import dataclasses
    from hde.unpriced import lender_sentence
    now, later, spec = _loads()
    under = dataclasses.replace(later, qualifying_ratio_year1=0.30)
    assert lender_sentence([now, under], spec).endswith(
        '. An insured loan is held to 39%, so a lender may say no to buying now; this run '
        "cannot say how one would rule on the other. The comparison leaves this test out, "
        'which flatters buying now.')   # judge10 T5: only the plan above the line
    other = dataclasses.replace(later, qualifying_quoted=0.0655, insured=False)
    line = lender_sentence([now, other], spec)
    assert line.startswith('lender test: a lender checks buying now at 6.50% and '
                           'saving then buying at 6.55%: buying now would take ')
    assert line.endswith(". Lenders usually stop near 39%, and an insured loan is held to "
                         "it, so a lender may say no to either. The comparison leaves this test "
                         'out, which flatters buying now and saving then buying.')
    assert lender_sentence([now], spec).endswith(
        "of your income. An insured loan is held to 39%, so a lender may say no to it. The "
        'comparison leaves this test out, which flatters buying now.')
    # nothing above the line: nothing flattered
    assert "flatters" not in lender_sentence(
        [dataclasses.replace(now, qualifying_ratio_year1=0.30)], spec)
    # one figure in two forms is two rates, each said in its own
    eff = dataclasses.replace(later, qualifying_quoted=now.qualifying_quoted,
                              compounding="effective_annual")
    assert lender_sentence([now, eff], spec).startswith(
        'lender test: a lender checks buying now at 6.50% and saving then buying at '
        '6.50% effective: ')
    assert lender_sentence([], spec) is None
    # rev-r9 L2: with both kinds priced every plan is named by its kind
    # (tests/test_plan_names.py renders it); with one, a fabricated condo
    # load reads as the one kind's "buying now", so it is set on a spec that
    # prices a condo too
    condo = dataclasses.replace(now, option="condo")
    both = dataclasses.replace(spec, condo=spec.house)
    assert lender_sentence([later, now, condo], both).startswith(
        'lender test: a lender checks you at 6.50%: buying the house now would take ')
    assert lender_sentence([later, now, condo], both).endswith(
        ". An insured loan is held to 39%, so a lender may say no to any of them. The "
        'comparison leaves this test out, which flatters buying the house now, buying the condo '
        'now and saving then buying the house.')


def test_every_sentence_the_flow_quotes_verbatim_keeps_its_ban_list():
    """rev-r8 S3: the answer quotes some engine sentences verbatim (rule 5's
    flips, rule 6's lender test and 20%-down sentence); the flow's own ban
    list — read from the flow, so the two cannot drift — holds for each."""
    import re
    from hde.anchors import ANCHORS
    from hde.break_even import solve_break_even
    from hde.sweep import run_sweep
    rules = work.answer_flow_section("The answer")
    banned = re.findall(r'"([^"]+)"', rules[rules.index("Never say"):].split(".")[0])
    assert {"PV", "GDS", "floor", "tie band"} <= set(banned)
    raw = _raw()
    doc = run_document(_copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    quoted = [_lender(doc), doc["ranking"]["twenty_down_line"], doc["ranking"]["wait_down_line"],
              solve_break_even(_copy.deepcopy(raw), "house.value_growth_rate")
              ["cheapest_changes"]["sentence"],
              *(change["plain"] for change in run_sweep(
                  _copy.deepcopy(raw), "house.value_growth_rate", [0.0, 0.02, 0.04],
                  monte_carlo=False)["lead_changes"])]
    assert len(quoted) >= 4
    for sentence in quoted:
        for word in banned:
            assert word not in sentence, (word, sentence)
        assert "[" not in sentence and not re.search(r"\b[a-z_]+\.[a-z_]+\b", sentence), sentence
        assert not any(name in sentence for name in ANCHORS), sentence


def test_the_stretch_carries_the_cap_sentence():
    item = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("6. "))
    # the friend's voice (2026-12-09): the causes part, then the squeeze as
    # "The catch" and the two down-payment lines
    assert item.endswith('then the lender-test warning, unlabelled; "The catch": '
                         'ranking.squeeze_line; then ranking.down_line verbatim.')


def _insurance(amount, source=None, province=None):
    """The tight household's insurance line at `amount`: uncited (None, as the
    round-6 trials typed it), or declared with `source`; in `province` when
    given."""
    raw = _raw()
    if province is not None:
        raw["province"] = province
    line = next(c for c in raw["house"]["other_recurring_costs"] if c["name"] == "home_insurance")
    line["annual_amount"] = amount
    raw["sources"].pop("house.other_recurring_costs", None)
    # judge11 C3: a block naming the person's figures lists every one, so the
    # other lines stay theirs, and an uncited line is a config with no block
    raw["sources"].update({f"house.other_recurring_costs.{n}.annual_amount": "user"
                           for n in ("municipal_tax", "school_tax")})
    if source is not None:
        raw["sources"]["house.other_recurring_costs.home_insurance.annual_amount"] = source
    else:
        raw.pop("sources")
    return [w for w in run_document(raw, today=TODAY, monte_carlo=False)["warnings"]
            if w.startswith("house: home insurance $")]


def test_an_uncited_insurance_amount_equal_to_the_anchor_is_said_to_be_a_floor():
    """Judge round 6, item 7: an $813 line typed without citing
    home_insurance.qc drew no warning; the same figure is the same floor."""
    said = _insurance(813)
    assert said == ["house: home insurance $813/yr is the all-household average "
                    "(home_insurance.qc), renters counted at $0 — a floor, not a typical "
                    "premium; a real quote raises owning costs (toward buying)"]
    assert _insurance(813, "anchor:home_insurance.qc") == said      # once, either way
    assert _insurance(813, "assistant") == said
    assert _insurance(1_400) == []


BORROWED = ("house: home insurance $813/yr is Québec's all-household average "
            "(home_insurance.qc), borrowed for a house in Ontario, whose own is $1,053 "
            "(home_insurance.on); renters counted at $0 — a floor, not a typical premium; "
            "a real quote raises owning costs (toward buying)")


def test_an_ontario_house_at_quebecs_average_is_told_it_borrows_it():
    """rev-r7 L5: an Ontario house at $813 was told only "home_insurance.qc";
    the warning now says in plain words that the figure is Québec's average,
    borrowed, and names Ontario's own. At Ontario's own figure the sentence
    is the in-province one."""
    assert _insurance(813, province="ON") == [BORROWED]
    assert _insurance(813, "anchor:home_insurance.qc", province="ON") == [BORROWED]
    assert _insurance(1_053, province="ON") == [
        "house: home insurance $1,053/yr is the all-household average "
        "(home_insurance.on), renters counted at $0 — a floor, not a typical "
        "premium; a real quote raises owning costs (toward buying)"]


def test_a_province_with_no_average_of_its_own_says_so():
    raw = _raw()
    raw["province"] = "other"
    raw["house"]["land_transfer_tax"] = {"brackets": [{"up_to": 200_000, "rate": 0.01},
                                                       {"rate": 0.02}]}
    raw["sources"].pop("house.land_transfer_tax")
    raw["sources"]["house.land_transfer_tax.brackets"] = "assistant"
    line = next(c for c in raw["house"]["other_recurring_costs"] if c["name"] == "home_insurance")
    line["annual_amount"] = 813
    raw.pop("sources")   # judge11 C3: an uncited line is a config with no sources block
    said = [w for w in run_document(raw, today=TODAY, monte_carlo=False)["warnings"]
            if w.startswith("house: home insurance $")]
    assert said == ["house: home insurance $813/yr is Québec's all-household average "
                    "(home_insurance.qc), borrowed for a house outside Québec, with no average "
                    "of its own registered; renters counted at $0 — a floor, not a typical premium; "
                    "a real quote raises owning costs (toward buying)"]


def test_with_no_province_the_figure_is_not_called_borrowed():
    """No province stated (no wait, no insured loan, an explicit transfer
    schedule): the engine does not know where the house is, so it calls the
    figure nobody's borrowing."""
    raw = _raw()
    raw.pop("province")
    raw.pop("wait")
    for key in [k for k in raw["sources"] if k == "province" or k.startswith("wait")]:
        raw["sources"].pop(key)
    raw["house"]["mortgage_insurance"] = "none"
    raw["house"]["land_transfer_tax"] = {"brackets": [{"up_to": 200_000, "rate": 0.01},
                                                       {"rate": 0.02}]}
    raw["sources"].pop("house.land_transfer_tax")
    raw["sources"]["house.land_transfer_tax.brackets"] = "assistant"
    line = next(c for c in raw["house"]["other_recurring_costs"] if c["name"] == "home_insurance")
    line["annual_amount"] = 813
    raw.pop("sources")   # judge11 C3: an uncited line is a config with no sources block
    said = [w for w in run_document(raw, today=TODAY, monte_carlo=False)["warnings"]
            if w.startswith("house: home insurance $")]
    assert said == _insurance(813)        # the in-province sentence, as for Québec


def test_the_users_own_quote_equal_to_the_anchor_is_their_figure():
    """The user's own quote is their figure, not the floor, even at the
    anchor's amount (tests/test_anchors.py pins the same for a declared leaf);
    the whole block declared theirs counts too."""
    assert _insurance(813, "user") == []
    raw = _raw()   # the example declares house.other_recurring_costs: user
    line = next(c for c in raw["house"]["other_recurring_costs"] if c["name"] == "home_insurance")
    line["annual_amount"] = 813
    assert not [w for w in run_document(raw, today=TODAY, monte_carlo=False)["warnings"]
                if w.startswith("house: home insurance $")]


# --- the flow: items 5 and 8 -------------------------------------------------

def _intake_line():
    intake = work.answer_flow_section("Before calling housing_compare")
    return next(l for l in intake.splitlines() if "At most four questions" in l)


def test_a_household_at_home_is_asked_when_it_would_move_out():
    """Judge round 6 (item 5): the bare noun "move-out year" beside the quoted
    saving question went unasked in one trial; the year is a quoted question,
    asked whenever the user lives with family."""
    at_home = _intake_line().split("(living with family:", 1)[1].split(")", 1)[0]
    assert '"when would you move out?" (rent.move_out_year)' in _intake_line()
    assert '"when would you move out?"' in at_home


def test_every_reply_opens_with_the_not_advice_line():
    """Judge round 6 (item 8): one intake reply put the not-advice sentence at
    the end of its first paragraph. The flow's head, which the intake is
    written from, says every reply opens with it."""
    head = work.answer_flow().split("\n\n", 1)[0]
    assert "the not-advice line, verbatim, opens every reply" in head
    assert "never a recommendation" in head


def test_a_no_source_figure_counts_within_the_three_guesses():
    """Judge round 6 (item 8): three guesses plus a "no source for X" line made
    four. The "no source" clause belongs to the three figures, ahead of where
    the rest go."""
    # the friend's voice (2026-12-09): the table of numbers holds the guesses,
    # and the "no source" clause rides the guess's own row
    rule = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("3. "))
    assert 'after "my guess", a few words on why ("no source for X" where nothing backs it)' in rule
    assert work.answer_flow_section("The answer").count("no source for X") == 1


def test_what_would_flip_it_keeps_the_two_nearest_and_points_at_the_rest():
    """Judge round 6, length ruling (b): the two nearest flips, then "more in
    the fine print" (the read-back lists them all). Judge round 9: one each
    way, and the engine's plain line says "more in the fine print" itself
    (item B), so the flow no longer does (it printed twice)."""
    # the friend's voice (2026-12-09): each row's cell holds the nearest
    # flip each way (tests/test_friend_voice.py); the rest are asked for
    rule = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("3. "))
    # rev-r14: the "ask to see them all" offer merged into part 9's fine print
    assert "fine print" not in rule and "ask to see them all" not in rule
    assert "If any is off, say so and I'll rerun it." in rule


# --- rev-r6 D2-D4: a household at home -----------------------------------------

def _at_home_moving_in_year_2():
    """rev-r6's case: living with family, moving out after year 1 into a
    $2,100 apartment, waiting four years."""
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    raw["rent"].update(move_out_year=1, reset_to_monthly_rent=2_100)
    raw["wait"]["years"] = 4
    return raw


def test_the_stretch_quotes_renting_s_share_after_the_move_beside_year_1():
    """rev-r6 D2: year 1 at home is 5% of income while the breach warning says
    rent passes 32% from the move; rule 6 quotes both shares."""
    doc = run_document(_at_home_moving_in_year_2(), today=TODAY, monte_carlo=False)
    renting = doc["series"]["stretch"]["renting"]
    assert renting["housing_share"] < 0.10 < 0.32 < renting["after_move_out"]["housing_share"]
    assert any(w.startswith("affordability: rent housing cost exceeds 32% of income in years [2,")
               for w in doc["warnings"])
    # the friend's voice (2026-12-09) has no stretch part: the breach after
    # the move is said whole, as its warning
    (note,) = [n for w, n in zip(doc["warnings"], doc["warning_notes"])
               if w.startswith("affordability: rent ")]
    assert note == {"covered_by": "none"}


def test_the_lender_sentence_is_covered_by_the_stretch_that_quotes_it():
    doc = run_document(_raw(), today=TODAY, monte_carlo=False)
    index = next(i for i, w in enumerate(doc["warnings"]) if w.startswith("lender test: "))
    assert doc["warning_notes"][index] == {"covered_by": "causes"}


@pytest.mark.parametrize("ratio, shown, side", [(0.3896, "38.96%", "under"),
                                                 (0.38996, "38.996%", "under"),
                                                 (0.3904, "39.04%", "above"),
                                                 (0.385, "38.5%", "under"),
                                                 (0.4234, "42.3%", "above")])
def test_a_share_at_the_line_prints_the_decimals_that_separate_it(ratio, shown, side):
    """rev-r9 L7: "39.0% … under the 39% line" read as a contradiction, and
    a 39.04% share rounded to 39.0 was called under it. The side is read off
    the unrounded share, and a share that one decimal would print as the line
    takes the fewest more decimals that separate it."""
    import dataclasses
    from hde.unpriced import lender_sentence
    now, _, spec = _loads()
    line = lender_sentence([dataclasses.replace(now, qualifying_ratio_year1=ratio)], spec)
    assert f'buying now would take {shown} of your income. ' in line, line
    said = {"under": "; this is under it, so this run cannot say",
            "above": ", so a lender may say no to it."}
    assert said[side] in line and said[{"under": "above", "above": "under"}[side]] not in line, line


def test_a_one_element_ladder_is_its_one_figure():
    """A typed `mortgage_renewal_rates: [x]` is one renewal figure, as the
    loader reads it: it carried no lead steps, so its threshold said "house
    is cheapest at this run's value" beside an about-even lead and its row
    had no cell (trial 15 A K3). Its run is the scalar's, word for word;
    only the echo of what was typed keeps the list."""
    import json
    key = "house.mortgage_renewal_rates=0.02:0.10"
    listed = _raw()
    assert listed["house"]["mortgage_renewal_rates"] == [0.045]
    scalar = _raw()
    scalar["house"]["mortgage_renewal_rates"] = 0.045
    docs = [run_document(raw, today=TODAY, monte_carlo=False, break_evens=[key])
            for raw in (listed, scalar)]
    (echo,) = [e for e in docs[0]["assumptions"]["sources"]["assistant"]
               if e["key"] == "house.mortgage_renewal_rates"]
    assert echo["value"] == [0.045]
    echo["value"] = 0.045
    assert json.dumps(docs[0], sort_keys=True) == json.dumps(docs[1], sort_keys=True)
    changes = docs[0]["break_evens"][0]["cheapest_changes"]
    assert "lead_steps" in changes and "at this run's 4.50%: " in changes["sentence"]
    (row,) = [r for r in docs[0]["ranking"]["numbers"]
              if r["keys"] == ["house.mortgage_renewal_rates"]]
    assert row["if_different"], row


def test_a_ladder_of_two_rates_stays_a_ladder():
    """Only one figure is one figure: a ladder of two renewal rates is no
    value on the axis, so no run's own rate is said for it."""
    from hde.sweep import base_value
    raw = _raw()
    raw["house"]["mortgage_renewal_rates"] = [0.045, 0.05]
    assert base_value(raw, "house.mortgage_renewal_rates") == [0.045, 0.05]
    raw["house"]["mortgage_renewal_rates"] = [0.045]
    assert base_value(raw, "house.mortgage_renewal_rates") == 0.045
