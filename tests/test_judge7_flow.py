"""Judge round 7's flow items: the intake asks a Québec buyer whether it is a
first home (J4) and a first-home buyer how much a year goes into an FHSA
(J3); the table's last column names the year after buying later (J6); the
verdict gives a tie's margin as its reason, and each Québec first-time-buyer
credit the run counts is said by plan (J4); the 20%-down line is quoted
once (J10). Each phrase the flow points at is read off a
run, so the pointer can fail."""
from __future__ import annotations

import datetime
from pathlib import Path

import yaml

from hde import connector_work as work
from hde.run import run_document, run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _intake(part):
    line = next(l for l in work.answer_flow_section("Before calling housing_compare").splitlines()
                if l.startswith("- At most four questions"))
    return line.split(f"({part})", 1)[1].split(f"; ({part + 1})", 1)[0]


def _rule(n):
    return next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith(f"{n}. "))


def test_every_purchase_is_asked_if_it_is_a_first_home():
    """Ruled 2026-12-08: the FHSA is federal and Ontario has its own
    first-time refund, so the question is asked in every province, and the
    FHSA question in (3) hangs on its answer."""
    first = _intake(1)
    assert '"is this your first home?" (first_time_buyer)' in first
    assert "Québec" not in first


def test_an_ontario_first_home_moves_the_price_the_question_learns():
    """An Ontario intake: the answer to "first home?" is worth asking there,
    since the engine applies Ontario's refund on it."""
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_comfortable.yaml").read_text(
        encoding="utf-8"))
    assert raw["province"] == "ON"
    costs = {}
    for first in (False, True):
        raw["house"]["first_time_buyer"] = first
        raw["sources"]["house.first_time_buyer"] = "user"
        run = run_pipeline(raw, today=TODAY, monte_carlo=False)
        (costs[first],) = [l for l in run.read_back if l.startswith("house purchase costs:")]
    assert "first-time-buyer rebate $4,000" in costs[True]
    assert "first_time_buyer is false — up to $4,000 of rebate not applied" in costs[False]


def test_a_first_home_saving_is_asked_what_goes_into_an_fhsa():
    waiting = _intake(3)
    assert ('for a first home "how much a year into an FHSA?" '
            '(tax.fhsa.annual_contribution)') in waiting
    # the saving's own question still comes first, and cost_gap stays its default
    assert waiting.index("put aside each month") < waiting.index("FHSA")


def test_the_table_names_the_settled_year_its_last_column_reads():
    """J6, rebuilt: the year after buying later is the table's last column,
    the same year for every row, named in its header."""
    assert "ranking.columns as its header" in _rule(5)   # part 5 since 2026-12-09
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    ranking = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]
    assert ranking["columns"][-1] == f"Year {ranking['settled_year']}"
    assert all(len(r["cells"]) == len(ranking["columns"]) for r in ranking["rows"])


def test_a_tie_is_given_its_margin_as_the_reason():
    # the friend's voice (2026-12-09): the engine's lead says a tie's
    # reason itself ("so close that a small change in the numbers could
    # flip which one wins"); with no lead, the answer gives the margin
    rule = _rule(2)
    # judge10 R3: "in the same plain words" gave way to the flow's naming rule
    # judge11 coarsening: with no lead, the verdict in the lead's own two shapes
    assert ("if null, the verdict among the plans asked about, as \"X is clearly the cheapest\" "
            "or \"X and Y come out about even\";") in rule
    assert "best-guess path" not in work.answer_flow()


def test_each_quebec_credit_the_read_back_counts_is_said_by_plan():
    # trial 10 D: beside the one "in today's money"; the friend's voice
    # (2026-12-09): the engine's method line says both, by plan, the wait's
    # in today's dollars like everything else it says
    assert "ranking.method_line verbatim" in _rule(4)
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    lines = run_pipeline(raw, today=TODAY, monte_carlo=False).read_back
    counted = [l for l in lines if "Québec first-time-buyer credit $" in l]
    assert [l.split(":", 1)[0] for l in counted] == ["condo purchase costs",
                                                       "wait first-time-buyer credit"]
    method = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert ("It also counts Québec's first-time-buyer credit: $4,860 for buying now, $4,832 "
            "for saving then buying. Everything is in today's dollars") in method
    assert "first-time-buyer credit $4,860, counted as cash in year 0" in counted[0]


def test_the_twenty_down_sentence_is_quoted_once():
    flow = work.answer_flow()
    # the owner's 12-07 card: the 20%-down plan never enters the verdict;
    # its one line is the engine's, after the lead
    # judge11 C4: in the one down-payment line, with the wait's
    assert flow.count("ranking.down_line") == 1 and "twenty_down_line" not in flow
    # the friend's voice (2026-12-09): in the causes, far from the verdict
    assert "ranking.down_line" in _rule(6) and "ranking.down_line" not in _rule(2)
    assert "opens part 3" not in flow and "part 3 opens with that sentence" not in flow


def test_part_3_never_begins_with_the_twenty_down_line():
    """The owner's 12-07 card: the 20%-down plan never enters the verdict.
    Part 3 opens with the engine's lead over the asked-for plans; the
    20%-down line comes after it, and the table holds no 20%-down row."""
    rule = _rule(2)   # the short version (2026-12-09)
    assert rule.startswith('2. "The short version:" ranking.lead')
    assert "twenty_down" not in rule
    flow = work.answer_flow()
    assert "opens part 3" not in flow and "part 3 opens" not in flow
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    ranking = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]
    assert "twenty_down_line" in ranking
    assert not ranking["lead"].startswith(ranking["twenty_down_line"][:20])
    assert all("20%" not in cell for r in ranking["rows"] for cell in r["cells"])
