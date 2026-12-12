"""Living with family, then moving out (docs/specs/2026-12-08-living-with-family.md,
approved 2026-12-08).

A household at home pays $0 or a small contribution while it saves, then buys
or moves to an apartment. `rent.monthly_rent` may be 0; `rent.move_out_year` Y
steps the renter's rent to `rent.reset_to_monthly_rent` (what a comparable
unit asks today, on the market track the lease-reset channel already carries)
from year Y + 1. The rent option is home then an apartment, the wait home then
a purchase (moving out first when Y < k), buying now leaves home in year 0.
"""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.config import ConfigValidationError, load_config_dict
from hde.deterministic import _effective_growth_rate, compute_deterministic, rent_flows
from hde.pv import pv_single
from hde.run import run_document, run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
AT_HOME = "examples/living_with_family.yaml"


def _raw(rel=TIGHT):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _at_home(rent=0, move_out=2, apartment=1_600, saving=1_000):
    """The tight household living at home: rent 0 (or a contribution), moving
    out after year `move_out` to an apartment, saving a stated amount."""
    raw = _raw()
    raw["rent"]["monthly_rent"] = rent
    if move_out is not None:
        raw["rent"]["move_out_year"] = move_out
        raw["rent"]["reset_to_monthly_rent"] = apartment
        raw["sources"]["rent.move_out_year"] = "user"
        raw["sources"]["rent.reset_to_monthly_rent"] = "user"
    if saving is not None:
        raw["wait"]["monthly_saving"] = saving
        raw["sources"]["wait.monthly_saving"] = "user"
    return raw


def test_a_rent_of_zero_with_a_move_out_year_prices_home_then_the_apartment():
    raw = _at_home(rent=0, move_out=2, apartment=1_600)
    spec = load_config_dict(copy.deepcopy(raw))
    det = compute_deterministic(spec)
    dr = spec.simulation.discount_rate
    market = _effective_growth_rate(spec.rent.reset_market_escalation_rate, spec.economic)
    # by hand: nothing at home in years 1..2, the apartment from year 3, its
    # rent carried from today's $1,600 on the market track
    expected = sum(pv_single(1_600 * 12 * (1 + market) ** t, dr, t)
                   for t in range(3, spec.simulation.years + 1))
    assert det.rent.breakdown["rent_pv"] == pytest.approx(expected, rel=1e-12)
    flows = rent_flows(spec.rent, spec.simulation, spec.economic)
    other = flows[0]                       # year 1 at home: the renter's own costs alone
    assert flows[2] - flows[1] > 1_600 * 12 * 0.99   # the step lands in year 3


def test_a_contribution_at_home_runs_on_the_rent_track_until_the_move():
    raw = _at_home(rent=300, move_out=2, apartment=1_600)
    spec = load_config_dict(copy.deepcopy(raw))
    det = compute_deterministic(spec)
    dr = spec.simulation.discount_rate
    own = _effective_growth_rate(spec.rent.rent_escalation_rate, spec.economic)
    market = _effective_growth_rate(spec.rent.reset_market_escalation_rate, spec.economic)
    expected = (sum(pv_single(300 * 12 * (1 + own) ** t, dr, t) for t in (1, 2))
                + sum(pv_single(1_600 * 12 * (1 + market) ** t, dr, t)
                      for t in range(3, spec.simulation.years + 1)))
    assert det.rent.breakdown["rent_pv"] == pytest.approx(expected, rel=1e-12)


YEARS = "rent.move_out_year must be a whole year from 1 to 14"   # the horizon is 15


@pytest.mark.parametrize("change, message", [
    ({"move_out_year": 0}, YEARS),
    ({"move_out_year": 15}, YEARS),
    ({"move_out_year": 2.5}, YEARS),
    ({"reset_hazard": 0.1}, "two rent steps on one tenancy"),
    ({"move_out_year": None, "reset_to_monthly_rent": 1_600},
     "neither rent.reset_hazard nor rent.move_out_year"),
    ({"reset_to_monthly_rent": None},
     "rent.move_out_year is set but rent.reset_to_monthly_rent is missing"),
    ({"monthly_rent": -100}, "rent.monthly_rent must be >= 0"),
])
def test_what_the_move_out_refuses(change, message):
    raw = _at_home()
    for key, value in change.items():
        if value is None:
            raw["rent"].pop(key, None)
            raw["sources"].pop(f"rent.{key}", None)
        else:
            raw["rent"][key] = value
    with pytest.raises(ConfigValidationError, match=message):
        load_config_dict(raw)


