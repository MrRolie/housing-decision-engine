"""The answer in a friend's voice (docs/specs/2026-12-09-friend-voice.md): the
engine builds what an approved hand sample shows so the answer quotes it: a short version, the numbers
it rests on with what would change the answer, how the comparison works, and
a table with plain headers. Each claim is measured against a run inside the
stretch it speaks for."""
from __future__ import annotations

import copy
import datetime
import re
from pathlib import Path

import pytest
import yaml

from hde.break_even import load_at
from hde.deterministic import compute_deterministic
from hde.models import compute_verdict
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
GUESSES = ["condo.mortgage_rate", "condo.value_growth_rate", "condo.monthly_fee"]


def _raw(rel="examples/living_with_family.yaml"):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _d_like():
    """Trial D's shape on the shipped example: the condo's rate, growth and fee
    are the assistant's, the renewal repeats today's rate."""
    raw = _raw()
    raw["wait"]["years"] = 3
    raw["condo"].update(monthly_fee=350, mortgage_rate=0.0401, mortgage_renewal_years=5,
                        mortgage_renewal_rates=0.0401,
                        value_growth_rate=raw["economic"]["inflation_rate"])
    raw["sources"].update({"condo.mortgage_rate": "assistant", "condo.monthly_fee": "assistant",
                           "condo.mortgage_renewal_rates": "assistant",
                           "condo.mortgage_renewal_years": "assistant"})
    raw["sources"].pop("condo.value_growth_rate", None)
    raw["condo"].pop("value_growth_rate")          # the engine's default: just inflation
    return raw


@pytest.fixture(scope="module")
def d_doc():
    return run_document(_d_like(), today=TODAY, monte_carlo=False, break_evens=GUESSES)


def _state_at(raw, key, value):
    spec = load_at(raw, key, value)
    det = compute_deterministic(spec)
    v = compute_verdict(det, None, years=spec.simulation.years,
                        discount_rate=spec.simulation.discount_rate, single_path=True)
    return v.best, v.decisive


# --- the table ----------------------------------------------------------------------------

def test_the_table_has_plain_headers_and_cells(d_doc):
    ranking = d_doc["ranking"]
    k = ranking["settled_year"]
    assert ranking["columns"] == [
        "If you...", "Over 10 years, compared with the cheapest path",
        "Left each month for everything else, year 1", f"Year {k}"]
    labels = [row["cells"][0] for row in ranking["rows"]]
    assert set(labels) == {"Moving out later and renting", "Saving then buying",
                           "Buying now"}, labels
    for row in ranking["rows"]:
        gap = row["cells"][1]
        if row["gap"] == 0:
            assert gap == "the cheapest"
        elif row["within_band"]:
            assert gap == f"${row['gap']:,} more: basically a tie"
        else:
            assert gap == f"${row['gap']:,} more"
        if row.get("saving_y1"):
            assert row["cells"][2] == (f"${row['money_left_y1']:,} (after putting "
                                       f"${row['saving_y1']:,} aside)")
    assert ranking["how_to_read"].startswith("How to read it: ")
    assert "minus what you're putting aside" in ranking["how_to_read"]


def test_the_short_version_says_the_call_in_plain_words(d_doc):
    ranking = d_doc["ranking"]
    rows = ranking["rows"]
    lead = ranking["lead"]
    assert lead is not None
    if sum(r["within_band"] for r in rows) > 1:
        assert "come out about even, so close that a small change could flip it" in lead, lead
    if not rows[-1]["within_band"]:
        assert lead.endswith(" clearly more than the cheapest."), lead
    for word in ("too close to call", "tie band", "PV"):
        assert word not in lead


# --- the numbers it rests on -------------------------------------------------------------

def test_the_persons_figures_come_first_then_the_guesses(d_doc):
    rows = d_doc["ranking"]["numbers"]
    sources = [r["source"] for r in rows]
    first_guess = next(i for i, s in enumerate(sources) if s != "you")
    assert all(s == "you" for s in sources[:first_guess])
    assert all(s != "you" for s in sources[first_guess:]), sources
    assert rows[0] == {"label": "Condo price", "figure": "$450,000", "source": "you",
                       "if_different": None, "keys": ["condo.initial_value"]}
    savings = next(r for r in rows if r["label"] == "Savings")
    assert savings["figure"] == "$35,000 ($16,000 FHSA, $19,000 TFSA)"
    labels = [r["label"] for r in rows]
    for label in ("How long you'd stay", "First home", "Paid at home",
                  "The apartment after that", "Put aside each month", "Income",
                  "Mortgage rate", "Condo prices", "Condo fee"):
        assert label in labels, (label, labels)
    rate = next(r for r in rows if r["label"] == "Mortgage rate")
    assert rate["figure"] == ("4.01% (a typical bank rate), now and at renewal, also used for "
                              "buying later")   # judge11 C4
    assert rate["source"] == "my guess"
    growth = next(r for r in rows if r["label"] == "Condo prices")
    assert growth["figure"] == "rise 2.10% a year, just inflation"
    assert growth["source"] == "my guess: no source for where prices are headed"
    # judge10 T3: every guess has a row, the amortization's too
    assert any("amortization" in r["label"].lower() and r["source"] == "my guess" for r in rows)


def test_savings_name_their_accounts_only_when_they_add_up():
    raw = _d_like()
    raw["tax"]["renter_capital"]["tfsa"] = 18000
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    savings = next(r for r in rows if r["label"] == "Savings")
    assert savings["figure"] == "$35,000", savings


def test_every_figure_the_person_gave_has_a_row(d_doc):
    raw = _d_like()
    held = {k for r in d_doc["ranking"]["numbers"] for k in r["keys"]}
    # beside a wait, the FHSA's years until a purchase are the wait's own,
    # said in the saving row (no row of its own: "0 years" read as a slip)
    for key, said in raw["sources"].items():
        if key == "tax.fhsa.years_until_purchase":
            assert key not in held
        elif said == "user" and isinstance(_typed(raw, key), (int, float, bool)):
            assert key in held, key


def _typed(raw, key):
    node = raw
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def test_each_if_different_cell_says_what_the_run_past_it_says(d_doc):
    """Each cell's clauses read against the printed lead (judge11 C1)."""
    for key in GUESSES:
        assert _check_leads(_d_like(), key, d_doc) >= 1, key


def test_the_guesses_searched_come_nearest_flip_first(d_doc):
    rows = [r for r in d_doc["ranking"]["numbers"] if r["if_different"]]
    assert [r["keys"][0] for r in rows][:1] == ["condo.mortgage_rate"], rows


def test_a_tied_renewal_moves_with_the_rate_in_its_cell(d_doc):
    """judge12 J3 (superseding rev-r15's "today's rate" on a tied row): the
    row is one figure, so its cell moves the rate and its renewal together."""
    rate = next(r for r in d_doc["ranking"]["numbers"] if r["label"] == "Mortgage rate")
    assert rate["keys"] == ["condo.mortgage_rate", "condo.mortgage_renewal_rates"]
    assert rate["if_different"].startswith("below "), rate
    assert "today's rate" not in rate["if_different"], rate


def test_the_losing_line_names_only_what_makes_the_dearest_plan_cheapest(d_doc):
    ranking = d_doc["ranking"]
    line = ranking.get("losing_line")
    if ranking["rows"][-1]["within_band"]:
        assert line is None
        return
    assert line is not None and 'buying now' in line, line
    if line.startswith("None"):
        assert line.endswith("within the ranges searched.")
        return
    raw = _d_like()
    for m in re.finditer(r"(below|above) \$?([\d,.]+)(%?)", line):
        direction, figure, pct = m.groups()
        v = float(figure.replace(",", "")) / (100 if pct else 1)
        key = "condo.value_growth_rate" if pct else "condo.monthly_fee"
        if "rate" in line[:m.start()].rsplit(";", 1)[-1]:
            key = "condo.mortgage_rate"
        step = 0.0001 if pct else 1.0
        best, _ = _state_at(raw, key, v - step if direction == "below" else v + step)
        assert best == "condo", (line, m.group(0))


def test_no_losing_line_when_every_plan_is_close():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=["house.value_growth_rate"])
    ranking = doc["ranking"]
    if ranking["rows"][-1]["within_band"]:
        assert ranking.get("losing_line") is None


# --- how I worked it out -----------------------------------------------------------------

def test_the_method_names_only_what_the_run_prices(d_doc):
    line = d_doc["ranking"]["method_line"]
    assert line.startswith("For each path I added up what it would cost you over the 10 years: ")
    for word in ("what you pay at home, then rent", "the mortgage", "condo fees",
                 "municipal tax", "school tax", "unit insurance", "closing costs",
                 "mortgage insurance"):
        assert word in line, word
    assert "upkeep" not in line                # a condo's upkeep is in its fee
    assert "the condo sold, minus selling costs and what's left on the mortgage" in line
    assert "your savings and what they earned" in line
    assert "Québec's first-time-buyer credit: $" in line
    assert line.endswith("Everything is in today's dollars, so money from different years "
                         "compares fairly.")


def test_a_house_with_upkeep_says_upkeep():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    line = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert "upkeep" in line and "condo fees" not in line, line


# --- what covers each warning ------------------------------------------------------------

def test_warnings_are_covered_by_the_numbers_or_the_causes_or_said(d_doc):
    tags = [n["covered_by"] for n in d_doc["warning_notes"]]
    assert set(tags) <= {"numbers", "causes", "none"}, tags
    for warning, tag in zip(d_doc["warnings"], tags):
        if warning.startswith("lender test: "):
            assert tag == "causes"
        if warning.startswith("affordability: wait") or warning.startswith("wait: unpriced"):
            assert tag == "none", warning
        if "mortgage-insurance line" in warning and warning.startswith("condo: down payment"):
            assert tag == "causes", warning


# --- the closed templates, on fabricated steps -------------------------------------------

def _names(monkeypatch):
    from hde import break_even
    monkeypatch.setattr(break_even, "_names_at", lambda raw, key, value, namer=None: {
        "rent": 'renting', "condo": 'buying now', "wait": 'saving then buying'})


def _changes(below, above, stated="rent", **kw):
    holds = {"interval": [0.03, 0.05], "best": stated, "decisive": True, "runner_up": None}
    out = {"stated": stated, "searched": [0.0, 0.1],
           "steps": {"holds": holds, "below": below, "above": above},
           "lead_steps": {"holds": _lead_of(holds), "below": [_lead_of(s) for s in below],
                          "above": [_lead_of(s) for s in above]}}
    out.update(kw)
    return out


def _lead_of(step):
    # a fabricated step's short version: a clear win alone, else a tie with one other
    other = "wait" if step["best"] == "rent" else "rent"
    tie = [step["best"]] if step["decisive"] else sorted([step["best"], other])
    return {**{k: v for k, v in step.items() if k in ("value", "interval")}, "tie": tie}


def _l(value, tie):
    return {"value": value, "interval": [value, value], "tie": sorted(tie)}


def _s(value, lo, hi, best, decisive):
    return {"value": value, "interval": [lo, hi], "best": best, "decisive": decisive,
            "runner_up": None}


_HOLDS = _l(None, ["rent"])
_TIE = _l(None, ["rent", "wait"])


@pytest.mark.parametrize("before, now, said", [
    (_HOLDS, _l(0.03, ["condo"]), "buying now is clearly the cheapest"),
    (_TIE, _l(0.03, ["rent"]), "renting is clearly the cheapest"),
    (_HOLDS, _l(0.03, ["rent", "wait"]), "saving then buying and renting come out about even"),
    (_HOLDS, _l(0.03, ["condo", "wait"]), "buying now and saving then buying come out about even"),
    # judge12 J5: the lead's own words, "the tie" never undefined
    (_TIE, _l(0.03, ["condo", "rent", "wait"]), "buying now comes out about even too"),
    (_l(None, ["condo", "rent", "wait"]), _TIE, "buying now is no longer about even"),
    (_TIE, _l(0.03, ["condo", "rent"]),
     "buying now comes out about even too and saving then buying is no longer about even"),
    (_l(None, ["condo", "wait"]), _TIE,
     "renting comes out about even too and buying now is no longer about even"),
    (_l(None, ["condo", "rent", "wait"]), _l(0.03, ["condo"]),
     "buying now is clearly the cheapest"),
    (_l(None, ["condo"]), _l(0.03, ["condo", "rent", "wait"]),
     "buying now, saving then buying and renting come out about even"),
    # a new tie sharing no plan with the one before is named whole
    (_l(None, ["condo", "wait"]), _l(0.03, ["house", "rent"]),
     "buying the house now and renting come out about even"),
])
def test_each_change_of_the_short_version_has_its_words(before, now, said):
    """judge11 coarsening: the short version's state is the tie group alone,
    so its changes are a plan alone at the top, a tie forming, a plan joining
    or dropping out of it; every clause names its subject (rev-r16 B1)."""
    from hde.answer_tables import _change_words
    names = {"rent": "renting", "condo": "buying now", "wait": "saving then buying",
             "house": "buying the house now"}
    assert _change_words(before, now, names) == said
    assert not re.search(r"\bit\b", said)


def test_a_side_lists_two_changes_then_says_where_the_answer_changes_again(monkeypatch):
    """judge11 coarsening: past two steps on a side, "…and the answer
    changes again below X: ask me", X the third; no "it" (rev-r16 B1)."""
    from hde.answer_tables import if_different
    _names(monkeypatch)
    below = [_s(v, v - 0.002, v - 0.001, b, d) for v, b, d in
             ((0.035, "wait", False), (0.03, "wait", True), (0.025, "condo", False),
              (0.02, "condo", True))]
    assert if_different(_raw(), "condo.value_growth_rate", _changes(below, []), 0.04) == (
        "below 3.5% a year: saving then buying and renting come out about even; "
        "below 3% a year: saving then buying is clearly the cheapest; …and the answer changes "
        "again below 2.5% a year: ask me; same answer even at 10% a year")


