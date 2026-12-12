"""Each engine warning tagged with the answer section that already states its
figure (cold trials 2026-12-07: warnings took half of every casual answer, most
of it repeating the stretch and the guesses). A tag is decided per run from the
document itself; the answer restates every untagged warning from its own text."""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.run import run_document, run_pipeline
from hde.warning_notes import KINDS, note, warning_notes

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
COMFORTABLE = "examples/wait_then_buy_comfortable.yaml"
TAGS = {"numbers", "causes", "none"}   # the friend's voice (2026-12-09)


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tight():
    return run_document(_raw(TIGHT), today=TODAY)


@pytest.fixture(scope="module")
def comfortable():
    return run_document(_raw(COMFORTABLE), today=TODAY)


def _tags(doc):
    return [(w.split(" —")[0][:40], n["covered_by"])
            for w, n in zip(doc["warnings"], doc["warning_notes"])]


# --- the document ---------------------------------------------------------------------

def test_every_warning_of_a_wait_run_carries_one_tag_in_its_order(tight, comfortable):
    for doc in (tight, comfortable):
        notes = doc["warning_notes"]
        assert len(notes) == len(doc["warnings"])
        assert all(set(n) == {"covered_by"} and n["covered_by"] in TAGS for n in notes)
        assert notes == warning_notes(doc, "house")


def test_a_run_with_no_series_has_notes_beside_its_table():
    """The friend's voice (2026-12-09): every two-plan run carries the table,
    and the notes ride beside it."""
    doc = run_document(_raw("examples/basic_config.yaml"), today=TODAY, monte_carlo=False)
    assert "series" not in doc and len(doc["warning_notes"]) == len(doc["warnings"])


def test_the_tight_households_buy_now_lines_alone_are_covered(tight):
    """The friend's voice (2026-12-09): "Why buying now costs more" states
    buy-now's insurance, its stretch, its stress line and the lender test;
    the wait's breach and stress line are said as warnings."""
    tags = [n["covered_by"] for n in tight["warning_notes"]]
    covered = [w for w, n in zip(tight["warnings"], tight["warning_notes"])
               if n["covered_by"] != "none"]
    assert tags.count("causes") == 4 and len(covered) == 4
    assert sorted(w.split(":")[0] for w in covered) == ["affordability", "house", "house",
                                                         "lender test"]


def test_the_comfortable_households_three_warnings_all_need_saying(comfortable):
    assert [n["covered_by"] for n in comfortable["warning_notes"]] == ["none"] * 3


# --- covered only when this run's section carries the figure ---------------------------

def test_a_breach_is_covered_only_when_the_stretch_states_its_peak(tight):
    text = next(w for w in tight["warnings"] if w.startswith("affordability: house"))
    assert note(text, tight, "house") == {"covered_by": "causes"}
    moved = copy.deepcopy(tight)
    moved["series"]["stretch"]["buy_now"]["housing_share"] = 0.40
    assert note(text, moved, "house")["covered_by"] == "none"
    del moved["series"]["stretch"]["buy_now"]
    assert note(text, moved, "house")["covered_by"] == "none"
    # A breach on an option the stretch does not describe is never covered.
    assert note(text, tight, "condo")["covered_by"] == "none"


def test_buy_nows_insured_loan_is_said_in_the_causes(tight):
    """The friend's voice (2026-12-09): "Why buying now costs more" states its
    premium; another option's insured loan is said as a warning."""
    text = next(w for w in tight["warnings"] if w.startswith("house: down payment"))
    assert note(text, tight, "house")["covered_by"] == "causes"
    assert note(text, tight, "condo")["covered_by"] == "none"


NO_GROWTH = ("house.value_growth_rate=0.0% — no appreciation modelled (neutral); the verdict "
             "is sensitive to it: state a view or bracket it (a market_scenario prior adds "
             "drift in the Monte Carlo only)")


def _growth_row(doc, figure, key="house.value_growth_rate"):
    """The document with the table of numbers holding one growth row."""
    return dict(doc, ranking=dict(doc["ranking"], numbers=[
        {"label": "House prices", "figure": figure, "source": "my guess", "if_different": None,
         "keys": [key]}]))


def test_no_appreciation_is_covered_by_the_numbers_row_that_prints_its_figure(tight):
    """The friend's voice (2026-12-09): the table of numbers states the
    growth on every run, so its row covers the warning where it prints the
    warning's own figure; a row on another key never does."""
    assert note(NO_GROWTH, _growth_row(tight, "stay flat at 0.00% a year"),
                "house")["covered_by"] == "numbers"
    assert note(NO_GROWTH, _growth_row(tight, "stay flat at 0.00% a year", "house.mortgage_rate"),
                "house")["covered_by"] == "none"
    assert note(NO_GROWTH, _growth_row(tight, "rise 1.00% a year"), "house")["covered_by"] == "none"
    # the lead's wording for zero real growth (2026-12-09) is a figure of 0 too
    assert note(NO_GROWTH, _growth_row(tight, "rise only with inflation, no faster"),
                "house")["covered_by"] == "numbers"