@pytest.mark.parametrize("value, said", [
    ("2", 'got the text "2"; give a whole number, e.g. 2'),
    ("two", 'got the text "two"; give a whole number, e.g. 1'),
    ("20", 'got the text "20"; give a whole number, e.g. 1'),
])
def test_a_move_out_year_typed_as_text_is_named_as_text(value, said):
    raw = _at_home()
    raw["rent"]["move_out_year"] = value
    with pytest.raises(ConfigValidationError) as caught:
        load_config_dict(raw)
    assert str(caught.value).startswith(YEARS)
    assert str(caught.value).endswith(said)


ALREADY = ("; if you have already moved out, state the apartment rent as monthly_rent "
           "and leave move_out_year out")


@pytest.mark.parametrize("value, remedy", [(0, True), (-1, True), (15, False), (2.5, False)])
def test_a_move_out_year_of_zero_says_what_to_do_instead(value, remedy):
    raw = _at_home()
    raw["rent"]["move_out_year"] = value
    with pytest.raises(ConfigValidationError) as caught:
        load_config_dict(raw)
    assert str(caught.value).endswith(f"got {value}{ALREADY}" if remedy else f"got {value}")


def test_the_market_escalation_is_accepted_beside_a_move_out():
    raw = _at_home()
    raw["rent"]["reset_market_escalation_rate"] = 0.04
    load_config_dict(raw)


def test_the_wait_moves_out_first_when_it_buys_later():
    """Y < k: the wait pays the renter's flows until it buys, so it steps at
    Y + 1 as the rent option does."""
    raw = _at_home(move_out=1, saving=1_500)
    raw["wait"]["years"] = 3
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    k = doc["series"]["wait_build"]["purchase"]["year"]
    assert k >= 3
    left = doc["series"]["money_left"]
    # renting years: the wait's room is the rent option's, step included
    assert left["wait"][1] == left["rent"][1] and left["wait"][0] == left["rent"][0]
    assert left["rent"][0] - left["rent"][1] > 1_400          # the apartment from year 2


def test_after_the_move_the_stretch_states_the_apartment_year():
    doc = run_document(_at_home(move_out=2), today=TODAY, monte_carlo=False)
    renting = doc["series"]["stretch"]["renting"]
    after = renting["after_move_out"]
    assert after["year"] == 3
    assert after["money_left"] == doc["series"]["money_left"]["rent"][2]
    assert after["money_left"] < renting["money_left"] - 1_000
    assert 0 < after["housing_share"]
    plain = run_document(_raw(), today=TODAY, monte_carlo=False)
    assert "after_move_out" not in plain["series"]["stretch"]["renting"]


def test_a_rent_of_zero_with_no_move_out_says_what_the_rent_option_is():
    raw = _at_home(move_out=None)
    run = run_pipeline(raw, today=TODAY)
    said = [w for w in run.warnings if w.startswith("rent.monthly_rent is $0")]
    assert len(said) == 1 and "rent.move_out_year" in said[0]
    assert not any(w.startswith("rent.monthly_rent is $0")
                   for w in run_pipeline(_at_home(), today=TODAY).warnings)


def test_at_home_the_cost_gap_saving_is_refused_with_a_question():
    """The owner's ruling: at home, cost_gap would save the whole owning cost,
    a figure no one at home saves; the engine refuses it and says to ask."""
    raw = _at_home(saving=None)
    raw["wait"].pop("monthly_saving", None)
    raw["sources"].pop("wait.monthly_saving", None)
    with pytest.raises(Exception, match="ask how much"):
        run_document(raw, today=TODAY, monte_carlo=False)
    # Ruling 2026-12-08: a household at home is rent 0 OR a move-out year; a
    # $300 contribution with no saving priced cost_gap at $2,766 a month on
    # the example household.
    home = _at_home(rent=300, saving=None)
    home["wait"].pop("monthly_saving", None)
    home["sources"].pop("wait.monthly_saving", None)
    with pytest.raises(Exception, match="ask how much"):
        run_document(home, today=TODAY, monte_carlo=False)
    away = _at_home(rent=300, move_out=None, saving=None)      # a low rent away from home
    away["wait"].pop("monthly_saving", None)
    away["sources"].pop("wait.monthly_saving", None)
    run_document(away, today=TODAY, monte_carlo=False)