def test_the_decimals_serve_the_figures_shown_not_the_hidden_ones(monkeypatch):
    """rev-r16 S4: comfortable's upkeep printed 1.444% because a step past
    the "ask me" needed a third decimal to stay apart from its neighbour."""
    from hde.answer_tables import if_different
    _names(monkeypatch)
    below = [_s(v, v - 0.00002, v - 0.00001, b, d) for v, b, d in
             ((0.03444, "wait", False), (0.03, "wait", True), (0.025, "condo", False),
              (0.02001, "condo", True), (0.02, "wait", True))]
    cell = if_different(_raw(), "condo.value_growth_rate", _changes(below, []), 0.04)
    # the hidden 2.001% and 2% need a third decimal; the shown figures do not
    assert cell.startswith("below 3.44% a year: saving then buying and renting come out about "
                           "even; below 3% a year: "), cell
    assert "below 2.5% a year: ask me" in cell, cell


def test_a_side_searched_to_a_refusal_says_why_it_stops(monkeypatch):
    from hde.answer_tables import if_different
    _names(monkeypatch)
    changes = _changes([], [_s(0.05, 0.0501, 0.06, "condo", True)],
                       refused_past={"below": -0.001}, refused_cause={"below": {"kind": "cash",
                                                                               "option": "condo"}})
    # judge10 T2: the side ends at the refusal, said as its own clause
    assert if_different(_raw(), "condo.value_growth_rate", changes, 0.04) == (
        "below 0%, buying now isn't possible with your savings; above 5% a year: buying "
        "now is clearly the cheapest")   # rev-r16 L2: the refusal's edge as the ends print


def test_no_step_either_way_says_the_plan_holds_and_unsettled_says_nothing(monkeypatch):
    from hde.answer_tables import if_different
    _names(monkeypatch)
    assert if_different(_raw(), "condo.value_growth_rate", _changes([], []), 0.04) == (
        "same answer anywhere from 0% a year to 10% a year")
    assert if_different(_raw(), "condo.value_growth_rate",
                        {"unsettled": "why", "stated": "rent"}, 0.04) is None


def test_the_losing_line_counts_each_search_and_refuses_an_unsettled_one(monkeypatch):
    from hde.answer_tables import losing_line
    _names(monkeypatch)
    rows = [{"label": "Condo prices", "source": "my guess", "keys": ["condo.value_growth_rate"]},
            {"label": "Condo fee", "source": "my guess", "keys": ["condo.monthly_fee"]}]
    grow = _changes([], [_s(0.05, 0.0501, 0.06, "condo", False),
                         _s(0.06, 0.0601, 0.07, "condo", True)])
    fee = {"stated": "rent", "searched": [100, 600],
           "steps": {"holds": None, "below": [_s(200, 150, 199, "condo", True)], "above": []}}
    entries = [{"key": "condo.value_growth_rate", "cheapest_changes": grow},
               {"key": "condo.monthly_fee", "cheapest_changes": fee}]
    raw = _raw()
    # judge12 J4: only where it turns clearly the cheapest (the 5% step, inside
    # a tie, is the cell's to say); rev-r16 L3: the cells' figures
    assert losing_line(None, raw, rows, entries, "condo", "buying now") == (
        "Of the guesses I tested, two could make buying now clearly the cheapest: condo prices "
        "above 6%; condo fee below $200.")
    assert losing_line(None, raw, rows, entries[:1], "condo", "buying now") == (
        "Of the guesses I tested, only one could make buying now clearly the cheapest: condo "
        "prices above 6%.")
    # a guess that only brings it into a tie is no find
    tie_only = [{"key": "condo.value_growth_rate",
                 "cheapest_changes": _changes([], [_s(0.05, 0.0501, 0.06, "condo", False)])}]
    assert losing_line(None, raw, rows, tie_only, "condo", "buying now") == (
        "None of the guesses I tested makes buying now clearly the cheapest, within the "
        "ranges searched.")
    assert losing_line(None, raw, rows, entries, "wait", "buying after year 3") == (
        "None of the guesses I tested makes buying after year 3 clearly the cheapest, within the "
        "ranges searched.")
    unsettled = [entries[0], {"key": "condo.monthly_fee",
                              "cheapest_changes": {"unsettled": "why", "stated": "rent"}}]
    assert losing_line(None, raw, rows, unsettled, "condo", "buying now") is None
    assert losing_line(None, raw, rows, [], "condo", "buying now") is None
    assert losing_line(None, raw, rows, entries, None, "") is None


def test_an_all_cash_run_owes_no_mortgage_and_names_one_home_once():
    raw = _raw("examples/basic_config.yaml")
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    line = doc["ranking"]["method_line"]
    assert "mortgage" not in line, line
    assert "the home sold, minus selling costs." in line, line


def test_every_run_pricing_two_plans_has_the_table():
    """The friend's voice opens every answer on it: no wait or take-home needed."""
    raw = _raw("examples/mortgage_house_vs_rent.yaml")
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert doc["ranking"]["columns"] == ["If you...",
                                         "Over 20 years, compared with the cheapest path"]
    assert "warning_notes" in doc


def test_a_two_plan_run_says_its_flips_in_the_table_too():
    """A run with no wait carries the pair's crossings, not cheapest_changes;
    its guesses' rows still say what would change the answer (a flip
    dropped is below the floor), measured true just past each threshold."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    keys = ["house.value_growth_rate", "house.annual_maintenance_rate"]
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, break_evens=keys)
    assert all("cheapest_changes" not in e for e in doc["break_evens"])
    rows = {r["keys"][0]: r for r in doc["ranking"]["numbers"]}
    for key in keys:
        assert _check_leads(raw, key) >= 1, key
    assert rows[keys[0]]["if_different"] == ("below 2.72% a year: buying now and renting come out "
                                             "about even; below 2.03% a year: renting is clearly the "
                                             "cheapest; same answer even at 5% a year")
    # the losing plan's line reads the same steps
    assert doc["ranking"]["losing_line"].startswith(
        'Of the guesses I tested, two could make renting clearly the cheapest: ')


def test_a_renewal_ladder_of_its_own_is_a_row_of_its_own():
    """A ladder that is not today's rate again is its own guess: its own row,
    its own source; at today's rate it rides the rate's row."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=[0.045, 0.055])
    raw["sources"].update({"house.mortgage_renewal_years": "user",
                           "house.mortgage_renewal_rates": "assistant"})
    rows = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    by_label = {r["label"]: r for r in rows}
    assert by_label["Mortgage rate"]["figure"] == "4.50%"
    assert by_label["Mortgage rate"]["keys"] == ["house.mortgage_rate"]
    assert by_label["Rate at renewal"] == {
        "label": "Rate at renewal", "figure": "4.50% then 5.50%", "source": "my guess",
        "if_different": None, "keys": ["house.mortgage_renewal_rates"]}
    # today's rate again, typed by the assistant beside the person's quote
    raw["house"]["mortgage_renewal_rates"] = [0.045]
    rows = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (renewal,) = [r for r in rows if r["label"] == "Rate at renewal"]
    assert renewal["figure"] == "4.50%, today's rate again"
    # the same source: one row
    raw["sources"]["house.mortgage_renewal_rates"] = "user"
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    assert "Rate at renewal" not in {r["label"] for r in rows}
    (rate,) = [r for r in rows if r["label"] == "Mortgage rate"]
    assert rate["figure"] == "4.50%, now and at renewal"


def test_growth_at_inflation_says_just_inflation_in_either_mode():
    """Measured on the goldens: a real-mode run with rates as quoted printed
    "rise 2.10% a year" for the engine's own 0%-real default, without the
    "just inflation" a nominal run says of the same figure."""
    def growth(rel):
        doc = run_document(_raw(rel), today=TODAY, monte_carlo=False)
        (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == "Condo prices"]
        return row["figure"]
    assert growth("examples/income_shock.yaml") == "rise 2.10% a year, just inflation"
    assert growth("examples/first_time_buyer_montreal.yaml") == "rise 2.10% a year, just inflation"
    assert growth("examples/basic_config.yaml") == "stay flat"   # rev-r14: no 0.00%
    # a figure off inflation never says it
    assert growth("examples/rent_vs_condo_vs_house.yaml") == "rise 2.00% a year"


def test_growth_typed_real_at_zero_is_just_inflation_and_off_zero_is_not():
    raw = _raw("examples/rent_vs_condo_vs_house.yaml")
    raw["rates"] = "real"
    # zero real growth rises with inflation: never a bare "stay flat" (rev-r14 review)
    # the lead (2026-12-09): "0.00% real" is jargon; the fine print keeps it
    for growth, said in ((0.0, "rise only with inflation, no faster"),
                         (0.01, "rise 1.00% real a year")):
        raw["condo"]["value_growth_rate"] = growth
        doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
        (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == "Condo prices"]
        assert row["figure"] == said


def test_the_renters_pile_rides_the_savings_row_only_when_it_is_the_same_money():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    rows = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (savings,) = [r for r in rows if r["label"] == "Savings"]
    assert "rent.invested_down_payment" in savings["keys"]
    assert sum("rent.invested_down_payment" in r["keys"] for r in rows) == 1
    raw["rent"]["invested_down_payment"] = 60_000
    raw["tax"]["renter_capital"]["tfsa"] = 60_000
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (savings,) = [r for r in rows if r["label"] == "Savings"]
    assert "rent.invested_down_payment" not in savings["keys"]
    (pile,) = [r for r in rows if r["keys"] == ["rent.invested_down_payment"]]
    assert pile["figure"] == "$60,000"


def test_a_figure_the_person_gave_has_no_flip_cell_even_when_broken_even():
    """The ruling: "Rows for user figures have no flip cell"."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                       break_evens=["house.initial_value"])
    (price,) = [r for r in doc["ranking"]["numbers"] if "house.initial_value" in r["keys"]]
    assert price["source"] == "you" and price["if_different"] is None
    raw["sources"]["house.initial_value"] = "assistant"
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=["house.initial_value"])
    (price,) = [r for r in doc["ranking"]["numbers"] if "house.initial_value" in r["keys"]]
    assert price["source"] == "my guess" and price["if_different"]


def test_the_persons_quoted_rate_stays_theirs_beside_a_guessed_renewal():
    """The flow's intake: the person quotes the rate, the assistant types the
    renewal at that same figure. One "now and at renewal" row took the
    guess's source and called the person's own quote "my guess"; the rate
    and its renewal share a row only when they share a source."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=raw["house"]["mortgage_rate"])
    raw["sources"].update({"house.mortgage_renewal_years": "assistant",
                           "house.mortgage_renewal_rates": "assistant"})
    assert raw["sources"]["house.mortgage_rate"] == "user"
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                       break_evens=["house.mortgage_rate", "house.mortgage_renewal_rates"])
    by_label = {r["label"]: r for r in doc["ranking"]["numbers"]}
    rate, renewal = by_label["Mortgage rate"], by_label["Rate at renewal"]
    assert (rate["figure"], rate["source"], rate["if_different"]) == ("4.50%", "you", None)
    assert renewal["figure"] == "4.50%, today's rate again"
    assert renewal["source"] == "my guess" and renewal["keys"] == ["house.mortgage_renewal_rates"]
    assert renewal["if_different"]
    # one source, one row
    raw["sources"]["house.mortgage_rate"] = "assistant"
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    assert "Rate at renewal" not in {r["label"] for r in rows}


def test_a_side_a_refusal_ends_says_why_on_a_real_run():
    """The refusal's own phrase reaches the cell (it rides the search's
    ends, which only the engine's own steps carry)."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["sources"]["house.cash_available"] = "assistant"
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=["house.cash_available"])
    (row,) = [r for r in doc["ranking"]["numbers"] if "house.cash_available" in r["keys"]]
    # judge10 T1: buying now's lead past $82,827 is still its own, said as a step
    assert row["if_different"] == (
        "below $52,557, buying now isn't possible with your savings; above $76,993: buying now "
        "is clearly the cheapest; above $82,828: buying now and saving then buying come out about "
        "even; …and the answer changes again above $129,507: ask me")
    assert _check_leads(raw, "house.cash_available", doc) >= 3
    from hde.wait import PileNeverCoversError
    with pytest.raises(PileNeverCoversError):
        _state_at(raw, "house.cash_available", 211_379)


def test_each_source_class_on_a_real_run(d_doc):
    rows = {r["label"]: r["source"] for r in d_doc["ranking"]["numbers"]}
    # the FHSA's years until a purchase are the wait's own, said in its row
    assert "The time until you buy" not in rows
    assert rows["Condo prices"] == "my guess: no source for where prices are headed"
    assert rows["Apartment rent increases"] == "a standard planning figure"
    basic = run_document(_raw("examples/basic_config.yaml"), today=TODAY, monte_carlo=False)
    assert {r["label"]: r["source"] for r in basic["ranking"]["numbers"]}[
        "House prices"] == "no source given"
    surface = run_document(_raw("tests/fixtures/uncertainty_surface.yaml"), today=TODAY,
                           monte_carlo=False)
    assert {r["label"]: r["source"] for r in surface["ranking"]["numbers"]}[
        "House mortgage rate"] == "a published figure"   # its citation is the fine print's


def test_the_method_names_insurance_and_selling_costs_only_where_priced():
    raw = _raw("examples/wait_then_buy_comfortable.yaml")
    method = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert "mortgage insurance" not in method and "minus selling costs" in method
    raw["house"]["selling_cost_rate"] = 0.0
    raw["sources"]["house.selling_cost_rate"] = "assistant"   # rev-r17 S2
    method = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert "selling costs" not in method


def test_without_a_wait_the_fhsa_years_have_their_row():
    raw = _raw()
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    raw["tax"]["fhsa"]["years_until_purchase"] = 2
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (row,) = [r for r in rows if r["keys"] == ["tax.fhsa.years_until_purchase"]]
    assert row["figure"].startswith("2") and row["source"] == "you"


# --- a clause holds to the end of what it claims (ruling 2026-12-09; judge11 C1) ---------

def _plans(text, known):
    """The plans a list of names says ("a, b and c"), read by the table's
    names, some of which hold an "and" of their own."""
    # rev-r17 L3: a list where a name holds "and" quotes every name
    out, rest = set(), text.replace('"', "").strip().lower()
    while rest:
        name = max((k for k in known if rest.startswith(k)), key=len, default=None)
        assert name is not None, (text, known)
        out.add(name)
        rest = rest[len(name):]
        rest = rest[2:] if rest.startswith(", ") else rest[5:] if rest.startswith(" and ") else rest
    return out


def _group(lead, known):
    """The tie group a printed short version names."""
    head = lead.split(";")[0].rstrip(".")
    if head.endswith(" is clearly the cheapest"):
        return _plans(head[:-len(" is clearly the cheapest")], known)
    return _plans(head.split(" come out about even")[0], known)


def _after(was, words, known):
    """The tie group a cell's clause says follows `was`."""
    if words.endswith(" is clearly the cheapest"):
        return _plans(words[:-len(" is clearly the cheapest")], known)
    if words.endswith(" come out about even"):
        return _plans(words[:-len(" come out about even")], known)
    group = set(was)
    # judge12 J5: the lead's own words, never "the tie"
    for part in re.split(r"(?<= about even too) and |(?<= no longer about even) and ", words):
        if part.endswith(" out about even too"):
            group |= _plans(re.sub(r" comes? out about even too$", "", part), known)
        else:
            assert part.endswith(" no longer about even"), words
            group -= _plans(re.sub(r" (is|are) no longer about even$", "", part), known)
    return group