def test_a_row_covers_a_warning_only_when_it_prints_the_warnings_own_figure(tight):
    quoted = NO_GROWTH.replace("=0.0% —", "=0.0% real (2.1% as quoted) —")
    assert note(quoted, _growth_row(tight, "rise 2.10% a year, just inflation"),
                "house")["covered_by"] == "numbers"
    assert note(quoted, _growth_row(tight, "rise 21.00% a year"), "house")["covered_by"] == "none"
    # 0.1% is not the 10.1% the warning shows.
    tenth = NO_GROWTH.replace("=0.0% —", "=0.0% real (10.1% as quoted) —")
    assert note(tenth, _growth_row(tight, "rise 0.10% a year"), "house")["covered_by"] == "none"
    # a fall is a negative figure
    fall = NO_GROWTH.replace("=0.0% —", "=0.0% real (-1.0% as quoted) —")
    assert note(fall, _growth_row(tight, "fall 1.00% a year"), "house")["covered_by"] == "numbers"
    assert note(fall, _growth_row(tight, "rise 1.00% a year"), "house")["covered_by"] == "none"


def test_omitted_growth_is_covered_by_the_figure_its_row_prints():
    """Review 2026-12-07 found an omitted key's warning tagged by a flip that
    printed no figure. The table's row prints the figure the key inherits,
    so the growth warning is covered by it; the rent-growth default has no
    kind of its own and is said."""
    raw = _raw(TIGHT)
    for section, key in (("house", "value_growth_rate"), ("rent", "rent_escalation_rate")):
        del raw[section][key]
        del raw["sources"][f"{section}.{key}"]
    doc = run_document(raw, today=TODAY, monte_carlo=False,
                       break_evens=["house.value_growth_rate", "rent.rent_escalation_rate"])
    assert all(b["base_value"] is None for b in doc["break_evens"])
    tags = {w.split("=")[0].split(" ")[0]: n["covered_by"]
            for w, n in zip(doc["warnings"], doc["warning_notes"])
            if w.startswith(("house.value_growth_rate=", "rent.rent_escalation_rate defaulted"))}
    assert tags == {"house.value_growth_rate": "numbers", "rent.rent_escalation_rate": "none"}


def _flow_typed(growth):
    """The tight household as the flow's intake types it: price growth as the
    assistant's (the range bullet), the renewal ladder at today's rate (the
    mortgage bullet), and rule 5's break-evens on both."""
    raw = _raw(TIGHT)
    raw["house"].update(value_growth_rate=growth, mortgage_renewal_years=5,
                        mortgage_renewal_rates=raw["house"]["mortgage_rate"])
    raw["sources"].update({"house.mortgage_renewal_years": "assistant",
                           "house.mortgage_renewal_rates": "assistant"})
    assert raw["sources"]["house.value_growth_rate"] == "assistant"
    return run_document(raw, today=TODAY, monte_carlo=False,
                        break_evens=["house.value_growth_rate", "house.mortgage_renewal_rates"])


def _tag(doc, start):
    found = [n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
             if w.startswith(start)]
    assert len(found) == 1, (start, doc["warnings"])
    return found[0]


def test_growth_typed_flat_after_inflation_is_covered_by_its_row():
    """Round 3, 4(a): an omitted growth key breaks even with no base value, so
    its warning stays uncovered. The flow types it, and "flat after inflation"
    in nominal mode is the inflation rate as quoted: the engine's 0% real
    default, whose warning the flip then covers. A typed 0.0 is a different
    warning (a real decline), which no section states."""
    raw = _raw(TIGHT)
    flat = raw["economic"]["inflation_rate"]
    doc = _flow_typed(flat)
    assert doc["break_evens"][0]["base_value"] == flat
    assert _tag(doc, "house.value_growth_rate=0.0% real (2.1% as quoted) — no appreciation") == "numbers"
    zero = _flow_typed(0.0)
    assert _tag(zero, "house.value_growth_rate 0.0% as quoted is a 2.1%/yr REAL decline") == "none"


