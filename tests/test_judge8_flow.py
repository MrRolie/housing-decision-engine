"""Judge round 8's flow items. With no quote the rate is a guess the
answer names (item 1); an FHSA amount the user never gave is left out, so
its warning and its closing question stay (item 2). Each pointer is read
off a run where the flow points at the engine, so it can fail."""
from __future__ import annotations

import datetime
from pathlib import Path

import yaml

from hde import connector_work as work
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _rule(n):
    return next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith(f"{n}. "))


def _intake():
    return work.answer_flow_section("Before calling housing_compare")


def test_a_default_the_user_gave_no_figure_for_fills_the_guesses():
    """Item 1: D left the rate (a bank average, no quote) out of part 7, the
    input its verdict moved on most, because rule 7 took only figures the
    answer typed."""
    # judge round 9 (item 1): defaults with no user figure are guesses; the
    # rate with no quote and a renewal at the same figure are one. The
    # friend's voice (2026-12-09): the engine's table holds both, one row
    # for the rate and its renewal, a row for a default nobody typed
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(
        encoding="utf-8"))
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=raw["house"]["mortgage_rate"])
    raw["sources"].update({"house.mortgage_rate": "assistant",
                           "house.mortgage_renewal_years": "assistant",
                           "house.mortgage_renewal_rates": "assistant"})
    del raw["rent"]["rent_escalation_rate"], raw["sources"]["rent.rent_escalation_rate"]
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (rate,) = [r for r in rows if "house.mortgage_rate" in r["keys"]]
    assert rate["figure"] == ("4.50% (a typical bank rate), now and at renewal, also used for "
                              "buying later")
    assert rate["source"] == "my guess"
    assert "house.mortgage_renewal_rates" in rate["keys"]
    (rent,) = [r for r in rows if "rent.rent_escalation_rate" in r["keys"]]
    assert rent["source"] in ("a standard planning figure", "a published figure")


def test_the_rate_with_no_quote_gets_its_flip_so_it_can_be_ranked():
    """The ranking reads the flips; rule 5 runs the starting rate when it is
    no quote, and the engine solves it beside a wait."""
    assert "Break even on every guess you typed" in _intake()
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(
        encoding="utf-8"))
    doc = run_document(raw, today=TODAY, monte_carlo=False,
                       break_evens=["house.mortgage_rate"])
    (entry,) = doc["break_evens"]
    assert entry["cheapest_changes"]["steps"]["above"]


def test_an_fhsa_amount_never_given_is_left_out():
    """Item 2: a typed 0 the user never gave hid the "wait FHSA:" warning and
    the closing question (engine side: tests/test_wait_fhsa.py)."""
    line = next(l for l in _intake().splitlines() if l.startswith('- "No idea"'))
    assert "an FHSA amount not given: leave the key out" in line


# --- item 6: why buying later puts so little down ---------------------------------------

def _tight():
    return yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))


def test_buying_laters_small_down_payment_is_explained_in_one_line():
    """Judge round 8, item 6: buying later's down payment read as a slip
    (7.41% after three years of saving); one line says it is buying now's
    share and the rest of the savings stays invested, the purchase's own
    figures."""
    doc = run_document(_tight(), today=TODAY, monte_carlo=False)
    purchase = doc["series"]["wait_build"]["purchase"]
    assert purchase["stays_invested"] > 0
    assert doc["ranking"]["wait_down_line"] == (
        f"Saving then buying keeps the same {100 * purchase['down_share']:.2f}% down; "
        f"the extra "
        f"${purchase['stays_invested']:,} stays invested, not put down, which is why its money "
        f"left each month differs.")                       # judge12 J6: one fixed sentence
    assert _rule(6).endswith("ranking.down_line verbatim.")   # judge11 C4
    # the clause names a column: with no take-home the table has none, nor the clause
    no_take_home = _tight()
    del no_take_home["income"]["monthly_take_home"]
    no_take_home["sources"].pop("income.monthly_take_home", None)
    ranked = run_document(no_take_home, today=TODAY, monte_carlo=False)["ranking"]
    assert not any("Left each month" in c for c in ranked["columns"])
    assert ranked["wait_down_line"].endswith(" stays invested."), ranked["wait_down_line"]
    # "the same share as buying now": buying now's own down payment over its price
    from hde.config import load_config_dict
    spec = load_config_dict(_tight())
    assert purchase["down_share"] == round(spec.house.down_payment / spec.house.initial_value, 4)
    assert "stays_invested" not in _rule(6)