def _check_leads(raw, key, doc=None):
    """judge11 C1's oracle, read off the printed lead and not the cell's
    scan: between two printed thresholds (or a threshold and the run's
    value, or the last and the searched end) the lead is one sentence, and
    across each threshold it changes; a side a refusal ends is refused just
    past its edge and not before it (judge10 T2). Returns the clauses read."""
    from hde.config import ConfigValidationError
    if doc is None:
        doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, break_evens=[key])
    entry = next(e for e in doc["break_evens"] if e["key"] == key)
    # a two-plan run carries its pair's crossings, its steps read in the table
    lo, hi = entry["cheapest_changes"]["searched"] if "cheapest_changes" in entry \
        else entry["searched"][0]
    cell = next(r["if_different"] for r in doc["ranking"]["numbers"] if key in r["keys"])
    assert cell, key
    assert "more further out" not in cell
    at = entry.get("base_value")
    if at is None:
        from hde.sweep import inherited_value
        at = inherited_value(raw, key)[0]
    pct = "%" in cell
    eps = 0.00006 if pct else 1.0           # past a figure printed to 2 decimals
    read = 0
    here = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]["lead"]
    known = [r["label"].lower() for r in doc["ranking"]["rows"]]
    for direction, edge in (("below", lo), ("above", hi)):
        sign = -1 if direction == "below" else 1
        cuts, words, end = [], [], edge
        for clause in cell.split("; "):
            t = _TAIL.search(clause)
            if t and t.group(1) == direction:
                end = float(t.group(2).replace(",", "")) / (100 if t.group(3) else 1)
                continue
            refused = re.search(rf"{direction} \$?([\d,.]+)(%?), .*(isn't possible with your "
                                r"savings|never covers the purchase)$", clause)
            if refused:
                at_edge = float(refused.group(1).replace(",", "")) / (100 if refused.group(2) else 1)
                _state_at(raw, key, at_edge - sign * eps)
                with pytest.raises((ConfigValidationError, ValueError)):
                    _state_at(raw, key, at_edge + sign * eps)
                end = at_edge
                read += 1
                continue
            m = _CLAUSE.match(clause)
            if m and m.group(1) == direction:
                cuts.append(float(m.group(2).replace(",", "")) / (100 if m.group(3) else 1))
                words.append(m.group(4))
                read += 1
        ends = [at, *cuts, end]
        seen = here
        for n, (a, b) in enumerate(zip(ends, ends[1:])):
            if sign * (b - a) <= 2 * eps:
                continue
            # judge11 coarsening: a dense sweep, every point reading one state
            inside = [a + sign * max(abs(b - a) * f, eps) for f in (0.02, 0.1, 0.25, 0.4)] + \
                     [0.5 * (a + b)] + \
                     [b - sign * max(abs(b - a) * f, eps) for f in (0.4, 0.25, 0.1, 0.02)]
            leads = {_lead_at(raw, key, v) for v in inside} - {None}
            assert len(leads) == 1, (direction, a, b, leads, cell)
            (now,) = leads
            if n == 0:
                assert now == here, (direction, a, b, now, cell)
            else:
                assert now != seen, (direction, a, b, now, cell)
                # and the clause's words say the change from the state before
                assert _after(_group(seen, known), words[n - 1], known) == _group(now, known), (
                    direction, a, b, seen, now, words[n - 1])
                assert not re.search(r"\bit\b", words[n - 1]), words[n - 1]   # rev-r16 B1
            seen = now
    return read


def test_d_growth_cell_names_where_its_clause_ends(d_doc):
    (row,) = [r for r in d_doc["ranking"]["numbers"] if r["keys"][0] == "condo.value_growth_rate"]
    assert _check_leads(_d_like(), "condo.value_growth_rate", d_doc) >= 1
    # the farther winner change (buying now) is the losing line's
    assert "more further out" not in row["if_different"]
    assert "condo prices above" in d_doc["ranking"]["losing_line"]


def test_tight_price_cell_names_where_its_clause_ends():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["sources"]["house.initial_value"] = "assistant"
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                       break_evens=["house.initial_value"])
    (row,) = [r for r in doc["ranking"]["numbers"] if r["keys"][0] == "house.initial_value"]
    assert row["if_different"] == ("below $645,223: buying now is clearly the cheapest; above "
                                   "$684,362: buying now is clearly the cheapest; above $696,872: buying "
                                   "now and saving then buying come out about even; …and the answer "
                                   "changes again above $704,629: ask me")
    assert _check_leads(raw, "house.initial_value", doc) >= 1
    # renting's lead further up is the dearest plan's, said by the losing line,
    # where it turns clear (judge12 J4; $748,934 brings it only into a tie)
    assert doc["ranking"]["losing_line"] == ("Of the guesses I tested, only one could make renting "
                                             "clearly the cheapest: house price above $781,551.")


# --- rev-r14 (2026-12-09): the source column never lies ---------------------------------

def _rows_of(raw, **kw):
    return run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, **kw)["ranking"]["numbers"]


def _by_label(rows):
    return {r["label"]: r for r in rows}


def test_no_renewal_typed_says_only_the_rate():
    """B1: "now and at renewal | you" on every example while its own warning
    said renewal risk is not modelled. With no ladder the row says the rate."""
    rows = _by_label(_rows_of(_raw("examples/wait_then_buy_tight.yaml")))
    assert "now and at renewal" not in rows["Mortgage rate"]["figure"]
    assert rows["Mortgage rate"]["keys"] == ["house.mortgage_rate"]


@pytest.mark.parametrize("guessed, mine, theirs", [
    ("income.monthly_take_home", ("Income", "$72,000 a year"),
     ("Take-home pay", "$4,400 a month after tax")),
    ("rent.move_out_year", ("Paid at home", "$300 a month"), ("When you'd move out", "in 2 years")),
    # accounts of two sources: each account a row of its own
    ("tax.fhsa.balance", ("Savings", "$35,000"), ("In the FHSA", "$16,000")),
    ("wait.years", ("Put aside each month", "$1,500"), ("How long you'd save", "2 years, then buy")),
])
def test_a_row_over_keys_of_two_sources_splits_by_source(guessed, mine, theirs):
    """B2: a row over several keys took the first source not the person's,
    calling the person's own figure a guess."""
    raw = _raw()
    raw["sources"][guessed] = "assistant"
    rows = _by_label(_rows_of(raw))
    assert (rows[mine[0]]["figure"], rows[mine[0]]["source"]) == (mine[1], "you")
    assert (rows[theirs[0]]["figure"], rows[theirs[0]]["source"]) == (theirs[1], "my guess")
    assert guessed in rows[theirs[0]]["keys"] and guessed not in rows[mine[0]]["keys"]


def test_cost_lines_each_have_a_row_and_a_guessed_one_its_cell():
    """S1 and T3: the tax bill typed as cost lines had no row; each line is a
    row of its own source, and a guessed line broken even has its cell."""
    raw = _raw()
    rows = _by_label(_rows_of(raw))
    assert rows["Municipal tax"]["figure"].endswith(" a year")
    assert rows["Municipal tax"]["source"] == "you" and rows["School tax"]["source"] == "you"
    raw["sources"]["condo.other_recurring_costs"] = "assistant"
    key = "condo.other_recurring_costs.municipal_tax.annual_amount"
    rows = _by_label(_rows_of(raw, break_evens=[key]))
    assert rows["Municipal tax"]["source"] == "my guess" and rows["Municipal tax"]["keys"] == [key]
    assert rows["Municipal tax"]["if_different"]


def test_a_break_even_on_a_merged_rows_second_key_fills_its_cell():
    """S2: only keys[0] was read."""
    raw = _raw()
    raw["sources"].update({"income.annual_income": "assistant",
                           "income.monthly_take_home": "assistant"})
    rows = _by_label(_rows_of(raw, break_evens=["income.monthly_take_home=1000:8000"]))
    assert rows["Income"]["keys"] == ["income.annual_income", "income.monthly_take_home"]
    assert rows["Income"]["if_different"]


def test_different_selling_credits_are_joined_with_or():
    """S3: the condo or the house is sold, never both."""
    import sys
    sys.path.insert(0, str(REPO / "tests"))
    from test_plan_names import _condo_and_house
    raw = _condo_and_house()
    raw["condo"]["selling_cost_rate"] = 0.0
    raw["sources"]["condo.selling_cost_rate"] = "assistant"
    method = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert ("the condo sold, minus what's left on the mortgage, or the house sold, minus "
            "selling costs and what's left on the mortgage, or, if you rented") in method


def test_one_year_is_one_year():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["years"] = 1
    raw.pop("wait")
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    ranking = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]
    said = " ".join([*ranking["columns"], ranking["method_line"],
                     *(r["figure"] for r in ranking["numbers"])])
    assert "1 years" not in said and "1 year" in said


def test_growth_at_zero_inflation_just_stays_flat():
    rows = _by_label(_rows_of(_raw("examples/basic_config.yaml")))
    assert rows["Condo prices"]["figure"] == "stay flat"


def test_sources_never_print_an_anchors_name(d_doc):
    rows = _by_label(d_doc["ranking"]["numbers"])
    assert rows["Apartment rent increases"]["source"] == "a standard planning figure"
    assert rows["Condo prices"]["source"] == "my guess: no source for where prices are headed"


def test_a_guessed_rate_says_the_later_loan_takes_it_too(d_doc):
    rows = _by_label(d_doc["ranking"]["numbers"])
    assert rows["Mortgage rate"]["figure"].endswith(", also used for buying later")


def test_a_float_dust_loan_is_no_mortgage():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    # $650,000 + $10,360 of closing costs, less fifty cents: a loan of float dust
    raw["house"]["cash_available"] = 660_359.5
    del raw["wait"]
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    method = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["method_line"]
    assert "mortgage" not in method, method


def test_a_guessed_rate_is_a_typical_bank_rate_not_a_quote():
    """rev-r14 low: "quoted" claimed a quote nobody got; the guess says what it is."""
    rate = _by_label(_rows_of(_d_like()))["Mortgage rate"]
    assert rate["source"] == "my guess"
    assert rate["figure"].startswith("4.01% (a typical bank rate), ")
    assert "quoted" not in rate["figure"]
    mine = _by_label(_rows_of(_raw("examples/wait_then_buy_tight.yaml")))["Mortgage rate"]
    assert mine["source"] == "you" and "typical bank rate" not in mine["figure"]


@pytest.mark.parametrize("fixture", ["living", "d", "tight"])
def test_no_row_mixes_sources_whichever_figure_is_guessed(fixture):
    """rev-r14 B2's class: flip each sourced key to the other side in turn;
    every row's keys must then share one source."""
    from hde.answer_tables import source
    from hde.config import load_config_dict
    base = {"living": _raw, "d": _d_like,
            "tight": lambda: _raw("examples/wait_then_buy_tight.yaml")}[fixture]()
    for key, said in base.get("sources", {}).items():
        raw = copy.deepcopy(base)
        raw["sources"][key] = "user" if said != "user" else "assistant"
        spec = load_config_dict(copy.deepcopy(raw))
        for row in _rows_of(raw):
            kinds = {source(spec, raw, k) for k in row["keys"]}
            assert len(kinds) == 1, (key, row["label"], row["keys"], kinds)


def test_accounts_of_one_guessed_source_stay_one_row():
    """rev-r14 close-out: accounts that share a source other than the cash's
    are one "Where the savings sit" row; only mixed accounts go one by one."""
    raw = _raw()
    raw["sources"].update({"tax.fhsa.balance": "assistant", "tax.renter_capital.tfsa": "assistant"})
    rows = _by_label(_rows_of(raw))
    sit = rows["Where the savings sit"]
    assert (sit["figure"], sit["source"]) == ("$16,000 FHSA, $19,000 TFSA", "my guess")
    assert "In the FHSA" not in rows and rows["Savings"]["source"] == "you"