def test_the_renewal_rate_flip_solves_beside_a_wait_and_leaves_the_opening_rate_said():
    """Round 3, item 9: the renewal ladder typed at today's rate breaks even
    beside a wait (a side where the cheapest option changes), its "same figure
    as mortgage_rate" warning is the assistant's guess, and the wait's opening
    rate (year 4, past no renewal) still needs saying."""
    doc = _flow_typed(_raw(TIGHT)["economic"]["inflation_rate"])
    renewal = next(b for b in doc["break_evens"] if b["key"] == "house.mortgage_renewal_rates")
    assert renewal["options"] == ["house", "rent", "wait"]
    assert any(s.get("becomes") for s in renewal["cheapest_changes"]["sides"])
    # Judge round 7 (J9): the ladder the flow types, one rate at today's,
    # reads the same both ways, so its renewal-reading warning is not said.
    assert not any(w.startswith("house.mortgage_renewal_rates opens at") for w in doc["warnings"])
    assert _tag(doc, "wait: the earliest loan, in year 4, opens at today's quote") == "none"


def test_every_loan_rate_the_user_reads_is_in_the_form_typed():
    """Judge round 5 (item 6) labelled the effective figure a 4.5% semi-annual
    quote converts to (4.55%); judge round 8 (item 6): the user reads one
    form, the one typed, so every loan rate a warning or the read-back says
    is the quote, labelled "quoted", and an effective figure appears only
    where the user typed an effective-annual rate."""
    raw = _raw(TIGHT)
    # two rates, so the two readings of the ladder differ and the warning
    # is said (judge round 7, J9)
    rate = raw["house"]["mortgage_rate"]
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=[rate, rate + 0.01])
    raw["sources"].update({"house.mortgage_renewal_years": "assistant",
                           "house.mortgage_renewal_rates": "assistant"})
    run = run_pipeline(raw, today=TODAY)
    (same,) = [w for w in run.warnings if "the same figure as mortgage_rate" in w]
    assert same.startswith("house.mortgage_renewal_rates opens at 4.50% quoted, the same")
    (line,) = [l for l in run.read_back if l.startswith("wait loan rate:")]
    assert line.startswith("wait loan rate: 4.50% quoted from year 4")
    later = copy.deepcopy(raw)
    later["wait"].update(monthly_saving=100, buffer=15_000)  # buys in year 6 (measured)
    later["sources"].update({"wait.monthly_saving": "user", "wait.buffer": "user"})
    (opening,) = [w for w in run_pipeline(later, today=TODAY).warnings
                  if w.startswith("wait: the earliest loan")]
    assert "opens at today's quote (4.50% quoted)" in opening, opening
    # the rate in force in year 7 is the first renewal's, 4.50% as typed
    assert "the loan opens at 4.50% quoted, the rate in force in year 7" in opening, opening
    assert not any("% effective" in w for w in [*run.warnings, *run.read_back]
                   # the read-back's lines that state the conversion itself
                   if "as quoted (semi-annual)" not in w), \
        [w for w in [*run.warnings, *run.read_back] if "% effective" in w]
    # an effective-annual rate is said as typed, and labelled so
    typed = copy.deepcopy(raw)
    typed["house"]["mortgage_rate_compounding"] = "effective_annual"
    run = run_pipeline(typed, today=TODAY)
    (same,) = [w for w in run.warnings if "the same figure as mortgage_rate" in w]
    assert same.startswith("house.mortgage_renewal_rates opens at 4.50% effective, the same")
    (line,) = [l for l in run.read_back if l.startswith("wait loan rate:")]
    assert line.startswith("wait loan rate: 4.50% effective from year 4")


def test_the_renewal_warnings_say_the_rate_as_typed():
    """The sibling lines (judge round 8, item 6): "mortgage_rate 4.55% is held
    for the whole amortization" said the converted figure, unlabelled, of a
    4.50% quote."""
    raw = _raw(TIGHT)
    raw["house"].pop("mortgage_renewal_years", None)
    raw["house"].pop("mortgage_renewal_rates", None)
    warnings = run_pipeline(raw, today=TODAY).warnings
    (held,) = [w for w in warnings if w.startswith("house: renewal risk is not modelled")]
    assert "mortgage_rate 4.50% quoted is held for the whole" in held, held
    raw["house"].update(mortgage_renewal_years=25, mortgage_renewal_rates=[0.05])
    raw["sources"].update({"house.mortgage_renewal_rates": "assistant",   # rev-r16 B2, rev-r17 S2
                           "house.mortgage_renewal_years": "assistant"})
    (past,) = [w for w in run_pipeline(raw, today=TODAY).warnings
               if "is at or past the" in w]
    assert past.endswith("the run prices mortgage_rate 4.50% quoted for the whole term"), past
    raw["house"].update(mortgage_renewal_years=20, mortgage_renewal_rates=[0.05])
    (none,) = [w for w in run_pipeline(raw, today=TODAY).warnings
               if "the stated renewal ladder prices nothing" in w]
    assert "holds mortgage_rate 4.50% quoted for its whole" in none, none
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=[0.03])
    (lower,) = [w for w in run_pipeline(raw, today=TODAY).warnings
                if "below its contract rate" in w]
    assert "below its contract rate mortgage_rate 4.50% quoted held" in lower, lower
    raw["house"].pop("mortgage_renewal_years")
    raw["house"].pop("mortgage_renewal_rates")
    raw["sources"].pop("house.mortgage_renewal_rates")
    raw["sources"].pop("house.mortgage_renewal_years")
    raw["house"]["mortgage_term_years"] = 5
    (short,) = [w for w in run_pipeline(raw, today=TODAY).warnings
                if w.startswith("house: renewal risk is not modelled")]
    assert "mortgage_rate 4.50% quoted is held for the whole 5-year" in short, short