def test_the_single_path_futures_price_the_same_step():
    """With no uncertainty input the Monte Carlo is one path: its rent PV is
    the central line's, so the move-out reaches the futures too."""
    raw = _at_home()
    raw["simulation"] = {"num_sims": 20, "random_seed": 1}
    doc = run_document(raw, today=TODAY)
    mc = doc["monte_carlo"]["rent"]["mean"]
    assert mc == pytest.approx(doc["deterministic"]["rent"]["total_pv"], rel=1e-9)
    # The wait that moves out before it buys (Y = 1 < k = 3), on the same path.
    raw = _at_home(move_out=1, saving=1_500)
    raw["wait"]["years"] = 3
    raw["simulation"] = {"num_sims": 20, "random_seed": 1}
    doc = run_document(raw, today=TODAY)
    assert doc["monte_carlo"]["wait"]["mean"] == pytest.approx(
        doc["deterministic"]["wait"]["total_pv"], rel=1e-9)


def test_the_rent_shock_moves_the_apartment_rent():
    """The design: rent_escalation_vol moves the apartment rent as it moves
    any rent. At rent 0 the whole rent PV is the apartment's, so a shock that
    reached only the own track left its spread at exactly 0."""
    raw = _home_no_wait()
    raw["simulation"] = {"num_sims": 200, "random_seed": 1, "rent_escalation_vol": 0.05}
    doc = run_document(raw, today=TODAY)
    assert doc["monte_carlo"]["rent"]["std"] > 1_000


def test_a_frozen_shelter_channel_still_moves_out():
    """Frozen shelter prices the central line's tenancy: home, then the
    apartment from Y + 1, never home the whole stay."""
    from hde.monte_carlo import addressed_streams, run_monte_carlo
    raw = _home_no_wait()
    raw["simulation"] = {"num_sims": 50, "random_seed": 1, "rent_escalation_vol": 0.05}
    spec = load_config_dict(raw)
    frozen = run_monte_carlo(spec, addressed_streams(1), freeze=[5]).rent
    assert float(frozen.pvs.mean()) == pytest.approx(
        compute_deterministic(spec).rent.total_pv, rel=1e-9)


def test_the_example_household_runs():
    doc = run_document(_raw(AT_HOME), today=TODAY, monte_carlo=False)
    assert doc["series"]["stretch"]["renting"]["after_move_out"]["year"] == 3
    assert "wait" in doc["deterministic"]


# ---------------------------------------------------------------------------
# Siblings: the surfaces drawn around one rent (sweep 2026-12-08)
# ---------------------------------------------------------------------------

def _home_no_wait(rent=0):
    raw = _at_home(rent=rent)
    raw.pop("wait")
    raw["sources"].pop("wait.monthly_saving", None)
    raw["sources"].pop("wait.years", None)
    return raw


def test_break_even_on_a_zero_rent_asks_for_the_bracket():
    """The default money bracket is 0.25x-4x the figure; at 0 it is 0-0, and
    "the high end is one the config refuses beyond" was not so."""
    from hde.break_even import solve_break_even
    with pytest.raises(ValueError, match=r"rent.monthly_rent is 0 in the YAML"):
        solve_break_even(_home_no_wait(), "rent.monthly_rent")
    assert solve_break_even(_home_no_wait(), "rent.monthly_rent", 0, 2_000)["bracket"] == [0, 2_000]
    assert solve_break_even(_home_no_wait(rent=300), "rent.monthly_rent")["bracket"] == [75.0, 1200.0]