def test_a_growth_row_that_stays_flat_covers_its_zero_growth_warning():
    """rev-r14: "stay flat" prints no %, yet it is the warning's 0.0%."""
    doc = run_document(_raw("examples/basic_config.yaml"), today=TODAY, monte_carlo=False)
    (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == "Condo prices"]
    assert row["figure"] == "stay flat"
    (note,) = [n for w, n in zip(doc["warnings"], doc["warning_notes"])
               if w.startswith("condo.value_growth_rate=0.0%")]
    assert note == {"covered_by": "numbers"}



# --- judge10 T1: a lead that turns clear on the same side says both steps -------------

def _c_like():
    """Trial C's renewal shape on the tight example: the person's rate, the
    assistant's renewal at the same rate, a 15-year stay."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"].update(mortgage_renewal_years=5, mortgage_renewal_rates=raw["house"]["mortgage_rate"])
    raw["sources"].update({"house.mortgage_renewal_rates": "assistant",
                           "house.mortgage_renewal_years": "assistant"})   # rev-r17 S2: a figure that gets a row once listed is listed
    raw["years"] = 15
    return raw


def test_a_renewal_lead_that_turns_clear_says_both_steps():
    """judge10 T1 (A's and C's renewal): "(still close, up to 6.62%)" read as
    if renting's lead ended there; past it renting clearly wins."""
    raw = _c_like()
    (row,) = [r for r in _rows_of(raw, break_evens=["house.mortgage_renewal_rates"])
              if r["label"] == "Rate at renewal"]
    assert row["if_different"] == ("below 4.44%: buying now is clearly the cheapest; above 5.31%: "
                                   "renting comes out about even too; above 6.56%: saving then "
                                   "buying is no longer about even; …and the answer changes again "
                                   "above 6.62%: ask me")
    _check_leads(raw, "house.mortgage_renewal_rates")


@pytest.mark.parametrize("key, cell", [
    ("condo.monthly_fee", ("below $140 a month: saving then buying is clearly the cheapest; "
                           "above $353 a month: moving out later and renting is clearly the cheapest")),
    ("condo.value_growth_rate", ("below 2.09% a year: moving out later and renting is clearly the "
                                 "cheapest; above 2.81% a year: saving then buying is clearly the "
                                 "cheapest; above 3.71% a year: buying now and saving then buying come "
                                 "out about even; …and the answer changes again above 4.58% a year: "
                                 "ask me")),
])
def test_d_fee_and_growth_say_both_steps(d_doc, key, cell):
    """judge10 T1 (D's fee and growth)."""
    (row,) = [r for r in d_doc["ranking"]["numbers"] if r["keys"][0] == key]
    assert row["if_different"] == cell
    _check_leads(_d_like(), key, d_doc)



# --- judge10 T2: a cell that ends at a refusal says so -----------------------------------

def test_a_cell_whose_steps_run_into_a_refusal_ends_with_it(d_doc):
    """judge10 T2 (D's closing costs): past $6,100 buying now is refused for
    want of cash; the cell stopped at renting's win and never said so."""
    from hde.config import ConfigValidationError
    raw = _d_like()
    (row,) = [r for r in _rows_of(raw, break_evens=["condo.purchase_costs"])
              if r["keys"] == ["condo.purchase_costs"]]
    assert row["if_different"].endswith(("; above $2,161: moving out later and renting is clearly "
                                         "the cheapest; above $6,100, buying now isn't possible "
                                         "with your savings"))
    assert _state_at(raw, "condo.purchase_costs", 6_099)
    with pytest.raises((ConfigValidationError, ValueError)):
        _state_at(raw, "condo.purchase_costs", 6_101)



# --- judge10 T3: every guess is in the table ---------------------------------------------

@pytest.mark.parametrize("fixture, key", [
    ("d", "condo.mortgage_term_years"), ("d", "condo.mortgage_renewal_years"),
    ("tight", "house.annual_maintenance_rate"), ("tight", "house.purchase_costs"),
])
def test_every_figure_the_assistant_typed_has_a_row(fixture, key):
    """judge10 T3: amortization, the renewal term and upkeep were guesses with
    no row, so no break-even could reach the person."""
    raw = _d_like() if fixture == "d" else _raw("examples/wait_then_buy_tight.yaml")
    assert raw["sources"][key] == "assistant"
    (row,) = [r for r in _rows_of(raw) if key in r["keys"]]
    assert row["source"] == "my guess"


def test_settings_the_person_never_reads_get_no_row():
    """The run's own settings stay in the fine print."""
    keys = {k for r in _rows_of(_d_like()) for k in r["keys"]}
    assert not keys & {"economic.mode", "condo.mortgage_insurance", "condo.land_transfer_tax",
                       "simulation.num_sims", "simulation.random_seed"}


def test_the_cap_is_raised_and_the_flow_splits_past_it():
    """judge10 T3: the cap rises from 3 to 5 (what fits the run limit at the
    other caps: tests/test_wait_connector.py); past it the flow splits."""
    from hde import connector_work as work
    assert work.Limits().break_evens == 5
    # judge11 C2: past it the engine names the next calls, five to a call;
    # rev-r16 S2: each later call names the keys searched before
    assert ("then on the first reply's [next call] lines, break_even_done listing every key "
            "searched before: their cells fill its table's rows verbatim"
            in work.answer_flow_section("Before calling housing_compare"))



# --- judge10 T4: a first home nobody asked about ----------------------------------------

@pytest.mark.parametrize("said", [None, "assistant"])
def test_a_first_home_the_person_never_gave_says_so(said):
    """judge10 T4 (C: first_time_buyer=false, unattributed): "no source
    given" hid that nobody asked; a first home adds Québec's credit."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"]["first_time_buyer"] = False
    del raw["sources"]["house.first_time_buyer"]
    if not said:
        # rev-r17 S2 (the lead's ruling): typed and left out of a block, the
        # switch that prints a row is refused, not said as a guess
        from hde.run import RunRefused
        with pytest.raises(RunRefused, match="not listed: house.first_time_buyer"):
            run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
        return                       # the assistant's case below says the rest
    else:
        raw["sources"]["house.first_time_buyer"] = said
    row = _by_label(_rows_of(raw))["First home"]
    assert (row["figure"], row["source"]) == (
        "no", "my guess: you didn't say; a first home adds a Québec credit")
    ontario = copy.deepcopy(raw)
    ontario["province"] = "ON"
    assert _by_label(_rows_of(ontario))["First home"]["source"] == "my guess: you didn't say"
    raw["house"]["first_time_buyer"] = True
    assert _by_label(_rows_of(raw))["First home"]["source"] == "my guess: you didn't say"
    raw["sources"]["house.first_time_buyer"] = "user"
    assert _by_label(_rows_of(raw))["First home"]["source"] == "you"


def test_the_first_home_row_prints_untyped_and_says_what_the_credit_changes():
    """judge12 J1 (trial 14 A: untyped, no First home row, while a first home
    moved renting from 4.39% to 6.00% behind the cheapest): the row prints on
    every run that buys, and its cell is computed from a run with the switch
    flipped, never written by hand."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    del raw["house"]["first_time_buyer"]
    del raw["sources"]["house.first_time_buyer"]
    raw["rent"]["monthly_rent"] = 2_397      # renting at 3.45%, inside the tie
    row = _by_label(_rows_of(raw))["First home"]
    assert (row["figure"], row["source"]) == (
        "no", "my guess: you didn't say; a first home adds a Québec credit")
    assert row["if_different"] == "yes: renting is no longer about even"   # J5 words
    # the cell is the flipped run's own: typed yes there gives the same lead
    flipped = copy.deepcopy(raw)
    flipped["house"]["first_time_buyer"] = True
    flipped["sources"]["house.first_time_buyer"] = "user"
    plain = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)["ranking"]
    other = run_document(flipped, today=TODAY, monte_carlo=False)["ranking"]
    assert "renting" in plain["lead"].split(" come out about even")[0].lower()
    assert "renting" not in other["lead"].split(" come out about even")[0].lower()
    # the other way round, said by the assistant: the cell names the "no"
    guessed = copy.deepcopy(flipped)
    guessed["sources"]["house.first_time_buyer"] = "assistant"
    assert _by_label(_rows_of(guessed))["First home"]["if_different"] == (
        "no: renting comes out about even too")
    # nothing moves: the cell says so; the person's own answer gets none
    raw["rent"]["monthly_rent"] = 2_550
    assert _by_label(_rows_of(raw))["First home"]["if_different"] == "yes: same answer"
    assert _by_label(_rows_of(flipped))["First home"]["if_different"] is None


def test_the_first_home_cell_skips_a_refusal_and_lets_a_changed_path_file_through(monkeypatch):
    """judge12 J1: a flipped config the engine refuses (an FHSA with no first
    home) leaves no cell; a path file that changed between loads is not a
    refusal and is never swallowed into a missing cell."""
    import hde.config as config_mod
    from hde.ranking import _first_home_cell
    from hde.rate_paths import RatePathsChanged
    raw = _raw("examples/wait_then_buy_tight.yaml")
    row = {"label": "First home", "figure": "no", "source": "my guess", "if_different": None}

    def refuse(_):
        raise config_mod.ConfigValidationError("tax.fhsa needs an owned option with first_time_buyer")
    monkeypatch.setattr(config_mod, "load_config_dict", refuse)
    _first_home_cell(raw, [row], {"house": 1.0, "rent": 2.0}, 0.05, {})
    assert row["if_different"] is None

    def changed(_):
        raise RatePathsChanged("'rates.json' changed since this process first read it")
    monkeypatch.setattr(config_mod, "load_config_dict", changed)
    with pytest.raises(RatePathsChanged):
        _first_home_cell(raw, [row], {"house": 1.0, "rent": 2.0}, 0.05, {})


def test_the_closing_asks_about_a_first_home_nobody_gave():
    from hde import connector_work as work
    last = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("9. "))
    assert '"is this your first home?" if the First home row\'s source isn\'t "you"' in last



# --- judge10 T5: the lender test's direction reaches the person --------------------------

def test_the_lender_sentence_says_which_plans_its_omission_flatters(d_doc):
    """judge10 T5: "8.9 points the run does not show, toward buying" was
    tagged as said by the causes part, which quotes the lender sentence; that
    sentence never said which way the omission leans."""
    (line,) = [w for w in d_doc["warnings"] if w.startswith("lender test:")]
    assert line.endswith(' The comparison leaves this test out, which flatters buying now and '
                         'saving then buying.')
    unpriced = [w for w in d_doc["warnings"] if ": unpriced — at the minimum qualifying" in w]
    assert unpriced and all(("toward buying" in w) or ("toward waiting" in w) for w in unpriced)



# --- judge10 T6: the money-left chart matches the table ----------------------------------

def test_the_money_left_chart_draws_what_the_table_says(d_doc):
    """judge10 T6: the table's year-1 cell is after the saving ($2,600), the
    chart's renting and buying-later lines were before it ($4,100)."""
    from hde.charts import chart_specs
    (money,) = [c for c in chart_specs(d_doc["series"], "condo", at_home_until=2)
                if c["name"] == "money-left"]
    lines = {l["label"]: l for l in money["lines"] if l["label"]}
    rows = {r["option"]: r for r in d_doc["ranking"]["rows"]}
    starts = {"Moving out later and renting": "rent", "Saving then buying": "wait",
              "Buying now": "condo"}
    for head, option in starts.items():
        line = lines[head]
        assert round(line["y"][0]) == rows[option]["money_left_y1"], head
        assert round(line["y"][3]) == int(rows[option]["cells"][3].replace("$", "").replace(",", ""))
    assert ("Moving out later and renting and saving then buying are drawn after the saving, "
            "in years 1–3." in money["caption"])
    assert not any("left to live on after the saving" in (l["label"] or "") for l in money["lines"])


def test_renting_and_buying_later_share_the_saving_years(d_doc):
    """judge10 T6 (A's identical year-1 column): while the wait rents, it
    rents what renting rents and saves what it saves, so both cells agree."""
    left = d_doc["series"]["money_left"]
    k = d_doc["series"]["wait_build"]["purchase"]["year"]
    assert left["wait"][:k] == left["rent"][:k]
    rows = {r["option"]: r for r in d_doc["ranking"]["rows"]}
    assert rows["wait"]["cells"][2] == rows["rent"]["cells"][2]



# --- judge10 R1, R4, R5: the flow's length, its words, its order -------------------------

def _part(n):
    from hde import connector_work as work
    return next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith(f"{n}. "))


def test_the_rerun_offer_comes_before_the_table():
    """judge10 R5."""
    assert _part(3).startswith('3. "That rests on these numbers. If any is off, say so and '
                               'I\'ll rerun it.", then a table')


def test_the_tail_says_at_most_three_things_and_points_at_the_rest():
    """judge10 R1: every warning still reaches the person, the rest in one line."""
    tail = _part(8)
    assert "at most three warnings not said above" in tail
    assert 'one line, "Also in the fine print:", a few words for each other' in tail   # judge11 C6
    assert "flags" not in tail


def test_the_flow_bans_the_engines_own_words():
    """judge10 R4."""
    from hde import connector_work as work
    rule = next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith("A friend explaining"))
    for word in ('"engine"', '"flags"', '"nominally"'):
        assert word in rule, word



# --- judge10 R3: one name per path, the table's --------------------------------------------

# judge11 C4: one unquoted plain name per path; the labels the table once
# used, quoted or not, and the read-back's names never reach these lines
_OLD_NAMES = re.compile(r'"|\b(?:[Bb]uying after year|[Kk]eep renting|[Ss]ave for \d|[Bb]uy now|'
                        r'[Mm]ove out in \d)')