GUESS = ("decisiveness rests on {lead}: house.price_shock.annual_hazard=2.0% ({src}) — the "
         "deterministic line alone says wait by $24,826 (3.1% of its PV — not decisive under "
         "the 5% band)")


def _sourced(**by_key):
    """A document whose sources name each key's class, and whose table of
    numbers has a row for each key (the friend's voice, 2026-12-09)."""
    by_class = {}
    for key, source in by_key.items():
        by_class.setdefault(source, []).append({"key": key.replace("__", ".")})
    return {"assumptions": {"sources": by_class},
            "ranking": {"numbers": [{"keys": [k.replace("__", ".")]} for k in by_key]}}


def test_the_best_guess_is_covered_by_the_guesses_only_when_every_input_is_the_assistants():
    """Its figures are the inputs it names: each is a declared key."""
    mine = GUESS.format(lead="uncertainty inputs the user did not state", src="assistant")
    doc = _sourced(house__price_shock__annual_hazard="assistant")
    assert note(mine, doc, "house") == {"covered_by": "numbers"}
    # a guess the table of numbers has no row for is said (2026-12-09)
    unrowed = dict(doc, ranking={"numbers": []})
    assert note(mine, unrowed, "house") == {"covered_by": "none"}
    two = mine.replace("=2.0% (assistant)",
                       "=2.0% (assistant), house.price_shock.severity_mean=20.0% (assistant)")
    assert note(two, doc, "house") == {"covered_by": "none"}
    both = _sourced(house__price_shock__annual_hazard="assistant",
                    house__price_shock__severity_mean="assistant")
    assert note(two, both, "house") == {"covered_by": "numbers"}
    for lead in ("uncertainty inputs the assistant typed or that no sources: entry attributes",
                 "uncertainty inputs no sources: entry attributes — typed in the config with "
                 "nobody's name on them, so the engine cannot say whose figures they are"):
        text = GUESS.format(lead=lead, src="unattributed")
        assert note(text, _sourced(house__price_shock__annual_hazard="unattributed"),
                    "house") == {"covered_by": "none"}


def test_a_real_best_guess_warning_is_guessed_when_the_assistant_typed_every_input():
    raw = _raw(TIGHT)
    raw["house"]["price_shock"] = {"annual_hazard": 0.02, "severity_mean": 0.2,
                                   "severity_vol": 0.1}
    for sub in ("annual_hazard", "severity_mean", "severity_vol"):
        raw["sources"][f"house.price_shock.{sub}"] = "assistant"
    raw.setdefault("simulation", {})["num_sims"] = 300
    raw["sources"]["simulation.num_sims"] = "user"
    # the table of numbers has no row for the crash inputs: said (2026-12-09)
    doc = run_document(raw, today=TODAY)
    assert _tag(doc, "decisiveness rests on uncertainty inputs the user did not state") == "none"
    raw["sources"]["house.price_shock.severity_vol"] = "user"
    doc = run_document(raw, today=TODAY)
    assert _tag(doc, "decisiveness rests on uncertainty inputs the user did not state") == "none"
    assert "severity_vol" not in next(w for w in doc["warnings"] if w.startswith("decisiveness"))


# --- one rule for "guessed" (rev-r3, 2026-12-07) ---------------------------------------

def test_guessed_means_every_declared_key_is_the_assistants():
    """A warning is "guessed" iff it declares the keys behind the figures it
    prints and the assistant typed every one; one user key, or none
    declared, leaves it for the answer to say."""
    from hde.warning_notes import guessed
    doc = _sourced(a__x="assistant", a__y="assistant", a__z="user")
    assert guessed(["a.x"], doc) == "numbers"
    assert guessed(["a.x", "a.y"], doc) == "numbers"
    assert guessed(["a.x", "a.z"], doc) == "none"
    assert guessed(["a.z"], doc) == "none"
    assert guessed(["a.w"], doc) == "none"
    assert guessed([], doc) == "none"