@pytest.mark.parametrize("flag", ["--story", "--plots"])
@pytest.mark.parametrize("rent, move_out", [(0, 2), (300, 2), (0, None)])
def test_the_story_flags_refuse_a_household_at_home(flag, rent, move_out, tmp_path, capsys,
                                                    monkeypatch):
    """The story's acts draw one rent the whole stay and solve its flip on
    0.25x-4x of it: at home that rent is not the one the household will pay."""
    import sys
    from hde.cli import main
    raw = _home_no_wait(rent=rent)
    if move_out is None:
        raw["rent"].pop("move_out_year")
        raw["rent"].pop("reset_to_monthly_rent")
        raw["sources"].pop("rent.move_out_year")
        raw["sources"].pop("rent.reset_to_monthly_rent")
    config = tmp_path / "home.yaml"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", "-q", flag, str(out)])
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"Error: {flag} is not drawn for a household living with family")
    assert not out.exists()


def test_the_story_itself_refuses_a_move_out():
    from hde.config import load_config_dict
    from hde.deterministic import compute_deterministic
    from hde.story_plots import render_decision_story
    spec = load_config_dict(_home_no_wait(rent=300))
    with pytest.raises(ValueError, match="living with family"):
        render_decision_story(spec, compute_deterministic(spec), None, out_dir="/nonexistent/x")


def test_the_one_sided_hint_names_no_refused_key_beside_a_move_out():
    """The hint's lease-reset remedy is refused beside rent.move_out_year."""
    from hde.config import coherence_warnings, load_config_dict
    raw = _home_no_wait(rent=300)
    raw["simulation"] = {"value_growth_vol": 0.1}
    said = [w for w in coherence_warnings(load_config_dict(raw))
            if w.startswith("one-sided uncertainty")]
    assert len(said) == 1 and "simulation.rent_escalation_vol" in said[0]
    assert "reset_hazard" not in said[0]
    raw = _raw()
    raw.pop("wait")
    raw["sources"].pop("wait.years", None)
    raw["simulation"] = {"value_growth_vol": 0.1}
    said = [w for w in coherence_warnings(load_config_dict(raw))
            if w.startswith("one-sided uncertainty")]
    assert len(said) == 1 and "rent.reset_hazard with rent.reset_to_monthly_rent" in said[0]


def test_the_story_flags_still_draw_a_low_rent_away_from_home(tmp_path, capsys, monkeypatch):
    """Only $0 or a move-out year is a household at home; a low rent is a rent."""
    import sys
    from hde.cli import main
    raw = _home_no_wait(rent=600)
    for key in ("move_out_year", "reset_to_monthly_rent"):
        raw["rent"].pop(key)
        raw["sources"].pop(f"rent.{key}")
    config = tmp_path / "low.yaml"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", "-q",
                                      "--plots", str(out)])
    assert main() == 0
    assert out.exists()


def test_the_wait_pays_the_shocked_apartment_rent_before_it_buys():
    """The wait's rent flows on a path are that path's rent: moving out in
    year 2 and buying in year 3, its spread under the rent shock alone comes
    from the apartment years."""
    raw = _at_home(move_out=1, saving=1_500)
    raw["wait"]["years"] = 3
    raw["simulation"] = {"num_sims": 200, "random_seed": 1, "rent_escalation_vol": 0.05}
    doc = run_document(raw, today=TODAY)
    assert doc["monte_carlo"]["wait"]["std"] > 10


def test_the_market_rate_the_apartment_rides_on_is_echoed_when_defaulted():
    """At rent 0 the whole rent PV rides on the apartment's market rate; an
    omitted one is a default the read-back names, as beside a reset hazard."""
    assert "rent.reset_market_escalation_rate" in load_config_dict(_at_home()).defaults_applied
    stated = _at_home()
    stated["rent"]["reset_market_escalation_rate"] = 0.031
    assert "rent.reset_market_escalation_rate" not in load_config_dict(stated).defaults_applied
    assert "rent.reset_market_escalation_rate" not in load_config_dict(_raw()).defaults_applied


def test_a_null_move_out_year_is_the_key_left_out():
    """Like its pair reset_to_monthly_rent (rev-r5 lows a, d): null is no move."""
    raw = _at_home(move_out=None)
    raw["rent"]["move_out_year"] = None
    raw["sources"]["rent.move_out_year"] = "user"
    run = run_pipeline(raw, today=TODAY)
    assert run.spec.rent.move_out_year is None
    assert any(w.startswith("rent.monthly_rent is $0") for w in run.warnings)