def test_every_line_the_answer_quotes_names_a_path_as_the_table_does(d_doc):
    """judge10 R3: the table said "Buy now", the lead "buying now", the
    cells "renting": one path, three names. judge11 C4: one unquoted plain
    name per path, the table's label in lower case, with no number in it."""
    r = d_doc["ranking"]
    lender = [w for w in d_doc["warnings"] if w.startswith("lender test:")]
    cells = [row["if_different"] for row in r["numbers"] if row["if_different"]]
    labels = [row["label"].lower() for row in r["rows"]]
    for line in [r["lead"], r["losing_line"], r["wait_down_line"], r["squeeze_line"],
                 r["method_line"], r["fhsa_line"], *lender, *cells]:
        # rev-r17 L3: a quote wraps only a table name, in a list where one holds "and"
        quoted = re.findall(r'"([^"]*)"', line)
        assert all(q.lower() in labels for q in quoted), (line, quoted)
        assert not quoted or any(" and " in q for q in quoted), line
        assert not _OLD_NAMES.search(re.sub(r'"[^"]*"', "", line)), line
    assert r["lead"] == ('"Saving then buying" and "moving out later and renting" come out about '
                         "even, so close that a small change could flip it; buying now costs "
                         "clearly more than the cheapest.")
    assert [row["label"] for row in r["rows"]] == ["Moving out later and renting",
                                                   "Saving then buying", "Buying now"]
    assert 'buying now would take ' in lender[0]



# --- judge10 R6 and R4: the 20%-down line is one more option, said against what ----------

def test_the_twenty_down_line_is_one_more_option_a_year_past_the_wait(d_doc):
    """judge10 R6: framed as an option beside the verdict, never in it; R4:
    "wait one more year" said what it was one year beyond; judge11 C4: "wait
    4 years and you'd have 20% down"; trial 15 A K2: that read as a second
    year beside "a year later", so the year it buys is said once, as the
    plans name theirs; K3: inside the band, the lead's "about even"."""
    line = d_doc["ranking"]["twenty_down_line"]
    assert line.startswith("One more option worth knowing is buying with 20% down after year 4, "
                           "a year after the 3-year wait. That option comes out about even with "
                           "moving out later and renting, $"), line
    assert "too close to call" not in line and "Wait " not in line
    assert line.endswith("mortgage insurance and $1,524 tax on it.")
    rows = [r["cells"][0] for r in d_doc["ranking"]["rows"]]
    assert not any("20%" in cell for cell in rows)



# --- judge10 R2 and R4: no "quoted", plain words for a side that holds -------------------

@pytest.mark.parametrize("fixture", ["d", "tight"])
def test_no_line_the_answer_quotes_says_quoted(fixture):
    """judge10 R2: "4.50% quoted" in the table and the lender sentence; the
    word is the fine print's. An effective-annual rate still says so."""
    import json
    raw = _d_like() if fixture == "d" else _raw("examples/wait_then_buy_tight.yaml")
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=GUESSES if fixture == "d" else [])
    said = json.dumps(doc["ranking"]) + json.dumps([w for w in doc["warnings"]
                                                    if w.startswith("lender test:")])
    assert "quoted" not in said
    raw["house" if fixture == "tight" else "condo"]["mortgage_rate_compounding"] = "effective_annual"
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert any(r["figure"].startswith(("4.50% effective", "4.01% (a typical bank rate)"))
               for r in doc["ranking"]["numbers"] if r["label"] == "Mortgage rate")


def test_a_side_with_no_change_says_so_plainly(monkeypatch):
    """judge10 R4: "no change up to 5.00%" and "from $625" were the search's
    words."""
    from hde.answer_tables import if_different
    _names(monkeypatch)
    changes = _changes([_s(0.03, 0.0299, 0.02, "condo", True)], [])
    assert if_different(_raw(), "condo.value_growth_rate", changes, 0.04).endswith(
        "; same answer even at 10% a year")
    assert if_different(_raw(), "condo.value_growth_rate", _changes([], []), 0.04) == (
        "same answer anywhere from 0% a year to 10% a year")


def test_the_flow_says_effective_only_and_never_asks_for_quoted():
    """judge10 R2. "quoted" stays off the ban list: the read-back, quoted
    verbatim on request, keeps its rates' form."""
    rule = next(l for l in __import__("hde.connector_work", fromlist=["x"]).answer_flow_section(
        "The answer").splitlines() if l.startswith("A friend explaining"))
    assert '"effective" on rates typed so.' in rule
    assert '"quoted" on mortgage rates' not in rule



# --- judge10 follow-ups: today's rate on a side that holds; the flow's names --------------

def test_a_typed_ladder_keeps_todays_rate_in_a_side_that_holds(monkeypatch):
    """With the renewal typed, the rate row moves today's rate only; a side
    with no step, or no step at all, says so in words that read."""
    from hde.answer_tables import if_different
    _names(monkeypatch)
    one = _changes([], [_s(0.06, 0.06, 0.07, "condo", True)])
    assert if_different(_raw(), "condo.mortgage_rate", one, 0.04, True) == (
        "same answer even with today's rate at 0%; today's rate above 6%: buying now is clearly "
        "the cheapest")
    assert if_different(_raw(), "condo.mortgage_rate", _changes([], []), 0.04, True) == (
        "same answer with today's rate anywhere from 0% to 10%")


def test_the_flow_names_paths_as_the_table_does():
    """judge10 R3: the lead's clause naming the paths was cut; the rule is
    the flow's own, the causes' heading included; judge12 J9: the opening
    too (C's intro named the plans in words of its own)."""
    section = __import__("hde.connector_work", fromlist=["x"]).answer_flow_section("The answer")
    assert "Name paths only as the table does, the opening included." in section
    assert "buying now" not in section.lower()


def test_the_closing_asks_about_a_first_home_the_person_did_not_state():
    """In the flow "you" is the assistant: "not yours" read backwards."""
    part = _part(9)
    assert '"is this your first home?" if the First home row\'s source isn\'t "you"' in part


def test_a_guessed_year_count_breaks_even_without_a_bracket():
    """judge10 T3: the flow breaks even on every guess; the amortization and
    the term to each renewal are guesses with rows, and the search refused
    them for want of a bracket."""
    doc = run_document(_d_like(), today=TODAY, monte_carlo=False,
                       break_evens=["condo.mortgage_term_years", "condo.mortgage_renewal_years"])
    searched = {e["key"]: e["searched"] for e in doc["break_evens"]}
    assert searched == {"condo.mortgage_term_years": [[10, 30]],
                        "condo.mortgage_renewal_years": [[1, 10]]}


# --- rev-r15 -------------------------------------------------------------------------------

def test_a_search_with_no_step_still_says_where_a_refusal_ends_it(monkeypatch):
    """rev-r15 B1: D's closing costs read "stays ahead anywhere between $625
    and $6,100" while $6,101 is refused (the loan-to-value limit)."""
    from hde.answer_tables import if_different
    _names(monkeypatch)
    changes = _changes([], [], searched=[625.0, 6100.0], refused_past={"above": 6101.0},
                       refused_cause={"above": {"kind": "cash", "option": "condo"}})
    assert if_different(_raw(), "condo.purchase_costs", changes, 2500.0) == (
        "same answer anywhere from $625 to $6,100; above $6,100, buying now isn't possible "
        "with your savings")


def test_a_typed_cost_line_nobody_sourced_is_no_source_given():
    """rev-r15 S1: `_typed` stopped at the cost-line list, so a line the
    person typed with no `sources` entry read "my guess"."""
    raw = _d_like()
    del raw["sources"]      # judge11 C3: with a block naming the person's figures, refused
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    lines = {r["label"]: r["source"] for r in doc["ranking"]["numbers"]
             if any(".other_recurring_costs." in k for k in r["keys"])}
    assert lines and set(lines.values()) == {"no source given"}, lines



_UNLISTED = "Refused: a sources block lists every figure the table prints; not listed: "


def test_a_sources_block_must_list_every_figure_the_table_shows():
    """judge11 C3: C showed "no source given" on years, the saving years and
    the TFSA while a sources block was present; the person's figures read as
    nobody's. With a block, a figure the table would print unsourced is
    refused before the run, naming every such key (rev-r16 B2)."""
    from hde.run import RunRefused
    raw = _d_like()
    for key in ("years", "condo.other_recurring_costs"):
        del raw["sources"][key]
    with pytest.raises(RunRefused) as refused:
        run_document(raw, today=TODAY, monte_carlo=False)
    said = str(refused.value)
    assert said.startswith(_UNLISTED), said
    assert "years" in said and "condo.other_recurring_costs.unit_insurance.annual_amount" in said
    assert "condo.mortgage_rate" not in said


@pytest.mark.parametrize("block", [
    # rev-r16 L1: any block, not only one holding both user and assistant keys
    {"house.value_growth_rate": "assistant"},
    # an anchors-only block too (rev-r17 S3: stated in the input contract)
    {"economic.inflation_rate": "anchor:economic.inflation_rate.nominal_planning"},
    # and one row's figure left out of a full block
    "all but one",
])
def test_the_unlisted_refusal_reaches_every_door(block, tmp_path, monkeypatch, capsys):
    """rev-r16 B2: raised inside document(), after the run, it reached the
    connector as "engine failed … ConfigValidationError", --json as a
    traceback, and text mode exited 0 with no refusal."""
    import json as _json
    import sys as _sys

    import yaml

    from hde.cli import main as cli_main
    from hde.connector_work import handle
    raw = _raw("examples/wait_then_buy_tight.yaml")
    if block == "all but one":
        missing = "years"
        del raw["sources"][missing]
    else:
        raw["sources"] = dict(block)
        missing = "house.initial_value"
    reply = handle({"op": "compare", "config": raw, "today": TODAY.isoformat()})
    assert reply["outcome"] == "refused", reply
    assert _UNLISTED in reply["text"] and missing in reply["text"], reply["text"]
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump(raw))
    for flags in ([], ["--json"]):
        monkeypatch.setattr(_sys, "argv", ["hde", str(cfg), "--no-monte-carlo", *flags])
        assert cli_main() == 1
        out = capsys.readouterr()
        assert "Traceback" not in out.err + out.out
        assert _UNLISTED in out.err and missing in out.err, out.err[-400:]


def test_a_run_with_one_plan_prints_no_table_and_is_not_refused():
    """The refusal guards the table's cells; a run pricing one plan has no
    table, so its unlisted stay is the fine print's (`unattributed`)."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    for block in ("rent", "wait", "tax", "income"):
        raw.pop(block, None)
    raw["sources"] = {k: v for k, v in raw["sources"].items()
                      if not k.startswith(("rent.", "wait.", "tax.", "income.", "years"))}
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    assert "ranking" not in doc
    assert "years" in [e["key"] for e in doc["assumptions"]["sources"]["unattributed"]]


def test_a_typed_figure_with_no_row_stays_in_the_fine_print():
    """rev-r16 B2, narrowed: the harm was a person's figure printed as "no
    source given" in the table they read. A figure the table never prints,
    listed or not (the run's own settings: the inflation rate), is refused
    nowhere, and the fine print reports it unattributed, as silence is
    reported, never inferred (2026-09)."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    del raw["sources"]["economic.inflation_rate"]
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert not [r for r in doc["ranking"]["numbers"] if "economic.inflation_rate" in r["keys"]]
    unattributed = [e["key"] for e in doc["assumptions"]["sources"]["unattributed"]]
    assert "economic.inflation_rate" in unattributed
    # broken even on, it gets a row of its own: then it is the table's
    from hde.run import RunRefused
    with pytest.raises(RunRefused, match=_UNLISTED + "economic.inflation_rate "):
        run_document(raw, today=TODAY, monte_carlo=False,
                     break_evens=["economic.inflation_rate=0.01:0.04"])


@pytest.mark.parametrize("key, value", [
    ("wait.mortgage_rate", 0.045), ("condo.fee_escalation_rate", 0.03),
    ("condo.selling_cost_rate", 0.04), ("rent.investment_return_rate", 0.05),
    ("tax.fhsa.annual_contribution", 4_000),
    # a switch that prints a row once listed is in too (the lead's ruling)
    ("condo.all_cash", False)])
def test_a_figure_that_gets_a_row_once_listed_cannot_dodge_by_staying_unlisted(key, value):
    """rev-r17 S2: a typed figure whose row comes only from being listed
    (`_generic_row`) dodged the refusal by staying unlisted: in D an unlisted
    wait.mortgage_rate of 4.5% moved the lead with no row. One predicate,
    `row_when_listed`, decides both the row and the refusal."""
    from hde.run import RunRefused
    raw = _d_like()
    node = raw
    *path, leaf = key.split(".")
    for part in path:
        node = node[part]
    node[leaf] = value
    raw["sources"].pop(key, None)
    with pytest.raises(RunRefused, match=re.escape(_UNLISTED) + ".*" + re.escape(key)):
        run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    raw["sources"][key] = "assistant"
    numbers = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    assert [r for r in numbers if key in r["keys"]], key


def test_a_figure_nobody_typed_is_never_refused_as_unlisted():
    """judge11 C3 refuses a typed figure the block leaves out; a figure the
    config omits is the engine's, said as such, and runs."""
    raw = _d_like()                  # its growth omitted: the engine's default
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    assert any(r["source"].startswith("my guess: no source") for r in rows)


# --- rev-r15 B2: a row of several figures says which one moves --------------------------

def _rate_row(break_evens):
    doc = run_document(_d_like(), today=TODAY, monte_carlo=False, break_evens=break_evens)
    (row,) = [r for r in doc["ranking"]["numbers"] if r["label"] == "Mortgage rate"]
    assert row["keys"] == ["condo.mortgage_rate", "condo.mortgage_renewal_rates"], row["keys"]
    return row["if_different"]


def test_a_merged_rows_cell_names_the_figure_each_clause_moves():
    """rev-r15 B2: with the renewal rate alone broken even, "4.01%, now and at
    renewal" showed flips that hold for the renewal rate only."""
    cell = _rate_row(["condo.mortgage_renewal_rates"])
    clauses = cell.split("; ")
    assert clauses and all(c.startswith(("the renewal rate below", "the renewal rate above",
                                         "same answer even with the renewal rate at",
                                         "…and it keeps changing with the renewal rate "))
                           for c in clauses), cell


def test_a_tied_rows_cell_is_the_joint_search_even_beside_the_renewals_own():
    """judge12 J3: with both searched, the tied row says the joint chain once,
    as the rate's (which moved the renewal too), not a chain per figure."""
    cell = _rate_row(["condo.mortgage_rate", "condo.mortgage_renewal_rates"])
    assert cell == _rate_row(["condo.mortgage_rate"]), cell
    assert "today's rate" not in cell and "the renewal rate" not in cell, cell


def test_a_year_count_threshold_carries_its_unit_and_no_name_moves_along_it():
    """rev-r15 B2: "Put aside … below 2 …" had no unit, and "above 3, 'move
    out in 5 years…'" named a plan by a figure that moves along the range."""
    raw = _d_like()
    raw["sources"].update({"wait.years": "assistant", "wait.monthly_saving": "assistant"})
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=["wait.years=1:6"])
    (row,) = [r for r in doc["ranking"]["numbers"] if "wait.years" in r["keys"]]
    cell = row["if_different"]
    assert cell and re.search(r"\d years?\b", cell), cell
    assert not re.search(r"\d+ years?, then", cell) and "year 3" not in cell, cell