def test_a_late_purchase_naming_the_users_rate_is_no_guess():
    """rev-r3 D1: a 4-year first term with an assistant-typed ladder, a saving
    that buys a year late. The headline's 4.55% is the user's mortgage_rate
    (year 4, the first term); only the clause's year 5 is the ladder's. Not
    every figure is the assistant's, so the answer says it."""
    raw = _raw(TIGHT)
    raw["house"].update(mortgage_renewal_years=4, mortgage_renewal_rates=[0.05])
    raw["sources"].update({"house.mortgage_renewal_years": "user",
                           "house.mortgage_renewal_rates": "assistant"})
    raw["wait"]["monthly_saving"] = 900
    raw["sources"]["wait.monthly_saving"] = "user"  # judge11 C3: a typed figure is listed
    raw["rent"]["invested_down_payment"] = 30_000
    raw["tax"]["renter_capital"]["tfsa"] = 30_000
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    opening = next(w for w in doc["warnings"] if w.startswith("wait: the earliest loan"))
    assert "in year 4, opens at today's quote" in opening and "in force in year 5" in opening
    # a real late purchase (acceptance 7): N = 3, the central line buys in year 4
    assert raw["wait"]["years"] == 3
    assert doc["series"]["wait_build"]["purchase"]["year"] == 4
    assert "at the central purchase in year 4" in opening
    assert _tag(doc, "wait: the earliest loan") == "none"
    raw["sources"]["house.mortgage_rate"] = "assistant"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert _tag(doc, "wait: the earliest loan") == "numbers"


def test_a_warning_of_no_known_kind_is_left_for_the_answer_to_say(tight):
    assert note("something the engine has never said before", tight, "house") == {
        "covered_by": "none"}


def test_each_warning_is_of_one_kind_at_most(tight, comfortable):
    for text in [*tight["warnings"], *comfortable["warnings"], NO_GROWTH,
                 GUESS.format(lead="uncertainty inputs the user did not state", src="assistant"),
                 "rent.rent_escalation_rate defaulted to 1.0% real (FP Canada 2026)"]:
        kinds = [name for name, pattern, _ in KINDS if pattern.search(text)]
        assert len(kinds) <= 1, (text, kinds)


def test_each_tag_names_a_part_that_states_that_figure():
    """A tag claims the answer already said the figure (the friend's voice,
    2026-12-09): `causes` is part 6's buy-now insurance, income share and
    lender test; `numbers` part 3's table of ranking.numbers."""
    answer = work.answer_flow_section("The answer")
    rule = {int(l[0]): l for l in answer.splitlines() if re.match(r"\d\. ", l)}
    assert ("headed why buy-now costs more (what it takes when cheapest): its mortgage-insurance "
            "warning (premium, its tax paid at closing)") in rule[6]
    assert "its year-1 income share against its line, then the lender-test warning, unlabelled" \
        in rule[6]
    assert "a table of ranking.numbers" in rule[3]
    assert 'warning_notes covered_by "none", or covered, unstated' in rule[8]
    assert 'If a warning begins "decisiveness rests on", its best-guess figure leads' in answer


# --- the answer reads them ------------------------------------------------------------

def test_the_notes_line_up_with_the_warning_lines_of_either_read_back():
    """The short document drops `warnings`: each note is matched to its
    warning by position in the read-back, short or full."""
    run = run_pipeline(_raw(TIGHT), today=TODAY)
    for block in (run.read_back_short, run.read_back):
        shown = [line[len("[warning] "):] for line in block if line.startswith("[warning] ")]
        assert shown == run.warnings


def test_the_answer_restates_only_the_uncovered_warnings_from_their_own_text():
    item = next(line for line in work.answer_flow_section("The answer").splitlines()
                if line.startswith("8. "))
    # judge10 R1: at most three, the rest in one line; the count in the
    # heading (the shape rebuild, 2026-12-08) is cut with "flags"
    assert item.startswith('8. "Also worth knowing:", at most three warnings not said above')
    # judge round 5 (item 4): a covered warning counts only once said, and
    # school tax is never folded into a property-tax guess
    assert '(warning_notes covered_by "none", or covered, unstated)' in item
    assert item.endswith('one line, "Also in the fine print:", a few words for each other, '
                         'school tax its own.')
    # judge round 6 (length ruling): one short clause per warning, from its own line
    assert "a clause from its [warning] line, figure, point and direction kept;" in item
    # judge round 9 (item 5): the FHSA rollover's clause is the engine's line
    assert "the FHSA rollover as ranking.fhsa_line." in item
    assert "plain" not in item


