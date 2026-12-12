"""The answer's table (judge round 7, the shape rebuild): the plans the person
asked about, ranked, each row read off the run's own present values and money
left; one lead sentence from the bands. Rendered on the three trial shapes,
rebuilt here from the shipped examples (a trial's own config never leaves its
scratch folder): A, the tight household saving the cost gap; C, the same
saving a stated $1,000; D, a household at home buying a condo after three
years."""
from __future__ import annotations

import copy
import dataclasses
import datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

from hde.anchors import ANCHORS
from hde.models import gap_fraction
from hde.ranking import _lead, plan_label, plan_name, ranking
from hde.run import run_document, run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
BAND = ANCHORS["verdict.tie_band"].value


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _shape(name):
    if name == "A":
        return _raw("examples/wait_then_buy_tight.yaml")
    if name == "C":
        raw = _raw("examples/wait_then_buy_tight.yaml")
        raw["wait"]["monthly_saving"] = 1_000
        raw["sources"]["wait.monthly_saving"] = "user"
        return raw
    raw = _raw("examples/living_with_family.yaml")
    raw["wait"]["years"] = 3
    raw["condo"]["monthly_fee"] = 400
    return raw


@pytest.fixture(scope="module", params=["A", "C", "D"])
def shaped(request):
    raw = _shape(request.param)
    run = run_pipeline(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    return request.param, run, doc


def _totals(run):
    return {o: getattr(run.det, o).total_pv for o in ("condo", "house", "rent", "wait")
            if getattr(run.det, o) is not None}


def test_rows_are_the_asked_for_plans_cheapest_first_with_their_gaps(shaped):
    _, run, doc = shaped
    rows = doc["ranking"]["rows"]
    totals = _totals(run)
    assert [r["option"] for r in rows] == sorted(totals, key=totals.get)
    best = rows[0]["option"]
    for r in rows:
        frac = gap_fraction(totals[r["option"]], totals[best])
        assert r["gap"] == round(totals[r["option"]] - totals[best])
        assert r["gap_frac"] == round(frac, 4)
        assert r["within_band"] is (frac < BAND)
        # the friend's voice (2026-12-09): the band's call in words, no share
        want = ("the cheapest" if r["option"] == best else
                f"${r['gap']:,} more" + (": basically a tie" if frac < BAND else ""))
        assert r["cells"][1] == want
    # the 20%-down plan is never a row (the owner's 12-07 card)
    assert not any("20%" in r["label"] for r in rows)


def test_the_money_columns_are_the_series_figures(shaped):
    _, run, doc = shaped
    ranked, series = doc["ranking"], doc["series"]
    left, k = series["money_left"], series["wait_build"]["purchase"]["year"]
    year = ranked["settled_year"]
    assert year == k + 1 == series["stretch"]["wait"]["year"]
    assert ranked["columns"][-1] == f"Year {year}"
    key = {"rent": "rent", "wait": "wait"}
    for r in ranked["rows"]:
        series_key = key.get(r["option"], "buy_now")
        saving = left["of_which_saving"][0] if r["option"] in ("rent", "wait") else 0
        assert abs(r["saving_y1"] - saving) <= 1
        assert abs(r["money_left_y1"] - (left[series_key][0] - saving)) <= 1
        assert abs(r["money_left_settled"] - left[series_key][year - 1]) <= 1
        after = f" (after putting ${r['saving_y1']:,} aside)" if r["saving_y1"] else ""
        assert r["cells"][2:] == [f"${r['money_left_y1']:,}{after}",
                                  f"${r['money_left_settled']:,}"]
    # J6's settled-year figures are the same three
    wait = series["stretch"]["wait"]
    by = {r["option"]: r["money_left_settled"] for r in ranked["rows"]}
    assert by["wait"] == wait["money_left"] and by["rent"] == wait["rent_money_left"]
    assert wait["buy_now_money_left"] in by.values()


def test_labels_are_built_from_the_inputs(shaped):
    name, run, doc = shaped
    labels = {r["option"]: r["label"] for r in doc["ranking"]["rows"]}
    k = doc["series"]["wait_build"]["purchase"]["year"]
    assert k and labels["wait"] == "Saving then buying"   # judge11 C4: no number in a name
    assert labels["rent"] == ("Moving out later and renting" if name == "D"
                              else "Renting")
    owned = "condo" if name == "D" else "house"
    assert labels[owned] == "Buying now"


def test_one_year_at_home_is_said_in_the_singular():
    raw = _shape("D")
    raw["rent"]["move_out_year"] = 1
    spec = run_pipeline(raw, today=TODAY, monte_carlo=False).spec
    assert plan_label(spec, "rent") == "Moving out later and renting"


def test_plan_names_for_sentences():
    spec = run_pipeline(_shape("D"), today=TODAY, monte_carlo=False).spec
    assert [plan_name(spec, o, 3) for o in ("rent", "wait", "condo")] == [
        "renting", "buying after year 3", "buying now"]


# --- the lead sentence: one truth test per case ------------------------------------------

def _rows(totals):
    order = sorted(totals, key=totals.get)
    best = totals[order[0]]
    return [{"option": o, "within_band": gap_fraction(totals[o], best) < BAND} for o in order]


NAMES = {"a": "renting", "b": "buying after year 3", "c": "buying now"}


@pytest.mark.parametrize("totals, said", [
    # one plan inside the band: the cheapest, clearly; the rest cost clearly more
    ({"a": 100.0, "b": 110.0, "c": 130.0},
     "Renting is clearly the cheapest; buying after year 3 and buying now cost clearly more than the cheapest."),
    # all inside it
    ({"a": 100.0, "b": 102.0, "c": 104.0},
     "Renting, buying after year 3 and buying now come out about even, so close that a small "
     "change could flip it."),
    # judge11 coarsening: two inside; how far past the line the third sits is no part of it
    ({"a": 100.0, "b": 103.0, "c": 130.0},
     "Renting and buying after year 3 come out about even, so close that a small change could "
     "flip it; buying now costs clearly more than the cheapest."),
    ({"a": 100.0, "b": 104.0, "c": 107.0},
     "Renting and buying after year 3 come out about even, so close that a small change could "
     "flip it; buying now costs clearly more than the cheapest."),
])
def test_each_lead_case_says_only_what_the_gaps_show(totals, said):
    assert _lead(NAMES, BAND, totals) == said


def test_two_plans_outside_the_band_both_cost_clearly_more():
    totals = {"a": 100.0, "b": 103.0, "c": 120.0, "d": 140.0}
    names = dict(NAMES, d="buying the house now")
    assert _lead(names, BAND, totals) == (
        "Renting and buying after year 3 come out about even, so close that a small change could "
        "flip it; buying now and buying the house now cost clearly more than the cheapest.")


def test_the_lead_prints_only_when_the_verdict_agrees(shaped):
    _, run, doc = shaped
    assert doc["ranking"]["lead"] is not None
    ranked = doc["ranking"]
    close = sum(r["within_band"] for r in ranked["rows"])
    other = next(r["option"] for r in ranked["rows"][1:])
    for verdict in (NS(best=other, decisive=close == 1),
                    NS(best=ranked["rows"][0]["option"], decisive=close != 1)):
        assert ranking(run.spec, run.det, verdict)["lead"] is None


def test_the_band_edge_is_too_close_to_call_only_below_it(monkeypatch):
    """A gap exactly at the band is decisive, as the verdict's fallback says."""
    run = run_pipeline(_shape("A"), today=TODAY, monte_carlo=False)
    totals = _totals(run)
    order = sorted(totals, key=totals.get)
    edge = gap_fraction(totals[order[1]], totals[order[0]])
    anchor = ANCHORS["verdict.tie_band"]
    monkeypatch.setitem(ANCHORS, "verdict.tie_band", dataclasses.replace(anchor, value=edge))
    row = ranking(run.spec, run.det, run.verdict)["rows"][1]
    assert row["within_band"] is False and not row["cells"][1].endswith("basically a tie")


def test_no_take_home_keeps_the_gap_column_alone():
    doc = run_document(_raw("examples/wait_then_buy_comfortable.yaml"), today=TODAY,
                       monte_carlo=False)
    ranked = doc["ranking"]
    years = yaml.safe_load((REPO / "examples/wait_then_buy_comfortable.yaml").read_text(
        encoding="utf-8"))["years"]
    assert ranked["columns"] == ["If you...",
                                 f"Over {years} years, compared with the cheapest path"]
    assert ranked["settled_year"] is None
    assert all(len(r["cells"]) == 2 and "money_left_y1" not in r for r in ranked["rows"])


def test_a_run_without_a_series_has_the_table_too():
    """The friend's voice (2026-12-09) opens every answer on it; it rode only
    beside a series before."""
    doc = run_document(_raw("examples/basic_config.yaml"), today=TODAY, monte_carlo=False)
    assert [len(r["cells"]) for r in doc["ranking"]["rows"]] == [2, 2]


def test_a_wait_that_never_buys_is_named_as_such():
    """A wait whose pile never reaches a purchase has no year to name."""
    spec = run_pipeline(_shape("A"), today=TODAY, monte_carlo=False).spec
    assert plan_name(spec, "wait", None) == "saving without ever buying"
    assert plan_label(spec, "wait", None) == "Saving without buying"
    assert plan_name(spec, "wait", 3) == "buying after year 3"


# --- rev-r10 B2: a lead read off the bands never speaks for the futures ----------

def _swinging(vol, rent=2_550):
    raw = _raw("examples/wait_then_buy_tight.yaml")
    raw["rent"]["monthly_rent"] = rent
    raw["simulation"] = {"investment_return_vol": 0.1, "num_sims": 2000, "random_seed": 7,
                         "value_growth_vol": vol}
    return run_pipeline(raw, today=TODAY)


@pytest.mark.parametrize("vol, state", [(0.15, "disagreement"), (0.08, "tie")])
def test_the_lead_is_null_where_the_futures_make_the_call(vol, state):
    """The tight household at rent $2,550 with prices swinging: the best guess
    says buying now, and the futures either say renting (disagreement) or
    call no plan (a tie by the futures). The bands' lead said "Renting is
    clearly the most expensive." though renting is cheapest in a share of the
    futures (most of them, at the wider swing); with the futures making the
    call the lead is null, and the flow gives both figures (rule 3)."""
    run = _swinging(vol)
    verdict = run.verdict
    assert (verdict.state, verdict.rule, verdict.decisive) == (state, "mc_floor", False)
    assert verdict.best == "house"
    assert ranking(run.spec, run.det, verdict)["lead"] is None
    # the same table under the band's own rule leads, so the futures null it
    banded = NS(best="house", decisive=False, rule="margin_band", state="tie")
    assert ranking(run.spec, run.det, banded)["lead"].endswith(
        "; renting costs clearly more than the cheapest.")


def test_a_decisive_call_by_the_futures_keeps_its_lead():
    """The other side of B2: where the futures call the band's cheapest
    decisively, the lead still prints."""
    run = _swinging(0.08, rent=3_400)
    assert run.verdict.rule == "mc_floor" and run.verdict.decisive is True
    assert ranking(run.spec, run.det, run.verdict)["lead"] == (
        "Buying now is clearly the cheapest; saving then buying and renting cost clearly more than the cheapest.")


# --- rev-r10 S3 retired 2026-12-09: the share left the cell (the friend's voice) --

def test_a_gap_just_inside_the_band_is_called_a_tie_by_the_band_alone(monkeypatch):
    """The cell says "basically a tie" exactly where the gap is inside the
    band, at a band set a hair past the gap."""
    run = run_pipeline(_shape("A"), today=TODAY, monte_carlo=False)
    totals = _totals(run)
    order = sorted(totals, key=totals.get)
    frac = gap_fraction(totals[order[1]], totals[order[0]])
    anchor = ANCHORS["verdict.tie_band"]
    monkeypatch.setitem(ANCHORS, "verdict.tie_band", dataclasses.replace(anchor, value=frac + 1e-6))
    row = ranking(run.spec, run.det, run.verdict)["rows"][1]
    assert row["within_band"] is True and row["cells"][1].endswith(": basically a tie")
