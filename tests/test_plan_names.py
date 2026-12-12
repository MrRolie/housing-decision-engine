"""rev-r9 L2: one labeler for plan names (`ranking.plan_name` and
`plan_label`), shared by the table's rows, the 20%-down line, the plain
flips and the lender sentence. With a condo and a house both priced, every
owned plan is named by its kind, the wait's too; a 20%-down plan buying in
the wait's own year is set against "buying after year k with less down"."""
from __future__ import annotations

import re
import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _tight():
    return yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))


def _condo_and_house():
    raw = _tight()
    raw["condo"] = {"cash_available": 70_000, "initial_value": 350_000, "land_transfer_tax": "auto",
                    "monthly_fee": 300, "mortgage_insurance": "auto", "mortgage_rate": 0.045,
                    "mortgage_term_years": 25, "province": raw["house"].get("province", "QC"),
                    "purchase_costs": 2_000, "value_growth_rate": 0.031}
    raw["wait"]["option"] = "house"
    # judge11 C3: a typed figure is listed
    raw["sources"].update({f"condo.{k}": "user" for k, v in raw["condo"].items()
                           if isinstance(v, (int, float)) and not isinstance(v, bool)})
    return raw


def _doc(raw, **kw):
    return run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, **kw)


def test_with_both_kinds_every_owned_plan_is_named_by_kind_everywhere():
    doc = _doc(_condo_and_house(), break_evens=["condo.value_growth_rate"])
    labels = {r["option"]: r["label"] for r in doc["ranking"]["rows"]}
    assert labels == {"condo": "Buying the condo now", "house": "Buying the house now",
                      "wait": "Saving then buying the house", "rent": "Renting"}   # 2026-12-09
    (lender,) = [w for w in doc["warnings"] if w.startswith("lender test: ")]
    for name in ('buying the house now', 'buying the condo now',
                 'saving then buying the house'):
        assert name in lender, (name, lender)
    assert not re.search(r"\bbuying now|saving then buying(?! the house)", lender), lender
    said = " ".join([doc["ranking"]["lead"], doc["ranking"].get("twenty_down_line", ""),
                     *(r["if_different"] or "" for r in doc["ranking"]["numbers"])])
    # the lead, the 20%-down line and the cells take the table's names
    for short in ("buying now", "Buying now", 'buying now', 'Buying now'):
        assert short not in said, said


def test_with_one_kind_the_names_stay_short_and_agree():
    doc = _doc(_tight())
    labels = [r["label"] for r in doc["ranking"]["rows"]]
    assert "Buying now" in labels and "Saving then buying" in labels   # 2026-12-09
    (lender,) = [w for w in doc["warnings"] if w.startswith("lender test: ")]
    assert 'buying now would take' in lender and 'saving then buying ' in lender


def test_a_twenty_down_plan_in_the_waits_year_is_set_against_less_down():
    raw = _tight()
    raw["wait"]["mortgage_rate"] = 0.03
    raw.setdefault("sources", {})["wait.mortgage_rate"] = "user"
    doc = _doc(raw)
    line = doc["ranking"]["twenty_down_line"]
    assert line.startswith("One more option worth knowing is putting 20% down when you buy "
                           "after year 3. That option ")
    assert 'with saving then buying with less down, ' in line, line
    # a later 20%-down year, against the same wait, names it plainly
    raw["house"]["annual_maintenance_rate"] = 0.006
    later = _doc(raw)["ranking"]
    assert later["rows"][0]["option"] == "wait"
    # trial 15 A K2: the year it buys, said once ("a year later … Wait 4 years")
    assert later["twenty_down_line"].startswith(
        "One more option worth knowing is buying with 20% down after year 4, a year after the "
        "3-year wait. That option ")
    assert " saving then buying, " in later["twenty_down_line"]


def test_with_both_kinds_the_twenty_down_line_says_which_it_buys():
    """rev-r10 L1: with a condo and a house priced, "Wait one more year and
    buy with 20% down" left the kind to guess; its name says it, as the
    table's labels do."""
    from types import SimpleNamespace as NS
    from hde import series
    for raw in (_condo_and_house(), _tight()):
        run = __import__("hde.run", fromlist=["run_pipeline"]).run_pipeline(
            copy.deepcopy(raw), today=TODAY, monte_carlo=False)
        kind = " the house" if run.spec.condo is not None else ""
        for year, said in ((4, f"buying{kind} with 20% down after year 4, a year after the "
                                f"3-year wait. "),
                           (3, f"putting 20% down when you buy{kind} after year 3. ")):
            figures = {"total": 1.0e6, "year": year, "k": 3, "left": None, "premium": 0.0,
                       "premium_tax": 0.0}
            orig = series._twenty_figures
            series._twenty_figures = lambda *a, f=figures: f
            try:
                det = NS(**{n: getattr(run.det, n) for n in ("condo", "house", "rent", "wait")},
                         wait_central=NS(twenty_down=object()))
                line = series.twenty_down_line(run.spec, det)
            finally:
                series._twenty_figures = orig
            assert line.startswith(f"One more option worth knowing is {said}"), line


def test_with_both_kinds_every_owned_row_has_its_money_left_cells():
    """rev-r10 S1: with a condo and a house priced, the series carried
    money left for the kind the wait buys only, and the other kind's row came
    out two cells short. Every row fills every column, and the other kind's
    figures are the ones a run buying it now prints for it."""
    doc = _doc(_condo_and_house())
    width = len(doc["ranking"]["columns"])
    assert width == 4
    assert all(len(r["cells"]) == width for r in doc["ranking"]["rows"]), doc["ranking"]["rows"]
    (condo,) = [r for r in doc["ranking"]["rows"] if r["option"] == "condo"]
    raw = _condo_and_house()
    raw["wait"]["option"] = "condo"
    other = _doc(raw)
    (same,) = [r for r in other["ranking"]["rows"] if r["option"] == "condo"]
    assert other["series"]["money_left"]["buy_now"][0] == pytest.approx(same["money_left_y1"], abs=1)
    year = int(doc["ranking"]["columns"][3].split()[-1])
    assert (condo["money_left_y1"], condo["saving_y1"]) == (same["money_left_y1"], 0)
    assert condo["money_left_settled"] == round(
        other["series"]["money_left"]["buy_now"][year - 1])
    assert condo["cells"][2:] == [f"${condo['money_left_y1']:,}",
                                  f"${condo['money_left_settled']:,}"]


def test_with_both_kinds_and_no_wait_every_row_is_full_width_too():
    """rev-r10 S1's second case: with no wait, "buying now" names no kind and
    the series prices neither owned option, so both rows came out short."""
    raw = _condo_and_house()
    raw.pop("wait")
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("wait.")}
    doc = _doc(raw)
    width = len(doc["ranking"]["columns"])
    assert width == 3 and "money_left" in doc["series"]
    assert all(len(r["cells"]) == width for r in doc["ranking"]["rows"]), doc["ranking"]["rows"]
    owned = [r for r in doc["ranking"]["rows"] if r["option"] in ("condo", "house")]
    assert len(owned) == 2 and all(r["cells"][2] == f"${r['money_left_y1']:,}" for r in owned)


def test_a_sweep_flip_names_each_plan_by_its_kind():
    """rev-r10 S4: the sweep's flip named plans in its own words ("waiting to
    buy", no kind); it names them as the table does."""
    doc = _doc(_condo_and_house(), sweeps=["house.value_growth_rate=0.04,0.06"])
    (change,) = doc["sweeps"][0]["lead_changes"]
    assert change["plain"].endswith(": buying the house now is clearly the cheapest."), change