@pytest.mark.parametrize("escalation,covered", [(0.0, "none"), (0.05, "none")])
def test_a_renting_breach_is_covered_only_where_its_peak_is_the_stated_share(escalation, covered):
    """Renting's year-1 share rode the stretch (round-2 trials 2026-12-07);
    the friend's voice (2026-12-09) has no stretch part, so a renting breach
    is always said as a warning."""
    raw = _raw(TIGHT)
    raw["rent"].update(monthly_rent=3600, rent_escalation_rate=escalation)
    raw["sources"]["rent.rent_escalation_rate"] = "user"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    (tag,) = [n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
              if w.startswith("affordability: rent ")]
    assert tag == covered


# Two rates, so the ladder's two readings differ and its warning is said
# (judge round 7, J9: one rate at today's reads the same both ways).
LADDER = {"mortgage_renewal_years": 5, "mortgage_renewal_rates": [0.045, 0.055]}


def _held_rate_tags(raw):
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    return {w.split(" ")[0]: n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
            if "the same figure as mortgage_rate" in w or "opens at today's quote" in w
            or "renewal risk is not modelled" in w}


@pytest.mark.parametrize("source,tag", [("assistant", "numbers"), ("user", "none")])
def test_a_renewal_rate_the_assistant_typed_covers_its_own_warning_only(source, tag):
    """Round-2 trials 2026-12-07: the assistant typed the renewal rate, and
    the answer restated the warning that holds it (the first renewal at
    today's rate again) beside the guess rule 7 already names. The wait's
    loan opens in year 4, inside the 5-year first term, at the user's own
    mortgage_rate: that warning holds no guessed figure, so its remedy
    ("state wait.mortgage_rate") reaches the user (review rev-r2 R1)."""
    raw = _raw(TIGHT)
    raw["house"].update(LADDER)
    raw["sources"].update({"house.mortgage_renewal_years": "user",
                           "house.mortgage_renewal_rates": source})
    assert _held_rate_tags(raw) == {"house.mortgage_renewal_rates": tag, "wait:": "none"}


def _opening_doc(renewal_years, renewal_source, rate_source="user"):
    sources = [{"key": "house.mortgage_renewal_rates", "source": renewal_source},
               {"key": "house.mortgage_rate", "source": rate_source}]
    by_class = {"assistant": [e for e in sources if e["source"] == "assistant"]}
    return {"assumptions": {"sources": by_class,
                            "mortgage_renewals": [{"option": "house",
                                                   "renewal_years": renewal_years}]},
            "ranking": {"numbers": [{"keys": ["house.mortgage_rate"]},
                                        {"keys": ["house.mortgage_renewal_rates"]}]}}


OPENING_LATER = ("wait: the earliest loan, in year 4, opens at today's quote (4.55% effective) — "
                 "the engine forecasts no rate; a higher rate then makes saving then buying cost "
                 "more, a lower one less. State wait.mortgage_rate for the rate you expect "
                 "then; at the central purchase in year 6 the loan opens at 5.06% effective, the rate in "
                 "force in year 7")


@pytest.mark.parametrize("renewal_years, renewal_source, rate_source, tag", [
    # year 4 is the first term (mortgage_rate's); year 7 is past the first
    # renewal (the ladder's): guessed only when the assistant typed both
    (5, "assistant", "assistant", "numbers"),
    (5, "assistant", "user", "none"),        # rev-r3 D1's shape
    (5, "user", "assistant", "none"),
    (7, "assistant", "assistant", "numbers"),  # both years in the first term
    (7, "assistant", "user", "none"),
])
def test_a_guessed_opening_needs_every_rate_in_force_in_the_years_it_names(
        renewal_years, renewal_source, rate_source, tag):
    doc = _opening_doc(renewal_years, renewal_source, rate_source)
    assert note(OPENING_LATER, doc, "house")["covered_by"] == tag


def test_an_opening_with_no_bought_option_declares_nothing():
    """No buy-now option, no rate in force to name: never guessed."""
    assert note(OPENING_LATER, _opening_doc(5, "assistant", "assistant"), None) == {
        "covered_by": "none"}


def test_the_opening_inside_the_first_term_keys_on_the_contract_rate_alone():
    text = OPENING_LATER.split("; at the central")[0]
    assert note(text, _opening_doc(5, "assistant"), "house")["covered_by"] == "none"
    assert note(text, _opening_doc(5, "user", "assistant"), "house")["covered_by"] == "numbers"