# --- judge11 coarsening: the short version's state is the tie group alone ----------------

def test_plan_names_holding_and_are_never_joined_by_and():
    """rev-r17 L3: "saving then buying and moving out later and renting come
    out about even" read as three plans (D: the second is "moving out later
    and renting"). Where a name holds "and", the list
    quotes every name; D's own lead and a 1 -> 3 change in a cell."""
    from hde.answer_tables import _change_words
    lead = run_document(_d_like(), today=TODAY, monte_carlo=False)["ranking"]["lead"]
    assert lead.startswith('"Saving then buying" and "moving out later and renting" come out '
                           'about even'), lead
    names = {"condo": "buying now", "wait": "saving then buying",
             "rent": "moving out later and renting"}
    said = _change_words({"tie": ["condo"]}, {"tie": ["condo", "wait", "rent"]}, names)
    assert said == ('"buying now", "saving then buying" and "moving out later and renting" '
                    'come out about even'), said
    plain = {"condo": "buying now", "wait": "saving then buying", "rent": "renting"}
    assert _change_words({"tie": ["condo"]}, {"tie": ["condo", "rent"]}, plain) == (
        "buying now and renting come out about even")


def test_a_plan_outside_the_tie_costs_more_than_the_cheapest_not_than_the_tie():
    """rev-r17 S1: tight at 2.9% growth, renting sits outside the tie but
    inside the band of saving then buying; "costs clearly more" read as
    clearly more than both. Said against the cheapest, it is so."""
    from hde.anchors import ANCHORS
    from hde.ranking import gap_fraction, lead_state
    from hde.run import run_pipeline
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["house"]["value_growth_rate"] = 0.029
    det = run_pipeline(copy.deepcopy(raw), today=TODAY, monte_carlo=False).det
    band = ANCHORS["verdict.tie_band"].value
    totals = {o: getattr(det, o).total_pv for o in ("house", "wait", "rent")}
    assert lead_state(totals, band) == {"house", "wait"}
    assert gap_fraction(totals["rent"], totals["wait"]) < band        # inside the tie's band
    assert gap_fraction(totals["rent"], min(totals.values())) >= band  # not the cheapest's
    lead = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["lead"]
    assert lead == ("Buying now and saving then buying come out about even, so close that a "
                    "small change could flip it; renting costs clearly more than the cheapest.")


def test_a_lead_just_past_the_tie_line_is_a_clear_win():
    """judge11 coarsening: no "just past a tie" state; D at 4.05%, buying
    later 5.5% dearer, reads as the clear win it is by the band."""
    raw = _d_like()
    raw["condo"].update(mortgage_rate=0.0405, mortgage_renewal_rates=0.0405)
    lead = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["lead"]
    assert lead == ("Moving out later and renting is clearly the cheapest; buying now and saving "
                    "then buying cost clearly more than the cheapest.")


def test_the_lead_state_is_the_tie_group_and_nothing_else():
    from hde.ranking import lead_state
    band = 0.05
    a = lead_state({"house": 100.0, "wait": 102.0, "rent": 103.0}, band)
    b = lead_state({"house": 100.0, "wait": 103.0, "rent": 102.0}, band)
    c = lead_state({"house": 103.0, "wait": 100.0, "rent": 102.0}, band)
    # which plan is a hair ahead inside the tie is no part of it
    assert a == b == c == {"house", "wait", "rent"}
    # nor how far past the line the rest sit
    near = lead_state({"house": 100.0, "wait": 105.5, "rent": 103.0}, band)
    far = lead_state({"house": 100.0, "wait": 140.0, "rent": 103.0}, band)
    assert near == far == {"house", "rent"}
    assert lead_state({"house": 100.0, "wait": 120.0, "rent": 130.0}, band) == {"house"}


def test_the_lead_reads_the_same_wherever_its_state_is_the_same():
    """judge11 C1, coarsened: one sentence per tie group, the rest costing
    clearly more, nothing ranked inside the tie."""
    from hde.ranking import _lead
    names = {"house": "buying now", "wait": "saving then buying", "rent": "renting"}
    one = {"house": 100.0, "wait": 103.1, "rent": 104.6}
    two = {"house": 104.0, "rent": 102.4, "wait": 100.0}
    assert _lead(names, 0.05, one) == _lead(names, 0.05, two) == (
        "Buying now, saving then buying and renting come out about even, so close that a "
        "small change could flip it.")
    far = {"house": 100.0, "wait": 112.0, "rent": 110.0}
    assert _lead(names, 0.05, far) == (
        "Buying now is clearly the cheapest; saving then buying and renting cost clearly more than the cheapest.")
    dear = {"house": 100.0, "wait": 103.0, "rent": 120.0, "condo": 125.0}
    names["condo"] = "buying the condo now"
    assert _lead(names, 0.05, dear) == (
        "Buying now and saving then buying come out about even, so close that a small change "
        "could flip it; buying the condo now and renting cost clearly more than the cheapest.")
    assert _lead(names, 0.05, {"house": 100.0, "wait": 120.0}) == (
        "Buying now is clearly the cheapest; saving then buying costs clearly more than the cheapest.")


# --- judge11 C1: the cell lists every change of the short version ---------------------

def _cell_of(raw, key):
    doc = run_document(raw, today=TODAY, monte_carlo=False, break_evens=[key])
    rows = [r for r in doc["ranking"]["numbers"] if key in r["keys"]]
    assert rows, key
    return rows[0]["if_different"]


def _lead_at(raw, key, value):
    """The short version the run at `value` prints, read off the answer
    itself, not the cell's scan (None where the loader refuses)."""
    from hde.sweep import SWEEP_SOURCE, with_value
    moved = with_value(copy.deepcopy(raw), key, value)
    moved.setdefault("sources", {})[key] = "assistant"    # a moved anchor is no anchor
    for k, said in list(moved["sources"].items()):
        if said == SWEEP_SOURCE:                         # a renewal tied to the rate (J3)
            moved["sources"][k] = "assistant"
    try:
        return run_document(moved, today=TODAY, monte_carlo=False)["ranking"]["lead"]
    except Exception:
        return None


_CLAUSE = re.compile(r"(?:[a-z' ]+ )?(below|above) \$?([\d,.]+)(%?)[^:;]*: (.+)$")
_TAIL = re.compile(r"…and the answer changes again (?:with [a-z' ]+ )?(below|above) \$?([\d,.]+)(%?)")


def _like(fixture):
    if fixture == "d":
        return _d_like()
    if fixture == "a":
        return _a_like()
    # trial C's shape: the tax bill and the upkeep are the assistant's
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["sources"]["house.other_recurring_costs.municipal_tax.annual_amount"] = "assistant"
    return raw


def _a_like():
    """Trial A's shape on the comfortable example: the assistant's rent
    growth, renewal and home insurance, the person's rent."""
    raw = _raw("examples/wait_then_buy_comfortable.yaml")
    raw["house"].update(mortgage_renewal_years=5,
                        mortgage_renewal_rates=raw["house"]["mortgage_rate"])
    raw["sources"].update({"rent.rent_escalation_rate": "assistant",
                           "house.mortgage_renewal_years": "assistant",
                           "house.mortgage_renewal_rates": "assistant",
                           "house.other_recurring_costs": "assistant"})
    return raw


@pytest.mark.parametrize("fixture, key", [
    ("d", "condo.mortgage_rate"), ("d", "condo.value_growth_rate"), ("d", "condo.monthly_fee"),
    ("tight", "house.annual_maintenance_rate"),
    ("tight", "house.other_recurring_costs.municipal_tax.annual_amount"),
    ("a", "rent.rent_escalation_rate"), ("a", "house.mortgage_renewal_rates"),
    ("a", "house.value_growth_rate"),
    ("a", "house.other_recurring_costs.home_insurance.annual_amount"),
])
def test_the_short_version_changes_only_where_the_cell_says(fixture, key):
    """judge11 C1: A's renewal, prices, rent growth and insurance, C's tax and
    upkeep, D's rate, growth and fee, each on its trial's shape (`_like`
    fixtures, never a trial's own). Coarsened (trials 13: A's renewal cell
    ran to 8 steps): each reads in 4 clauses or fewer, and every point of a
    dense sweep between them reads the state its clause says."""
    raw = _like(fixture)
    assert _check_leads(raw, key) >= 1
    cell = _cell_of(raw, key)
    assert len(cell.split("; ")) <= 4, cell


def test_d_rate_cell_lists_each_change_of_the_short_version():
    """judge11 C1, coarsened, on D's rate (a tie of the two renting paths at
    4.01%): below, buying later is clearly the cheapest; above, renting."""
    cell = _cell_of(_d_like(), "condo.mortgage_rate")
    # judge12 J3: the rate and its renewal moved together (was today's rate alone:
    # below 3.14%, above 4.02%)
    assert cell == ("below 3.35%: saving then buying is clearly the cheapest; below 1.35%: "
                    "buying now and saving then buying come out about even; above 4.02%: "
                    "moving out later and renting is clearly the cheapest")
    _check_leads(_d_like(), "condo.mortgage_rate")


# --- judge11 C2: a guess with no cell gets one in a second call ------------------------

def _next(raw, **kw):
    return run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, **kw)["ranking"]


def test_every_guess_without_a_cell_is_named_for_the_next_call():
    """judge11 C2: a guess with an empty "If it's different" read "not
    tested". Each one with a bracket is named on a [next call] line, five
    to a call (the connector's cap), and once searched it leaves the list."""
    from hde.connector_work import Limits
    ranked = _next(_d_like())
    calls = [line.removeprefix("[next call] break even: ").split(", ")
             for line in ranked["next_call"]]
    assert all(line.startswith("[next call] break even: ") for line in ranked["next_call"])
    assert all(len(c) <= Limits().break_evens for c in calls) and len(calls) == 2
    named = [k for c in calls for k in c]
    # a tied rate row is searched on its rate alone (judge12 J3)
    empty = [k for r in ranked["numbers"] if r["source"].startswith("my guess")
             and r["if_different"] is None
             for k in (r["keys"][:1] if "now and at renewal" in r["figure"] else r["keys"])]
    assert named[:len(empty)] == empty or set(empty) <= set(named), (named, empty)
    assert "condo.mortgage_rate" in named and "condo.mortgage_term_years" in named
    # the second call fills them, and names nothing it searched
    after = _next(_d_like(), break_evens=calls[0])
    left = [k for line in after["next_call"] for k in
            line.removeprefix("[next call] break even: ").split(", ")]
    assert not set(calls[0]) & set(left) and set(calls[1]) <= set(left)
    for r in after["numbers"]:
        if set(r["keys"]) & set(calls[0]):
            assert r["if_different"], r