def test_the_read_back_states_the_step():
    """Ruling 2026-12-08: one line, both blocks, only with Y."""
    run = run_pipeline(_raw(AT_HOME), today=TODAY)
    want = ("rent: $300/month to year 2, then $1,600/month (today's asking rent) from year 3, "
            "carried forward at 3.12% a year (1.0% real, rent.reset_market_escalation_rate)")
    assert run.read_back.count(want) == 1
    assert run.read_back_short.count(want) == 1
    # Before decisiveness:, which the best guess: lines follow directly.
    for block in (run.read_back, run.read_back_short):
        assert block[block.index(want) + 1].startswith("decisiveness:")
    plain = run_pipeline(_raw(), today=TODAY)
    assert not any(l.startswith("rent: $") for l in plain.read_back + plain.read_back_short)


def test_the_step_line_reads_a_real_run_as_real():
    raw = _home_no_wait(rent=0)
    raw["economic"] = {"mode": "real", "inflation_rate": 0.021}
    raw["rates"] = "real"
    raw["rent"]["reset_market_escalation_rate"] = 0.015
    raw["sources"]["rent.reset_market_escalation_rate"] = "assistant"
    run = run_pipeline(raw, today=TODAY)
    line = [l for l in run.read_back if l.startswith("rent: $")]
    assert line == ["rent: $0/month to year 2, then $1,600/month (today's asking rent) from "
                    "year 3, carried forward at 1.50% a year, real "
                    "(rent.reset_market_escalation_rate)"]
    # trial 15 A: the table's row prints the figure the same way (money.percent)
    from hde.run import run_document
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False)
    (row,) = [r for r in doc["ranking"]["numbers"]
              if r["label"] == "Apartment rent increases"]
    assert row["figure"].startswith("1.50% "), row


def _moving_before_the_purchase():
    """rev-r6 D3's case: the example household moving out after year 1 into a
    $2,100 apartment and waiting four years: the apartment's first year (2)
    is a year the wait still saves in."""
    raw = _raw(AT_HOME)
    raw["rent"].update(move_out_year=1, reset_to_monthly_rent=2_100)
    raw["wait"]["years"] = 4
    return raw


def test_after_the_move_the_stretch_states_what_is_left_to_live_on():
    """Judge round 6, item 4, and rev-r6 D3: "$2,323 from year 2" held the
    $1,500 the wait still saves; the block carries the saving and what is
    left after it, as year 1's does."""
    doc = run_document(_moving_before_the_purchase(), today=TODAY, monte_carlo=False)
    after = doc["series"]["stretch"]["renting"]["after_move_out"]
    assert doc["deterministic"]["wait"] is not None
    assert after["year"] == 2 <= doc["series"]["wait_build"]["purchase"]["year"]
    assert after["saving"] == 1_500
    assert after["left_to_live_on"] == after["money_left"] - 1_500
    # retired 2026-12-09: the flow's stretch part quoted these; the
    # friend's voice has none, and the breach after the move is said as its
    # warning (tests/test_judge6_sentences.py)


def test_a_move_after_the_purchase_saves_nothing_in_the_apartment_year():
    """The example moves out after year 2 and buys in year 2: in year 3 only
    the rent option is in the apartment, and it saves nothing."""
    doc = run_document(_raw(AT_HOME), today=TODAY, monte_carlo=False)
    after = doc["series"]["stretch"]["renting"]["after_move_out"]
    assert after["year"] == 3 > doc["series"]["wait_build"]["purchase"]["year"]
    assert after["saving"] == 0
    assert after["left_to_live_on"] == after["money_left"]


def test_the_purchase_year_itself_still_saves():
    """The saving is deposited at the end of year k, the purchase year (as
    money_left.of_which_saving counts it), so an apartment year equal to k
    holds it."""
    raw = _raw(AT_HOME)
    raw["rent"]["move_out_year"] = 1
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    after = doc["series"]["stretch"]["renting"]["after_move_out"]
    assert after["year"] == doc["series"]["wait_build"]["purchase"]["year"] == 2
    assert after["saving"] == 1_500 == doc["series"]["money_left"]["of_which_saving"][1]