def test_a_guessed_contract_rate_covers_the_waits_opening_not_the_unmodelled_renewal():
    """The wait's loan opens at the rate the assistant typed: that is its
    guess. "Renewal risk is not modelled" names a gap in the run, not a
    guess, so the answer still says it."""
    raw = _raw(TIGHT)
    raw["sources"]["house.mortgage_rate"] = "assistant"
    assert _held_rate_tags(raw) == {"house:": "none", "wait:": "numbers"}


def test_another_options_guessed_ladder_does_not_cover_this_ones():
    raw = _raw(TIGHT)
    raw["condo"] = {"initial_value": 400_000, "monthly_fee": 350, "cash_available": 70_000,
                    "mortgage_rate": 0.05, "mortgage_term_years": 25,
                    "mortgage_insurance": "auto", "mortgage_renewal_years": 5,
                    "mortgage_renewal_rates": [0.05, 0.06]}
    raw["house"].update(LADDER)
    raw["wait"]["option"] = "house"
    raw["sources"].update({"condo.initial_value": "user", "condo.monthly_fee": "user",
                           "condo.cash_available": "user", "condo.mortgage_rate": "user",
                           "condo.mortgage_term_years": "user",
                           "condo.mortgage_renewal_years": "user",
                           "condo.mortgage_renewal_rates": "assistant",
                           "house.mortgage_renewal_years": "user",
                           "house.mortgage_renewal_rates": "user"})
    tags = _held_rate_tags(raw)
    assert tags["condo.mortgage_renewal_rates"] == "numbers"
    assert tags["house.mortgage_renewal_rates"] == "none"


# --- round-3 judge (2026-12-07): the stress test and the TFSA room ---------------------

def _unpriced_tags(doc):
    return {w.split(":")[0]: n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
            if ": unpriced — at the minimum qualifying rate" in w}


def test_the_stress_test_lines_are_covered_by_the_stretch_that_states_their_figures(tight):
    """Both qualifying-rate lines of a wait run (buying now's year 1, the
    wait's year after the purchase) are covered when the stretch block
    carries each line's own figure; the stretch section says them."""
    stretch = tight["series"]["stretch"]
    lines = {w.split(":")[0]: w for w in tight["warnings"] if ": unpriced —" in w}
    assert set(lines) == {"house", "wait"}
    for name, block in (("house", stretch["buy_now"]), ("wait", stretch["wait"])):
        figure = re.search(r"housing cost runs ([\d.]+)% of income", lines[name]).group(1)
        assert f"{100 * block['stress_share']:.1f}" == figure, (name, block, figure)
    # the friend's voice (2026-12-09): buy-now's in the causes, the wait's said
    assert _unpriced_tags(tight) == {"house": "causes", "wait": "none"}


@pytest.mark.parametrize("income", [117_250, 121_750, 122_250])
def test_a_share_at_a_rounding_tie_prints_the_warnings_own_figure(income):
    """Judge round 4 (J5): the series kept a share to four places (0.4185),
    read as 41.9% where its warning, rounding the unrounded share once, said
    41.8%; the cover failed and the answer said the line twice. Each share
    is rounded once, to the tenth of a percent its warning prints. At these
    incomes the tight household's shares fall on such a tie (measured)."""
    raw = _raw(TIGHT)
    raw["income"]["annual_income"] = income
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    stretch = doc["series"]["stretch"]
    shares, tags = [], []
    for w, n in zip(doc["warnings"], doc["warning_notes"]):
        breach = re.match(r"affordability: (house|wait) .*\(max ([\d.]+)%\)", w)
        stress = re.match(r"(house|wait): unpriced — .*housing cost runs ([\d.]+)% of income", w)
        if breach or stress:
            m = breach or stress
            block = stretch["buy_now" if m.group(1) == "house" else "wait"]
            share = block["housing_share" if breach else "stress_share"]
            assert f"{100 * share:.1f}" == m.group(2), (w[:60], share)
            assert 100 * share == pytest.approx(round(100 * share, 1), abs=1e-9)
            shares.append(share)
            tags.append((m.group(1), n["covered_by"]))
    assert len(shares) == 4
    assert sorted(tags) == [("house", "causes")] * 2 + [("wait", "none")] * 2


def test_a_stress_line_whose_figure_the_stretch_does_not_carry_stays_uncovered(tight):
    doc = copy.deepcopy(tight)
    doc["series"]["stretch"]["wait"]["stress_share"] += 0.01
    del doc["series"]["stretch"]["buy_now"]["stress_share"]
    assert {w.split(":")[0]: note(w, doc, "house")["covered_by"]
            for w in doc["warnings"] if ": unpriced —" in w} == {"house": "none", "wait": "none"}