def test_a_next_call_beside_a_sweep_fits_the_joint_cap():
    """rev-r17 L1: beside a sweep each key is re-solved at every point, so a
    batch of five beside three points (20 solves) is refused at the
    connector's joint cap of 15. The batch is 15 // (points + 1), at most 5."""
    from hde.connector_work import Limits
    caps = Limits()
    alone = [c for c in _calls_in("\n".join(_next(_d_like())["next_call"]))]
    swept = _calls_in("\n".join(_next(_d_like(), sweeps=["years=10,15,20"])["next_call"]))
    size = min(caps.break_evens, caps.break_even_solves // (3 + 1))
    assert size == 3 and all(len(c) <= size for c in swept) and len(swept[0]) == size
    assert [k for c in swept for k in c] == [k for c in alone for k in c]


def test_a_guess_with_no_bracket_is_not_sent_to_a_next_call():
    from hde.answer_tables import next_call
    rows = [{"keys": ["house.property_tax_rate"], "source": "my guess", "if_different": None},
            {"keys": ["house.value_growth_rate"], "source": "my guess", "if_different": None},
            {"keys": ["house.annual_maintenance_rate"], "source": "you", "if_different": None},
            {"keys": ["rent.monthly_rent"], "source": "a published figure", "if_different": None},
            {"keys": ["house.initial_value"], "source": "no source given", "if_different": None},
            {"keys": ["house.mortgage_renewal_rates"], "source": "the house's rate",
             "if_different": None}]
    raw = _raw("examples/wait_then_buy_tight.yaml")
    assert next_call(raw, rows, [], 5) == [["house.value_growth_rate"]]
    assert next_call(raw, rows, [{"key": "house.value_growth_rate"}], 5) == []


def test_a_next_call_names_each_unsearched_key_of_a_row_that_holds_a_cell():
    """rev-r16 S1: [next call] went by row: a break-even on one key of a row
    filled its cell and left the row's other guessed key unsearched. By key
    still; but a tied rate row (judge12 J3) is one figure, searched on its
    rate, which moves the renewal too: the renewal is never asked for."""
    from hde.answer_tables import next_call
    raw = _d_like()
    rows = [{"keys": ["condo.mortgage_rate", "condo.mortgage_renewal_rates"],
             "source": "my guess", "if_different": None}]
    assert next_call(raw, rows, [], 5) == [["condo.mortgage_rate"]]
    assert next_call(raw, rows, [{"key": "condo.mortgage_rate"}], 5) == []
    # untied (another figure at renewal), the same keys go key by key
    raw["condo"]["mortgage_renewal_rates"] = [0.045]
    assert next_call(raw, rows, [{"key": "condo.mortgage_rate"}], 5) == [
        ["condo.mortgage_renewal_rates"]]
    # through the run: the tied row is one row, and nothing of it is named again
    ranked = _next(_d_like(), break_evens=["condo.mortgage_rate"])
    (row,) = [r for r in ranked["numbers"] if "condo.mortgage_rate" in r["keys"]]
    assert row["keys"] == ["condo.mortgage_rate", "condo.mortgage_renewal_rates"]
    named = [k for line in ranked["next_call"]
             for k in line.removeprefix("[next call] break even: ").split(", ")]
    assert not {"condo.mortgage_renewal_rates", "condo.mortgage_rate"} & set(named)


def _calls_in(text):
    return [line.removeprefix("[next call] break even: ").split(", ")
            for line in text.splitlines() if line.startswith("[next call] break even: ")]


def test_the_two_call_d_sequence_ends_with_nothing_pending():
    """rev-r16 S2: call 2's next_call re-listed everything call 1 searched,
    so the fill rule looped. The request's break_even_done names the keys
    earlier calls searched; next_call leaves them out, and once nothing is
    pending the block ends with no [next call] line."""
    from hde.connector_work import handle
    request = {"op": "compare", "config": _d_like(), "today": TODAY.isoformat()}
    keys = _calls_in(handle(request)["text"])
    assert len(keys) == 2
    first = handle({**request, "break_even": keys[0]})
    assert first["outcome"] == "ok" and _calls_in(first["text"]) == [keys[1]]
    looped = handle({**request, "break_even": keys[1]})
    assert keys[0] in _calls_in(looped["text"])          # the loop, without the field
    second = handle({**request, "break_even": keys[1], "break_even_done": keys[0]})
    assert second["outcome"] == "ok" and _calls_in(second["text"]) == []
    # the field leaves out its own keys and no others
    assert _calls_in(handle({**request, "break_even_done": keys[0]})["text"]) == [keys[1]]


@pytest.mark.parametrize("form", ["list", "comma string"])
def test_break_even_done_reads_the_next_call_line_as_printed(form):
    """rev-r17 B1: the [next call] line prints its keys comma-joined, and a
    comma string reached the connector as one unknown key: call 2 re-listed
    every key of call 1. Both forms leave the same keys out."""
    from hde.connector_work import handle
    request = {"op": "compare", "config": _d_like(), "today": TODAY.isoformat()}
    keys = _calls_in(handle(request)["text"])
    done = keys[0] if form == "list" else ", ".join(keys[0])
    reply = handle({**request, "break_even_done": done})
    assert reply["outcome"] == "ok" and _calls_in(reply["text"]) == [keys[1]]


def test_a_break_even_done_key_no_call_could_search_is_refused_out_loud():
    """rev-r17 B1: as break_even does, a key that is not the config's is
    refused by name, never silently ignored."""
    from hde.connector_work import handle
    request = {"op": "compare", "config": _d_like(), "today": TODAY.isoformat()}
    for done in ("condo.mortgage_rte", ["condo.mortgage_rate", "condo.mortgage_rte"]):
        reply = handle({**request, "break_even_done": done})
        assert reply["outcome"] == "refused", reply["text"][-300:]
        assert "break_even_done" in reply["text"] and "condo.mortgage_rte" in reply["text"]
    # a typed key searched with a bracket of its own (no default one) is the config's
    reply = handle({**request, "break_even_done": "economic.inflation_rate=0.01:0.04"})
    assert reply["outcome"] == "ok", reply["text"][-300:]


def test_the_cli_takes_the_keys_earlier_calls_searched(tmp_path, monkeypatch, capsys):
    import json as _json
    import sys as _sys

    import yaml

    from hde.cli import main as cli_main
    raw = _d_like()
    keys = [k for line in _next(raw)["next_call"]
            for k in line.removeprefix("[next call] break even: ").split(", ")]
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump(raw))
    done = [a for k in keys for a in ("--break-even-done", k)]
    monkeypatch.setattr(_sys, "argv", ["hde", str(cfg), "--no-monte-carlo", "--json", *done])
    assert cli_main() == 0
    assert _json.loads(capsys.readouterr().out)["ranking"]["next_call"] == []


def test_the_rent_growth_gets_a_cell_whenever_the_quebec_lease_warning_fires():
    """judge11 C2: the warning says a continuing Québec lease rises at about
    inflation; the growth it names is searched, whatever its row's source."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["rent"].pop("rent_escalation_rate")
    raw["sources"].pop("rent.rent_escalation_rate")
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert any("QC continuing leases" in w for w in doc["warnings"])
    assert any("rent.rent_escalation_rate" in line for line in doc["ranking"]["next_call"])
    raw["province"] = "ON"
    for o in ("house", "condo"):
        if isinstance(raw.get(o), dict):
            raw[o].pop("land_transfer_tax", None)
            raw["sources"].pop(f"{o}.land_transfer_tax", None)
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert not any("Québec" in w or "QC continuing" in w for w in doc["warnings"])
    rows = {k for r in doc["ranking"]["numbers"] for k in r["keys"]}
    assert ("rent.rent_escalation_rate" in rows) == any(
        "rent.rent_escalation_rate" in line for line in doc["ranking"]["next_call"])


def test_a_losing_line_saying_none_waits_for_the_next_call():
    """judge11 C2 (the lead's (d)): "None of the guesses I tested…" counts
    this call's guesses only, so it is held back while a call is pending."""
    raw = _raw("examples/wait_then_buy_tight.yaml")
    for key in ("house.value_growth_rate", "house.annual_maintenance_rate"):
        raw["sources"][key] = "user"         # the guesses left: neither flips the answer
    keys = ["house.purchase_costs", "house.mortgage_term_years"]
    full = _next(raw, break_evens=keys)
    part = _next(raw, break_evens=keys[:1])
    assert full["next_call"] == [] and full["losing_line"].startswith("None of the guesses")
    assert part["next_call"] == ["[next call] break even: house.mortgage_term_years"]
    assert part["losing_line"] is None


def test_the_connector_closes_the_block_with_the_next_call():
    from hde.connector_work import compare
    _, text = compare(_d_like(), today=TODAY)
    block = text.split("\n\n")[1].splitlines()
    # judge12 J3: the tied renewal is searched with the rate, never asked for
    assert block[-1].startswith("[next call] break even: condo.mortgage_term_years")
    assert block[-2].startswith("[next call] break even: condo.mortgage_rate, ")
    assert "condo.mortgage_renewal_rates" not in block[-2] + block[-1]


def test_the_flow_quotes_each_calls_losing_line_verbatim():
    """judge11 C2 (the lead's (d)); judge12 J2: the engine keeps the calls
    from contradicting each other, so the flow judges nothing."""
    rule = _part(3)
    assert "Then each call's ranking.losing_line verbatim." in rule
    assert "only if all say so" not in rule


def test_d_two_calls_never_contradict_each_others_losing_line():
    """judge12 J2 (trial 14 D): call 1 found condo prices could make buying
    now the cheapest; call 2, searching the rest, said "None of the guesses I
    tested makes buying now the cheapest". A call after another says only what
    it found, as the other guesses."""
    request = {"op": "compare", "config": _d_like(), "today": TODAY.isoformat()}
    from hde.connector_work import handle
    keys = _calls_in(handle(request)["text"])
    first = run_document(_d_like(), today=TODAY, monte_carlo=False, break_evens=keys[0])["ranking"]
    second = run_document(_d_like(), today=TODAY, monte_carlo=False, break_evens=keys[1],
                          break_even_done=keys[0])["ranking"]
    assert first["losing_line"].startswith(
        "Of the guesses I tested, only one could make buying now clearly the cheapest: condo prices "
        "above")
    assert second["next_call"] == [] and second["losing_line"] is None
    # (a lone call with nothing pending keeps its "None…": the test above)
    # a find after another call is scoped to the other guesses
    swapped = run_document(_d_like(), today=TODAY, monte_carlo=False, break_evens=keys[0],
                           break_even_done=keys[1])["ranking"]
    assert swapped["losing_line"] == "Of the other guesses I tested" + first["losing_line"][
        len("Of the guesses I tested"):]


def test_no_next_call_where_a_break_even_would_be_refused():
    """Three plans and no wait: a break-even is refused, so a [next call]
    line would send the assistant into a refusal."""
    raw = _raw("examples/rent_vs_condo_vs_house.yaml")
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    assert doc["ranking"]["next_call"] == []
    with pytest.raises(Exception, match="exactly two priced options"):
        run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                     break_evens=["house.value_growth_rate"])


# --- judge11 C4: plain labels, the down lines, the legends ------------------------------

def test_the_year_count_rows_read_as_plain_questions(d_doc):
    rows = {r["keys"][0]: r for r in d_doc["ranking"]["numbers"]}
    assert rows["condo.mortgage_term_years"]["label"] == "How long the mortgage runs (amortization)"
    assert rows["condo.mortgage_term_years"]["figure"] == "25 years"
    assert rows["condo.mortgage_renewal_years"]["label"] == "Years between rate renewals"
    assert rows["condo.mortgage_rate"]["figure"] == (
        "4.01% (a typical bank rate), now and at renewal, also used for buying later")


def test_with_both_kinds_the_year_count_rows_name_their_kind():
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["condo"] = copy.deepcopy(raw["house"])
    raw["condo"].pop("annual_maintenance_rate")
    raw["condo"]["monthly_fee"] = 300
    raw["sources"]["condo.monthly_fee"] = "user"
    raw["wait"]["option"] = "house"
    raw["sources"]["wait.option"] = "user"
    raw["condo"].update(mortgage_renewal_years=5, mortgage_renewal_rates=0.045)
    raw["sources"].update({"condo.mortgage_renewal_years": "assistant",
                           "condo.mortgage_renewal_rates": "assistant"})
    raw["sources"].update({k.replace("house.", "condo."): v for k, v in raw["sources"].items()
                           if k.startswith("house.") and "maintenance" not in k})
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    labels = {r["keys"][0]: r["label"] for r in rows}
    assert labels["condo.mortgage_term_years"] == "How long the condo's mortgage runs (amortization)"
    assert labels["condo.mortgage_renewal_years"] == "Years between the condo's rate renewals"


def test_the_down_lines_say_it_in_one_plain_causes_line(d_doc):
    """judge11 C4: "Waiting keeps the same 9.23% down; the extra $66,846
    stays invested." and the 20%-down plan, one line
    where both print."""
    r = d_doc["ranking"]
    assert r["wait_down_line"] == ("Saving then buying keeps the same 5.91% down; the extra "
                                   "$57,623 stays invested, not put down, which is why its money "
                                   "left each month differs.")     # judge12 J6
    assert r["twenty_down_line"].startswith(
        "One more option worth knowing is buying with 20% down after year 4, a year after the "
        "3-year wait. That option comes out about even with moving out later and renting, "
        "$3,284 (2.3%) cheaper, ")
    # judge12 J7: the 20%-down plan keeps its lead-in, in the engine's text
    assert r["down_line"] == r["wait_down_line"] + " " + r["twenty_down_line"]
    assert "One more option worth knowing" in r["down_line"]


def test_a_twenty_down_buy_in_the_same_year_is_named_so():
    r = run_document(_raw("examples/wait_then_buy_tight.yaml"), today=TODAY,
                     monte_carlo=False)["ranking"]
    assert r["twenty_down_line"].startswith(
        "One more option worth knowing is putting 20% down when you buy after year 3. That "
        "option comes out about even with buying now, $2,974 (0.9%) cheaper, ")


def test_the_charts_legends_use_the_tables_names_and_explain_in_a_caption():
    """judge11 C4 (f): one name per path, the explanation in a caption."""
    from hde.connector_work import chart
    _, _, specs = chart(_d_like(), today=TODAY)
    money = next(s for s in specs if s["name"] == "money-left")
    labels = [l["label"] for l in money["lines"] if l["label"]]
    assert labels == ["Moving out later and renting", "Buying now", "Saving then buying"]
    assert "drawn after the saving, in years 1–3" in money["caption"]
    rows = [r["label"].lower() for r in run_document(_d_like(), today=TODAY,
                                                     monte_carlo=False)["ranking"]["rows"]]
    assert {l.lower() for l in labels} == set(rows)


# --- judge11 C5: the later loan at today's rate says which way a different rate moves it ---

def test_the_later_loan_at_todays_rate_says_its_direction(d_doc):
    (line,) = [w for w in d_doc["warnings"] if w.startswith("wait: the earliest loan")]
    assert ("— the engine forecasts no rate; a higher rate then makes saving then buying cost "
            "more, a lower one less. State wait.mortgage_rate") in line, line
    # and it is so: the wait's own cost rises with the rate its loan opens at
    raw = _d_like()
    costs = []
    for rate in (0.0401, 0.06):
        moved = copy.deepcopy(raw)
        moved["wait"]["mortgage_rate"] = rate
        moved["sources"]["wait.mortgage_rate"] = "assistant"
        doc = run_document(moved, today=TODAY, monte_carlo=False)
        costs.append(doc["deterministic"]["wait"]["total_pv"])
    assert costs[1] > costs[0]


# --- rev-r15 L2, L3: a count of years says year or years ------------------------------