def test_an_all_cash_wait_says_so_and_a_wait_that_never_buys_says_nothing():
    import dataclasses
    from hde.config import load_config_dict
    from hde.deterministic import compute_deterministic
    from hde.series import wait_down_line
    raw = _tight()
    house = raw["house"]
    for key in ("cash_available", "mortgage_rate", "mortgage_term_years", "mortgage_insurance"):
        house.pop(key, None)
    house.update(initial_value=250_000, all_cash=True)
    raw["rent"]["invested_down_payment"] = 200_000
    raw["tax"]["renter_capital"] = {"tfsa": 200_000}
    raw.pop("sources")
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    stays = doc["series"]["wait_build"]["purchase"]["stays_invested"]
    assert doc["ranking"]["wait_down_line"] == (
        f"Saving then buying pays the whole price in cash; the extra ${stays:,} stays invested.")
    spec = load_config_dict(_tight())
    det = compute_deterministic(spec)
    assert wait_down_line(spec, det).startswith("Saving then buying keeps the same ")
    never = dataclasses.replace(det.wait_central, record=dataclasses.replace(
        det.wait_central.record, purchase_year=None))
    assert wait_down_line(spec, dataclasses.replace(det, wait_central=never)) is None
    spent = dataclasses.replace(det.wait_central, record=dataclasses.replace(
        det.wait_central.record, excess=0.4))
    assert wait_down_line(spec, dataclasses.replace(det, wait_central=spent)) == (
        "Saving then buying keeps the same 8.85% down as buying now.")


def test_with_no_line_the_ranking_carries_no_key(monkeypatch):
    import hde.series
    monkeypatch.setattr(hde.series, "wait_down_line", lambda spec, det, futures=False, monthly=True: None)
    assert "wait_down_line" not in run_document(_tight(), today=TODAY, monte_carlo=False)["ranking"]


# --- items 4, 6 and 7: what the flow says -------------------------------------------------

def _head():
    return work.answer_flow().split("\n## ", 1)[0]


def _opener():
    return work.answer_flow_section("The answer").split("\n1. ", 1)[0]


def test_the_not_advice_line_is_quoted_whole_in_every_reply():
    """Item 7: C paraphrased it."""
    assert "the not-advice line, verbatim, opens every reply" in _head()
    assert _rule(1) == "1. The not-advice line."


def test_floor_is_banned_and_given_its_plain_word():
    """Item 7: the home-insurance warning says "a floor", a banned word; its
    clause needs a plain one."""
    opener = _opener()
    ban = opener[opener.index("Never say"):].split(".")[0]
    assert '"floor"' in ban and "a low figure" not in ban      # the plain word is not banned
    assert 'Say "a low figure" for "floor".' in opener


def test_a_rate_is_said_as_quoted_unless_typed_effective():
    """Item 6: one rate form in what the user reads."""
    # judge round 9 (item 5): "quoted" on mortgage rates only
    assert '"effective" on rates typed so' in _opener()


def test_renewal_runs_as_a_break_even_and_every_plain_line_is_quoted():
    """Item 4: C ran renewal as a sweep, which had no plain line, and
    reworded its flip."""
    # the friend's voice (2026-12-09): the table's cells come from the
    # break-evens alone, quoted as the engine wrote them
    assert "Break even on every guess you typed" in _intake()
    assert "cells verbatim" in _rule(3)
    assert "a sweep's flip sentence" not in work.answer_flow_section("The answer")


def test_each_warning_clause_keeps_its_figure_point_and_direction():
    """Item 7: D's rent line lost its Québec-lease point and its direction."""
    assert "a clause from its [warning] line, figure, point and direction kept" in _rule(8)


def test_the_closing_line_may_ask_two_things_in_one_sentence():
    """Item 7: the first-home question when it is unknown, beside the FHSA
    amount; one sentence, at most two questions."""
    rule = _rule(9)
    assert "then one sentence, only:" in rule
    assert '"is this your first home?" if the First home row\'s source isn\'t "you"' in rule
    assert 'when a warning begins "wait FHSA:", how much a year goes into the FHSA' in rule


def test_a_guess_whose_flip_is_quoted_takes_its_direction_from_it():
    """D said "below 3.78%, buying after year 3 beats renting" and then "an
    actual quote below this would favour buying"."""
    # the friend's voice (2026-12-09): a guess with a cell takes its
    # direction from the cell; one without says which plan a higher figure
    # favours
    assert ('a guess with no "If it\'s different": which plan a higher figure favours'
            in _rule(3))


def test_the_quebec_credit_rides_the_one_todays_money():
    """D's "Counted for you:" line stood alone after the guesses."""
    # the friend's voice (2026-12-09): the engine's method line says the
    # credit by plan beside "today's dollars" (tests/test_judge7_flow.py)
    assert "ranking.method_line verbatim" in _rule(4)
    assert "Counted for you" not in work.answer_flow_section("The answer")