def test_a_run_without_a_wait_carries_no_stress_share():
    raw = _raw(TIGHT)
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert "series" in doc and "stress_share" not in str(doc["series"])


# the friend's voice (2026-12-09): a TFSA share that is not the whole of the
# savings had no row; judge10 T3 gives every guess a row, so the assistant's
# share is now the table's guess
@pytest.mark.parametrize("source,tag", [("assistant", "numbers"), ("user", "none"), (None, "none")])
def test_the_tfsa_room_warning_is_a_guess_only_when_the_assistant_typed_the_share(source, tag):
    raw = _raw(TIGHT)
    raw["tax"]["renter_capital"] = {"tfsa": 150_000}  # above the cumulative room
    raw["rent"]["invested_down_payment"] = 150_000
    if source:
        raw["sources"]["tax.renter_capital.tfsa"] = source
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    tags = [n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
            if w.startswith("tax.renter_capital.tfsa=")]
    assert tags == [tag]


def test_the_tfsa_room_is_the_users_when_the_user_typed_the_tfsa_share():
    """rev-r3 D2: the warning's one figure is the TFSA share. The user typed
    $140,000 of it; the assistant typed only the taxable share, which the
    warning does not print, so it is no guess (this replaces the "any share"
    rule of 2026-12-07)."""
    raw = _raw(TIGHT)
    raw["tax"]["renter_capital"] = {"tfsa": 140_000, "taxable": 10_000}
    raw["tax"]["marginal_rate"] = 0.3
    raw["rent"]["invested_down_payment"] = 150_000
    raw["sources"].update({"tax.marginal_rate": "assistant",   # rev-r17 S2: a figure that gets a row once listed is listed
                           "tax.renter_capital.tfsa": "user",
                           "tax.renter_capital.taxable": "assistant"})
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert _tag(doc, "tax.renter_capital.tfsa=$140,000 exceeds") == "none"
    raw["sources"]["tax.renter_capital.tfsa"] = "assistant"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    # judge10 T3: the guessed share has its row now
    assert _tag(doc, "tax.renter_capital.tfsa=$140,000 exceeds") == "numbers"


def test_a_typed_marginal_rate_is_no_guess_about_the_tfsa_share():
    raw = _raw(TIGHT)
    raw["tax"]["renter_capital"] = {"tfsa": 150_000}
    raw["tax"]["marginal_rate"] = 0.3
    raw["rent"]["invested_down_payment"] = 150_000
    raw["sources"].update({"tax.marginal_rate": "assistant",   # rev-r17 S2: a figure that gets a row once listed is listed
                           "tax.renter_capital.tfsa": "user", "tax.marginal_rate": "assistant"})
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    tags = [n["covered_by"] for w, n in zip(doc["warnings"], doc["warning_notes"])
            if w.startswith("tax.renter_capital.tfsa=")]
    assert tags == ["none"]


@pytest.mark.parametrize("income, take_home, tag", [(72_000, 4_400, "causes"),
                                                     (110_000, 6_500, "none")])
def test_buy_nows_stress_line_is_covered_only_where_the_lender_sentence_says_its_direction(
        income, take_home, tag):
    """rev-r15 S2: with both shares under 39% the lender sentence says no
    direction, yet buy-now's "toward buying" line was tagged covered and
    reached no one. Covered only where that sentence says leaving the test
    out flatters buy-now."""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_friend_voice import _d_like
    raw = _d_like()
    raw["income"] = {"annual_income": income, "monthly_take_home": take_home}
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    (lender,) = [w for w in doc["warnings"] if w.startswith("lender test:")]
    assert ("which flatters" in lender) == (tag == "causes")
    assert _unpriced_tags(doc)["condo"] == tag


def test_the_growth_row_covers_a_warning_at_the_warnings_own_decimals(tight):
    """Trial 15 A: one formatter prints the warning's quoted figure as the
    table does ("2.10%"), so the cover reads each figure the warning prints
    at its own decimals: a two-decimal figure matches only the same two
    decimals, a one-decimal figure its rounding."""
    said = ("house.value_growth_rate=0.0% real ({} nominal, just inflation) — no appreciation "
            "modelled (neutral)")
    assert note(said.format("1.26%"), _growth_row(tight, "rise 1.26% a year"),
                "house")["covered_by"] == "numbers"
    assert note(said.format("1.24%"), _growth_row(tight, "rise 1.26% a year"),
                "house")["covered_by"] == "none"
    assert note(said.format("1.3%"), _growth_row(tight, "rise 1.26% a year"),
                "house")["covered_by"] == "numbers"