def test_a_one_year_count_reads_one_year():
    raw = _d_like()
    raw["condo"]["mortgage_renewal_years"] = 1
    rows = run_document(raw, today=TODAY, monte_carlo=False)["ranking"]["numbers"]
    (row,) = [r for r in rows if r["keys"] == ["condo.mortgage_renewal_years"]]
    assert row["figure"] == "1 year"
    assert not any("1 years" in (r["figure"] + (r["if_different"] or "")) for r in rows)
    # rev-r15 L2: every whole figure in a year count's cell carries its unit
    doc = run_document(raw, today=TODAY, monte_carlo=False,
                       break_evens=["condo.mortgage_renewal_years"])
    (row,) = [r for r in doc["ranking"]["numbers"] if r["keys"] == ["condo.mortgage_renewal_years"]]
    assert row["if_different"] == "same answer anywhere from 1 year to 10 years"


# --- rev-r15 L1 (the lead's answer 1): thresholds keep 2 decimals, less trailing zeros ----

def test_a_threshold_drops_its_trailing_zeros(monkeypatch):
    from hde.answer_tables import if_different
    _names(monkeypatch)
    below = [_s(0.031, 0.0305, 0.0309, "wait", False), _s(0.0257, 0.02, 0.025, "condo", True)]
    cell = if_different(_raw(), "condo.value_growth_rate", _changes(below, []), 0.04)
    assert cell.startswith("below 3.1% a year: saving then buying and renting come out about even; "
                           "below 2.57% a year: buying now is clearly the cheapest"), cell


def test_a_tied_rate_row_searches_the_rate_and_its_renewal_together():
    """judge12 J3 (trial 14 D): the row reads "4.01%, now and at renewal",
    but its cell searched the rate with the renewal held, then the renewal
    with the rate held: two chains for one figure. A tied rate now moves its
    renewal too, one chain (3.61%/4.29% on D's own numbers). The oracle is
    the same rate searched with no renewal at all, which D prices identically."""
    raw = _d_like()
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                       break_evens=["condo.mortgage_rate"])
    entry = doc["break_evens"][0]
    assert entry["moves_with"] == ["condo.mortgage_renewal_rates"]
    held = copy.deepcopy(raw)
    for leaf in ("mortgage_renewal_rates", "mortgage_renewal_years"):
        del held["condo"][leaf]
        held["sources"].pop(f"condo.{leaf}", None)
    oracle = run_document(held, today=TODAY, monte_carlo=False,
                          break_evens=["condo.mortgage_rate"])["break_evens"][0]
    for side in ("below", "above"):
        ours = [(s["best"], s["decisive"], s["value"]) for s in entry["cheapest_changes"]["steps"][side]]
        theirs = [(s["best"], s["decisive"], s["value"])
                  for s in oracle["cheapest_changes"]["steps"][side]]
        assert [x[:2] for x in ours] == [x[:2] for x in theirs]
        assert [x[2] for x in ours] == pytest.approx([x[2] for x in theirs], abs=1e-6)
    row = _by_label(doc["ranking"]["numbers"])["Mortgage rate"]
    assert row["figure"].startswith("4.01% (a typical bank rate), now and at renewal")
    assert "today's rate" not in row["if_different"] and "renewal" not in row["if_different"]
    assert row["if_different"].startswith("below 3.35%: saving then buying is clearly the cheapest")
    # one search fills the row: the renewal is not asked for again
    assert not any("condo.mortgage_renewal_rates" in line for line in doc["ranking"]["next_call"])
    # the renewal searched alone moves alone, its clauses named (rev-r15 B2)
    alone = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                         break_evens=["condo.mortgage_renewal_rates"])
    assert "moves_with" not in alone["break_evens"][0]
    assert _by_label(alone["ranking"]["numbers"])["Mortgage rate"]["if_different"].startswith(
        "the renewal rate ")


def test_an_untied_rate_keeps_its_renewal_still():
    """judge12 J3: untied keys keep separate chains: a renewal from another
    source, or another figure, stays where it is while the rate moves."""
    for change in ("source", "figure"):
        raw = _d_like()
        if change == "source":
            raw["sources"]["condo.mortgage_renewal_rates"] = "user"
        else:
            raw["condo"]["mortgage_renewal_rates"] = [0.045]
        doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                           break_evens=["condo.mortgage_rate"])
        assert "moves_with" not in doc["break_evens"][0], change
        row = _by_label(doc["ranking"]["numbers"])["Mortgage rate"]
        assert "now and at renewal" not in row["figure"], change
        assert row["if_different"].startswith("today's rate"), (change, row["if_different"])


def test_two_steps_closer_than_a_twentieth_of_a_point_are_one_clause():
    """judge12 J5 (trial 14 A's upkeep: "above 1.08%: buying now drops out of
    the tie; above 1.09%: renting is clearly the cheapest"): two steps on one
    side closer than 0.05 points are one clause, at the farther, saying the
    change across both. The tight example's own steps sit 0.053 apart, so the
    farther is moved to 0.03 points past the nearer."""
    from hde.answer_tables import if_different
    raw = _raw("examples/wait_then_buy_tight.yaml")
    key = "house.annual_maintenance_rate"
    entry = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False,
                         break_evens=[key])["break_evens"][0]
    changes = dict(entry["cheapest_changes"])
    above = [dict(s) for s in changes["lead_steps"]["above"]]
    assert [s["tie"] for s in above] == [["house", "rent", "wait"], ["house", "rent"], ["rent"]]
    assert above[2]["value"] - above[1]["value"] > 0.0005          # apart: two clauses
    whole = if_different(raw, key, changes, entry.get("base_value"))
    assert "saving then buying is no longer about even" in whole, whole
    above[2]["value"] = above[1]["value"] + 0.0003
    above[2]["interval"] = [above[2]["value"] + 1e-9, above[2]["interval"][1]]
    above[1]["interval"] = [above[1]["interval"][0], above[2]["value"]]
    changes["lead_steps"] = {**changes["lead_steps"], "above": above}
    merged = if_different(raw, key, changes, entry.get("base_value"))
    assert merged == ("below 0.98% of the price a year: buying now is clearly the cheapest; "
                      "above 1.28% of the price a year: renting comes out about even too; "
                      "above 1.73% of the price a year: renting is clearly the cheapest"), merged


def test_a_close_pair_merges_by_its_own_unit_and_says_nothing_if_it_returns():
    """judge12 J5: $5 on a dollar figure, 0.05 points on a rate, never on a
    count of years; a pair ending where it began is no change at all."""
    from hde.answer_tables import _merged
    holds = {"tie": ["condo", "wait"]}

    def chain(*pairs):
        return [{"value": v, "tie": t} for v, t in pairs]
    near = chain((300.0, ["wait"]), (304.0, ["rent"]))
    assert [s["value"] for s in _merged("condo.monthly_fee", holds, near)] == [304.0]
    assert len(_merged("condo.monthly_fee", holds, chain((300.0, ["wait"]),
                                                          (305.0, ["rent"])))) == 2
    rate = chain((0.0400, ["wait"]), (0.04049, ["rent"]))
    assert [s["value"] for s in _merged("condo.value_growth_rate", holds, rate)] == [0.04049]
    years = chain((3, ["wait"]), (4, ["rent"]))
    assert len(_merged("wait.years", holds, years)) == 2
    back = chain((0.0400, ["condo", "wait", "rent"]), (0.0402, ["condo", "wait"]),
                 (0.05, ["condo"]))
    assert _merged("condo.value_growth_rate", holds, back) == [back[2]]
    # a run of near steps never stretches one clause past 0.05 points of its first
    run = chain((0.0400, ["wait"]), (0.0404, ["rent"]), (0.0408, ["condo"]))
    assert [s["value"] for s in _merged("condo.value_growth_rate", holds, run)] == [0.0404, 0.0408]
    # after a pair that came back, the next step merges into nothing before it
    after = chain((0.0300, ["wait"]), (0.0400, ["rent", "wait"]), (0.0402, ["wait"]),
                  (0.0404, ["condo"]))
    assert [s["value"] for s in _merged("condo.value_growth_rate", holds, after)] == [0.03, 0.0404]


@pytest.mark.parametrize("key", ["house.mortgage_term_years", "house.mortgage_renewal_years"])
def test_c_cannot_hide_a_typed_amortization_or_renewal_term(key):
    """judge12 J9 (trial 14 C, T5): the amortization and the renewal term were
    typed with no source, and the table said nothing of whose they were.
    rev-r17 S2's predicate refuses either, named, on C's shape."""
    from hde.run import RunRefused
    raw = _c_like()
    raw["house"].setdefault("mortgage_term_years", 25)
    raw["sources"].pop(key, None)
    with pytest.raises(RunRefused, match=f"not listed: {re.escape(key)} "):
        run_document(raw, today=TODAY, monte_carlo=False)


def test_only_a_break_even_moves_a_tied_renewal():
    """judge12 J3, scoped: the tie is the table cell's search. A sweep, the
    lender's stress test and the connector's probes move the rate alone, as
    before: tied or not (the renewal's source the only change), they read
    the same figures. An across row says whether its point is still tied."""
    raw = _d_like()
    untied = copy.deepcopy(raw)
    untied["sources"]["condo.mortgage_renewal_rates"] = "user"
    sweep = ["condo.mortgage_rate=0.03,0.05"]

    def read(r):
        doc = run_document(copy.deepcopy(r), today=TODAY, monte_carlo=False, sweeps=sweep)
        stress = [w for w in doc["warnings"] if "qualifying rate" in w]
        return [row["totals"] for row in doc["sweeps"][0]["rows"]], stress
    tied_rows, tied_stress = read(raw)
    assert tied_stress and (tied_rows, tied_stress) == read(untied)
    # the break-even does move it: the tied chain differs from the untied one
    def steps(r):
        e = run_document(copy.deepcopy(r), today=TODAY, monte_carlo=False,
                         break_evens=["condo.mortgage_rate"])["break_evens"][0]
        return [s["value"] for s in e["cheapest_changes"]["steps"]["below"]]
    assert steps(raw) != steps(untied)
    # an across row over the renewal unties its point; over the stay, it stays tied
    def across(sweep_arg):
        e = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, sweeps=[sweep_arg],
                         break_evens=["condo.mortgage_rate"])["break_evens"][0]
        return [r.get("moves_with") for r in e["across"][0]["rows"]]
    assert across("condo.mortgage_renewal_rates=0.03,0.05") == [None, None]
    assert across("years=8,10") == [["condo.mortgage_renewal_rates"]] * 2
    # an across row at a swept rate is the sweep's point: the rate alone
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, sweeps=sweep,
                       break_evens=["condo.value_growth_rate"])
    for row in doc["break_evens"][0]["across"][0]["rows"]:
        point = copy.deepcopy(raw)
        point["condo"]["mortgage_rate"] = row["value"]
        point["sources"]["condo.mortgage_rate"] = "assistant"
        alone = run_document(point, today=TODAY, monte_carlo=False,
                             break_evens=["condo.value_growth_rate"])["break_evens"][0]
        assert row["cheapest_changes"]["sides"] == alone["cheapest_changes"]["sides"], row["value"]


def test_a_whole_number_cell_names_the_first_figure_past_each_step():
    """Trial 15 A: "below 25 years: …; above 25 years: …" with the run at 25,
    a threshold equal to the run's own value. A whole-number key names the
    first figure past the step, inclusive, read from the run at each (D's
    shape, never a trial's own)."""
    raw = _d_like()
    key = "condo.mortgage_term_years"
    assert raw["condo"]["mortgage_term_years"] == 25
    cell = _cell_of(raw, key)
    assert cell == ("23 years or less: moving out later and renting is clearly the cheapest; "
                    "26 years or more: moving out later and renting is clearly the cheapest"), cell
    clear = "Moving out later and renting is clearly the cheapest"
    held = _lead_at(raw, key, 25)
    assert not held.startswith(clear), held
    # each printed figure is past its step, and the one before it is not
    for value, past in ((23, True), (24, False), (26, True)):
        assert _lead_at(raw, key, value).startswith(clear) is past, value


def test_the_losing_line_says_a_whole_number_as_the_cell_does(monkeypatch):
    from hde.answer_tables import losing_line
    _names(monkeypatch)
    rows = [{"label": "How long the mortgage runs", "source": "my guess",
             "keys": ["house.mortgage_term_years"]}]
    term = {"stated": "rent", "searched": [10, 30],
            "steps": {"holds": None, "below": [_s(20, 10, 19, "condo", True)],
                      "above": [_s(27, 28, 30, "condo", True)]}}
    assert losing_line(None, _raw(), rows, [{"key": "house.mortgage_term_years",
                                             "cheapest_changes": term}], "condo", "buying now") == (
        "Of the guesses I tested, only one could make buying now clearly the cheapest: how long "
        "the mortgage runs 19 years or less or 28 years or more.")


def test_a_whole_number_clause_under_a_figure_says_its_years_once(monkeypatch):
    from hde.answer_tables import if_different
    _names(monkeypatch)
    holds = {"interval": [3, 3], "tie": ["rent", "wait"]}
    below = [{"value": 3, "interval": [1, 2], "tie": ["rent"]}]
    above = [{"value": 3, "interval": [4, 5], "tie": ["wait"]},
             {"value": 5, "interval": [6, 7], "tie": ["rent"]},
             {"value": 7, "interval": [8, 10], "tie": ["wait"]}]
    changes = {"searched": [1, 10], "steps": {}, "lead_steps": {
        "holds": holds, "below": below, "above": above}}
    cell = if_different(_raw(), "wait.years", changes, 3, figure="the saving time")
    assert cell == ("the saving time at 2 years or less: renting is clearly the cheapest; "
                    "the saving time at 4 years or more: saving then buying is clearly the "
                    "cheapest; the saving time at 6 years or more: renting is clearly the "
                    "cheapest; …and the answer changes again with the saving time at 8 years "
                    "or more: ask me"), cell
