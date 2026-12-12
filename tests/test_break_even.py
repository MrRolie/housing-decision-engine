"""
--break-even KEY[=lo:hi] (2026-09-02, product direction): most users
arrive certain about one side ("houses in Laval around $650k") and want the
threshold on the other ("what rent keeps renting the better deal?", or "what
price makes buying worth it at my rent?"). A sweep grid brackets that; this
solves it: the value of ONE input where the two priced options' deterministic
total PVs cross, plus the tie-band edges around it (the same 5% band the
verdict uses), so the answer reads "renting is cheaper below $X, too close to
call between $A and $B, buying is cheaper above $B".
"""

import itertools

import pytest

from hde.anchors import ANCHORS
from hde.break_even import (format_break_even, parse_break_even, solve_break_even,
                            solve_break_even_across)
from hde.config import load_config_dict
from hde.deterministic import compute_deterministic
from hde.sweep import with_value

BAND = ANCHORS["verdict.tie_band"].value


def _base(**over):
    cfg = {
        "years": 10, "rates": "real",
        "rent": {"monthly_rent": 2000, "rent_escalation_rate": 0.0, "invested_down_payment": 85_000},
        "condo": {
            "initial_value": 400_000, "monthly_fee": 300, "value_growth_rate": 0.0,
            "down_payment": 80_000, "mortgage_rate": 0.04, "mortgage_term_years": 25,
            "purchase_costs": 5_000,
            "other_recurring_costs": [{"name": "tax", "annual_amount": 3_000, "escalation_rate": 0.0}],
        },
    }
    cfg.update(over)
    return cfg


def _gap(raw, key, v):
    det = compute_deterministic(load_config_dict(with_value(raw, key, v)))
    return det.rent.total_pv - det.condo.total_pv


class TestParse:
    def test_bare_key_and_bracket_forms(self):
        assert parse_break_even("rent.monthly_rent") == ("rent.monthly_rent", None, None)
        assert parse_break_even("condo.initial_value=300000:900000") == ("condo.initial_value", 300000.0, 900000.0)

    def test_rejects_malformed(self):
        with pytest.raises(ValueError):
            parse_break_even("rent.monthly_rent=1000")
        with pytest.raises(ValueError):
            parse_break_even("=1:2")


class TestSolve:
    def test_rent_break_even_is_where_the_totals_cross(self):
        raw = _base()
        out = solve_break_even(raw, "rent.monthly_rent")
        assert out["options"] == ["condo", "rent"]
        assert len(out["break_evens"]) == 1
        be = out["break_evens"][0]
        assert abs(_gap(raw, "rent.monthly_rent", be["value"])) < 1.0  # dollars of PV
        # Renting is cheaper below the break-even rent, the condo above it.
        assert be["cheaper_below"] == "rent" and be["cheaper_above"] == "condo"
        lo, hi = be["tie_band"]
        assert lo < be["value"] < hi
        # At the band edges the margin is exactly the tie band of the winner's PV.
        for edge in (lo, hi):
            det = compute_deterministic(load_config_dict(with_value(raw, "rent.monthly_rent", edge)))
            a, b = det.rent.total_pv, det.condo.total_pv
            assert abs(abs(a - b) / abs(min(a, b)) - BAND) < 1e-4

    def test_price_break_even_from_the_rent_side(self):
        raw = _base()
        out = solve_break_even(raw, "condo.initial_value")
        assert len(out["break_evens"]) == 1
        be = out["break_evens"][0]
        assert be["cheaper_below"] == "condo" and be["cheaper_above"] == "rent"
        assert abs(_gap(raw, "condo.initial_value", be["value"])) < 1.0

    def test_default_bracket_is_a_quarter_to_four_times_the_base_value(self):
        out = solve_break_even(_base(), "rent.monthly_rent")
        assert out["bracket"] == [500.0, 8000.0] and out["base_value"] == 2000

    def test_no_crossing_in_bracket_is_said_not_invented(self):
        out = solve_break_even(_base(), "rent.monthly_rent", lo=100.0, hi=200.0)
        assert out["break_evens"] == [] and out["cheaper_throughout"] == "rent"


class TestNoCrossingNamesTheBracketAndTheWidening:
    """A bracket with no crossing used to print `<opt> is cheaper throughout`
    and nothing else — not the bounds it held for, nor what to run next. The
    line names both ends, which option is cheaper at each, and the widened
    bracket on the side where the gap narrows (2026-09-04)."""

    def test_the_gap_narrowing_upward_widens_the_high_end(self):
        from hde.break_even import threshold_sentences
        out = solve_break_even(_base(), "rent.monthly_rent", lo=100.0, hi=200.0)
        assert out["no_crossing"]["widen"] == [100.0, 300.0]
        [line] = threshold_sentences("rent.monthly_rent", out, BAND)
        assert line == ("no crossing between 100 and 200: rent is cheaper at both ends — "
                        "widen with --break-even rent.monthly_rent=100:300")
        assert line in format_break_even(out)

    def test_the_gap_narrowing_downward_widens_the_low_end_never_below_half(self):
        from hde.break_even import threshold_sentences
        out = solve_break_even(_base(), "rent.monthly_rent", lo=5_000.0, hi=6_000.0)
        assert out["cheaper_throughout"] == "condo"
        [line] = threshold_sentences("rent.monthly_rent", out, BAND)
        assert line.startswith("no crossing between 5,000 and 6,000: condo is cheaper at both ends")
        assert line.endswith("widen with --break-even rent.monthly_rent=4000:6000")

    def test_an_integer_key_widens_in_whole_values(self):
        from hde.break_even import threshold_sentences
        out = solve_break_even(_base(), "years", lo=2, hi=4)
        if out["break_evens"]:
            pytest.skip("this config crosses inside 2–4 years")
        [line] = threshold_sentences("years", out, BAND)
        assert "--break-even years=" in line
        lo, hi = line.rsplit("=", 1)[1].split(":")
        assert int(lo) >= 1 and int(hi) > int(lo)

    def test_an_across_row_carries_the_same_line(self):
        across = solve_break_even_across(_base(), "rent.monthly_rent", 100.0, 200.0,
                                         "condo.value_growth_rate", [0.0, 0.02])
        from hde.break_even import across_row_sentence
        for row in across["rows"]:
            text = across_row_sentence("rent.monthly_rent", "condo.value_growth_rate", row, BAND)
            assert "no crossing between 100 and 200" in text and "widen with" in text

    def test_three_options_refused(self):
        raw = _base(house={"initial_value": 500_000, "all_cash": True, "value_growth_rate": 0.0})
        with pytest.raises(ValueError, match="exactly two"):
            solve_break_even(raw, "rent.monthly_rent")

    def test_defaulted_key_needs_an_explicit_bracket(self):
        raw = _base()
        del raw["rent"]["invested_down_payment"]
        with pytest.raises(ValueError, match="lo:hi"):
            solve_break_even(raw, "rent.invested_down_payment")


class TestFormat:
    def test_text_reads_as_a_threshold_sentence(self):
        out = solve_break_even(_base(), "rent.monthly_rent")
        text = format_break_even(out)
        assert "Break-even rent.monthly_rent" in text and "a market_scenario prior does not move it" in text
        assert "rent is cheaper below" in text and "condo is cheaper above" in text
        assert "too close to call between" in text
        # Band-first, and the JSON entry leads with the same sentence (three evaluation
        # serves copied a crossing-first shape into the user's text).
        be = out["break_evens"][0]
        assert list(be)[0] == "sentence"
        lo, hi = be["tie_band"]
        assert be["sentence"].startswith(f"rent is cheaper below {lo:,.0f}; too close to call between {lo:,.0f} and {hi:,.0f}; condo is cheaper above {hi:,.0f}")
        assert be["sentence"] in text

    def test_the_band_rule_is_stated_once_in_the_header(self):
        """The rule `band = 5% of the cheaper option's PV` used to close every
        sentence; it is one fact, stated in the block's header (2026-09-04)."""
        out = solve_break_even(_base(), "rent.monthly_rent")
        be = out["break_evens"][0]
        assert be["sentence"].endswith(f"(crossing {be['value']:,.0f})")
        text = format_break_even(out)
        assert text.count("band = 5% of the cheaper option's PV") == 1
        assert "band = 5% of the cheaper option's PV" in text.splitlines()[1]

    def test_the_story_keeps_the_band_clause_on_its_own_caption(self):
        from hde.break_even import band_sentence
        out = solve_break_even(_base(), "rent.monthly_rent")
        be = out["break_evens"][0]
        assert band_sentence("rent.monthly_rent", be, BAND).endswith(
            "band = 5% of the cheaper option's PV)")


class TestCliffNoteIsOneSentence:
    def _cfg(self):
        return {
            "years": 10, "discount_rate": 0.03, "province": "QC", "rates": "real", "rates": "real",
            "house": {"initial_value": 600_000, "value_growth_rate": 0.0,
                      "cash_available": 130_000, "purchase_costs": 5_000,
                      "mortgage_rate": 0.04, "mortgage_term_years": 25,
                      "mortgage_insurance": "auto"},
            "rent": {"monthly_rent": 2_300, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 125_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }

    def test_the_cliff_clause_is_one_sentence(self):
        note = solve_break_even(self._cfg(), "house.initial_value")["note"]
        clause = next(c for c in note.split("; ") if "mortgage-insurance cliff" in c)
        assert clause == (
            "the crossing at 625,000 is the mortgage-insurance cliff — house uninsured just "
            "below it, insured (2.80% premium on the loan) just above — not a smooth cost "
            "crossing: the tie band around it is the step's width, not a range of near-ties")


class TestIntegerInputs:
    def test_years_reports_the_first_year_the_other_side_wins(self):
        raw = _base()
        out = solve_break_even(raw, "years", lo=2, hi=30)
        assert len(out["break_evens"]) == 1
        be = out["break_evens"][0]
        assert isinstance(be["value"], int) and be["last_value_below"] == be["value"] - 1
        # The sign really changes between those two integers.
        g_below = _gap(raw, "years", be["last_value_below"])
        g_above = _gap(raw, "years", be["value"])
        assert (g_below > 0) != (g_above > 0)
        assert all(e is None or isinstance(e, int) for e in be["tie_band"])
        assert "is cheaper up to years=" in format_break_even(out)


class TestRefusedPoints:
    """A bracket end the loader refuses (price below the fixed down payment) must
    shrink the search and say so — never surface as a traceback (review, 2026-09-02)."""

    def test_refused_tail_shrinks_the_search_and_is_reported(self):
        raw = _base()
        raw["condo"]["down_payment"] = 120_000
        raw["rent"]["invested_down_payment"] = 125_000
        # default bracket 100k–1.6M; 100k < down payment, and $120,000 is under
        # the minimum down payment at 1.6M (20% at $1.5 million or more)
        out = solve_break_even(raw, "condo.initial_value")
        assert out["bracket"] == [100_000.0, 1_600_000.0]
        assert out["refused"]["count"] == 2 and out["refused"]["values"] == [100_000.0, 1_600_000.0]
        reason = out["refused"]["reason"]
        assert "down_payment must be in [0, initial_value]" in reason
        # rev-r11 B1/L2: the search runs to each refusal edge, and the reason
        # is the refusal just past it (here a cent short of the minimum)
        assert ("down payment $120,000.00 (8.28% of the $1,450,001 price) is under Canada's "
                "minimum down payment of $120,000.10") in reason, reason
        assert out["searched"] == [[120_000.0, 1_450_000.0]]
        text = format_break_even(out)
        assert "refuses 2 point(s)" in text and "searched 120,000–1,450,000" in text

    def test_a_refused_low_tail_is_named_by_its_edge(self):
        """Three low prices are refused, each for its own figures; the reason
        is the one nearest the search, where the refusal begins."""
        raw = _base()
        raw["condo"].pop("down_payment", None)
        raw["condo"]["cash_available"] = 325_000
        raw["rent"]["invested_down_payment"] = 325_000
        out = solve_break_even(raw, "condo.initial_value", lo=10_000, hi=1_000_000)
        assert out["refused"]["values"] == [10_000.0, 133_750.0, 257_500.0]
        assert out["refused"]["reason"].endswith("above the price $319,999"), out["refused"]
        assert out["searched"] == [[320_000.0, 1_000_000.0]]

    def test_every_point_refused_is_a_clear_error(self):
        raw = _base()
        raw["condo"]["down_payment"] = 120_000
        raw["rent"]["invested_down_payment"] = 125_000
        with pytest.raises(ValueError, match="refused every point"):
            solve_break_even(raw, "condo.initial_value", lo=10_000, hi=50_000)

    def test_cli_reports_a_refused_bracket_without_a_traceback(self, tmp_path, monkeypatch, capsys):
        import sys
        from hde.cli import main as cli_main
        cfg = tmp_path / "refused.yaml"
        cfg.write_text(
            "years: 10\nrent:\n  monthly_rent: 2000\n  invested_down_payment: 125000\n"
            "condo:\n  initial_value: 400000\n  monthly_fee: 300\n  down_payment: 120000\n"
            "  mortgage_rate: 0.04\n  mortgage_term_years: 25\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(sys, "argv", ["hde", str(cfg), "--no-monte-carlo",
                                          "--break-even", "condo.initial_value=10000:50000"])
        assert cli_main() == 1
        err = capsys.readouterr().err
        assert "refused every point" in err and "Traceback" not in err


class TestBandEdges:
    def test_edges_sit_where_the_gap_equals_the_tie_band(self):
        raw = _base()
        out = solve_break_even(raw, "rent.monthly_rent")
        be = out["break_evens"][0]
        left, right = be["tie_band"]
        assert left is not None and right is not None and left < be["value"] < right
        for edge_v in (left, right):
            det = compute_deterministic(load_config_dict(with_value(raw, "rent.monthly_rent", edge_v)))
            cheaper = min(det.rent.total_pv, det.condo.total_pv)
            assert abs(det.rent.total_pv - det.condo.total_pv) / cheaper == pytest.approx(BAND, rel=1e-6)


class TestPriorDoesNotMoveTheThreshold:
    """Round 5b: the trial run ran a demographic-prior variant to test the threshold's
    growth sensitivity; the prior's drift enters the Monte Carlo only, so the
    deterministic crossing is identical and the output must say so."""

    def test_identical_crossing_and_a_note(self):
        raw = _base()
        raw["house"] = {**raw.pop("condo"), "annual_maintenance_rate": 0.01}
        del raw["house"]["monthly_fee"]
        base = solve_break_even(raw, "rent.monthly_rent")
        with_prior = solve_break_even(
            {**raw, "market_scenario": {"path": "tests/fixtures/scenario_prior_golden.json",
                                        "geography": "LAVAL_RA13"}},
            "rent.monthly_rent")
        assert with_prior["break_evens"][0]["value"] == pytest.approx(base["break_evens"][0]["value"])
        assert "note" not in base and "does not move this threshold" in with_prior["note"]
        assert "does not move this threshold" in format_break_even(with_prior)


class TestAcrossASweep:
    """Round 5b: 'the threshold at 0% and at 2% growth' must be one command —
    --break-even re-solved at every --sweep point."""

    def test_threshold_re_solved_at_each_growth_point(self):
        raw = _base()
        across = solve_break_even_across(raw, "rent.monthly_rent", None, None,
                                         "condo.value_growth_rate", [0.0, 0.02])
        assert across["key"] == "condo.value_growth_rate" and len(across["rows"]) == 2
        t0 = across["rows"][0]["break_evens"][0]["value"]
        t2 = across["rows"][1]["break_evens"][0]["value"]
        assert t2 < t0  # faster appreciation: renting needs a lower rent to stay ahead
        assert t0 == pytest.approx(solve_break_even(raw, "rent.monthly_rent")["break_evens"][0]["value"])

    def test_cli_prints_and_rides_json(self, tmp_path, monkeypatch, capsys):
        import json, sys
        from hde.cli import main as cli_main
        import yaml
        cfg = tmp_path / "two.yaml"
        cfg.write_text(yaml.safe_dump(_base()), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["hde", str(cfg), "--no-monte-carlo", "--json",
                                          "--break-even", "rent.monthly_rent",
                                          "--sweep", "condo.value_growth_rate=0:0.02:3"])
        assert cli_main() == 0
        doc = json.loads(capsys.readouterr().out)
        rows = doc["break_evens"][0]["across"][0]["rows"]
        assert [r["value"] for r in rows] == [0.0, 0.01, 0.02]
        monkeypatch.setattr(sys, "argv", ["hde", str(cfg), "--no-monte-carlo",
                                          "--break-even", "rent.monthly_rent",
                                          "--sweep", "condo.value_growth_rate=0:0.02:3"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        assert "across condo.value_growth_rate (the threshold re-solved at each value):" in out
        assert out.count("condo.value_growth_rate=") >= 3

    def test_sweeping_the_break_even_key_itself_adds_no_across_block(self, tmp_path, monkeypatch, capsys):
        import json, sys
        from hde.cli import main as cli_main
        import yaml
        cfg = tmp_path / "two.yaml"
        cfg.write_text(yaml.safe_dump(_base()), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["hde", str(cfg), "--no-monte-carlo", "--json",
                                          "--break-even", "rent.monthly_rent",
                                          "--sweep", "rent.monthly_rent=1500:3000:4"])
        assert cli_main() == 0
        assert "across" not in json.loads(capsys.readouterr().out)["break_evens"][0]


class TestRateKeyBrackets:
    """2026-09-03 review: `--break-even condo.value_growth_rate` refused with
    "only money inputs get a default bracket" — the threshold question users
    actually ask about growth needed a bracket they had no way to guess. Rate
    keys get sensible defaults, and the output says which bracket was used."""

    def test_defaults_cover_the_rate_keys(self):
        from hde.break_even import RATE_BRACKETS
        assert RATE_BRACKETS["value_growth_rate"] == (-0.02, 0.05)
        assert RATE_BRACKETS["rent_escalation_rate"] == (-0.01, 0.05)
        assert RATE_BRACKETS["annual_maintenance_rate"] == (0.0, 0.03)
        assert RATE_BRACKETS["mortgage_rate"] == (0.01, 0.10)
        assert RATE_BRACKETS["discount_rate"] == (0.0, 0.08)

    def test_growth_solves_without_a_manual_bracket(self):
        out = solve_break_even(_base(), "condo.value_growth_rate")
        assert out["bracket"] == [-0.02, 0.05]
        assert out["break_evens"] or "cheaper_throughout" in out

    def test_a_rate_key_absent_from_the_yaml_still_gets_its_bracket(self):
        raw = _base()
        raw["condo"].pop("value_growth_rate")
        out = solve_break_even(raw, "condo.value_growth_rate")
        assert out["bracket"] == [-0.02, 0.05] and out["base_value"] is None

    def test_a_manual_bracket_still_wins(self):
        out = solve_break_even(_base(), "condo.value_growth_rate", -0.01, 0.03)
        assert out["bracket"] == [-0.01, 0.03]

    def test_the_output_says_the_bracket_used(self):
        out = solve_break_even(_base(), "condo.value_growth_rate")
        assert "bracket -2.00%–5.00%" in format_break_even(out)

    def test_a_key_that_is_neither_money_nor_rate_still_asks_for_one(self):
        # judge10 T3: the amortization and renewal term now have year brackets
        with pytest.raises(ValueError, match="lo:hi"):
            solve_break_even(_base(), "years")

    def test_a_guessed_year_count_searches_its_declared_bracket(self):
        from hde.break_even import YEAR_BRACKETS
        out = solve_break_even(_base(), "condo.mortgage_term_years")
        assert tuple(out["searched"][0]) == YEAR_BRACKETS["mortgage_term_years"] == (10, 30)


class TestDeclaredSourcesAtGridPoints:
    """The threshold on a key declared `anchor:<name>` must solve: every grid
    point used to be refused because the copied YAML re-validated the
    declaration against the anchor's figure (2026-09-04)."""

    def _raw(self):
        raw = _base(discount_rate=0.03)
        raw["sources"] = {"discount_rate": "anchor:simulation.discount_rate"}
        return raw

    def test_the_break_even_solves_instead_of_refusing_every_point(self):
        out = solve_break_even(self._raw(), "discount_rate", 0.0, 0.08)
        assert "refused" not in out, out
        assert out["searched"] == [[0.0, 0.08]]

    def test_the_across_rows_lift_the_swept_keys_declaration_too(self):
        raw = self._raw()
        across = solve_break_even_across(raw, "rent.monthly_rent", None, None,
                                         "discount_rate", [0.02, 0.04])
        assert all(row["break_evens"] for row in across["rows"]), across


class TestValuesPrintByTheKeysKind:
    """`--break-even condo.purchase_costs=0:6000` printed "0.00%–6,000" and
    "no crossing between 0.00% and 6,000": the low bound was formatted by its
    size, not by the key's kind (2026-09-08). A dollar key prints as money at
    every magnitude; a rate key keeps the percent form."""

    def test_bracket_bounds_and_the_no_crossing_line_print_as_money(self):
        from hde.break_even import read_back_block
        out = solve_break_even(_base(), "condo.purchase_costs", lo=0.0, hi=6_000.0)
        text = format_break_even(out)
        assert "bracket 0–6,000" in text
        assert "no crossing between 0 and 6,000: condo is cheaper at both ends" in text
        assert "0.00%" not in text
        assert read_back_block(out)[0].startswith("break-even condo.purchase_costs (bracket 0–6,000;")

    def test_the_formatter_goes_by_kind_not_magnitude(self):
        from hde.sweep import _fmt_value
        assert _fmt_value("condo.purchase_costs", 0.0) == "0"
        assert _fmt_value("condo.purchase_costs", 6_000) == "6,000"
        assert _fmt_value("condo.other_recurring_costs.tax.annual_amount", 0.5) == "0"
        assert _fmt_value("condo.value_growth_rate", 0.0) == "0.00%"
        assert _fmt_value("condo.value_growth_rate", 1.5) == "150.00%"
        assert _fmt_value("years", 7) == "7"


class TestTheWidenHintRespectsAZeroFloor:
    """A property-tax rate widened to 0% was then offered "widen with
    … = -0.005:…" (2026-09-08): the hint walked one bracket width below a
    floor the input cannot cross. A dollar figure, a tax or cost rate, a
    mortgage rate or a volatility stops at 0 — the hint stops there too, and
    at 0 the only direction left is up. A growth, escalation, return or
    discount rate may be negative and keeps the open floor."""

    def _rent_cheaper(self):
        raw = _base()
        raw["rent"]["monthly_rent"] = 1_200
        return raw

    def test_a_money_key_at_zero_says_so_and_widens_upward(self):
        from hde.break_even import read_back_block, threshold_sentences
        out = solve_break_even(self._rent_cheaper(), "condo.purchase_costs", lo=0.0, hi=6_000.0)
        record = out["no_crossing"]
        assert record["narrows_toward"] == "low" and record["at_floor"] is True
        assert record["widen"] == [0.0, 12_000.0]
        [line] = threshold_sentences("condo.purchase_costs", out, BAND)
        assert line == ("no crossing down to 0 on condo.purchase_costs: rent is cheaper throughout "
                        "that range — widen upward with --break-even condo.purchase_costs=0:12000")
        assert line in format_break_even(out) and line in read_back_block(out)[1]

    def test_a_tax_rate_never_goes_negative(self):
        from hde.break_even import threshold_sentences
        raw = self._rent_cheaper()
        raw["condo"]["property_tax_rate"] = 0.01
        del raw["condo"]["other_recurring_costs"]
        out = solve_break_even(raw, "condo.property_tax_rate", lo=0.0, hi=0.005)
        assert out["no_crossing"]["widen"] == [0.0, 0.01]
        [line] = threshold_sentences("condo.property_tax_rate", out, BAND)
        assert line.endswith("widen upward with --break-even condo.property_tax_rate=0:0.01")
        assert "-0.005" not in line

    def test_a_growth_rate_keeps_the_open_floor(self):
        from hde.break_even import threshold_sentences
        out = solve_break_even(_base(), "condo.value_growth_rate", lo=0.0, hi=0.01)
        assert out["no_crossing"]["narrows_toward"] == "low"
        assert out["no_crossing"]["at_floor"] is False
        assert out["no_crossing"]["widen"] == [-0.01, 0.01]
        [line] = threshold_sentences("condo.value_growth_rate", out, BAND)
        assert line.endswith("widen with --break-even condo.value_growth_rate=-0.01:0.01")

    def test_the_floor_is_by_key_kind(self):
        from hde.break_even import floor_at_zero
        assert floor_at_zero("condo.purchase_costs") and floor_at_zero("rent.monthly_rent")
        assert floor_at_zero("house.property_tax_rate") and floor_at_zero("condo.mortgage_rate")
        assert floor_at_zero("condo.other_recurring_costs.tax.annual_amount")
        assert floor_at_zero("simulation.investment_return_vol")
        assert not floor_at_zero("condo.value_growth_rate")
        assert not floor_at_zero("rent.rent_escalation_rate")
        assert not floor_at_zero("discount_rate")


class TestQuotedRateThresholdsCarryTheRealEquivalent:
    """`--break-even <opt>.value_growth_rate` in nominal mode solves on quoted
    rates; each band edge and the crossing state their real equivalent once,
    and an `across` row over such a key labels its point the same way
    (2026-09-08). Real mode is unchanged."""

    PI = 0.021

    def _nominal(self):
        raw = _base()
        del raw["rates"]
        raw["economic"] = {"mode": "nominal", "inflation_rate": self.PI}
        raw["condo"]["all_cash"] = True
        del raw["condo"]["down_payment"], raw["condo"]["mortgage_rate"], raw["condo"]["mortgage_term_years"]
        raw["rent"]["monthly_rent"] = 1_800
        raw["rent"]["invested_down_payment"] = 400_000
        return raw

    def test_each_edge_and_the_crossing_say_the_real_figure_once(self):
        from hde.rates import deflate
        out = solve_break_even(self._nominal(), "condo.value_growth_rate")
        assert out["real_equivalent_inflation"] == self.PI
        [be] = out["break_evens"]
        lo, hi = be["tie_band"]
        v = be["value"]
        assert be["sentence"] == (
            f"{be['cheaper_below']} is cheaper below {lo:.2%} ({deflate(lo, self.PI):.2%} real); "
            f"too close to call between {lo:.2%} and {hi:.2%} ({deflate(hi, self.PI):.2%} real); "
            f"{be['cheaper_above']} is cheaper above {hi:.2%} "
            f"(crossing {v:.2%}, {deflate(v, self.PI):.2%} real)")
        assert be["sentence"] in format_break_even(out)

    def test_real_mode_is_unchanged(self):
        out = solve_break_even(_base(), "condo.value_growth_rate", lo=-0.02, hi=0.05)
        assert out["real_equivalent_inflation"] is None
        for be in out["break_evens"]:
            assert "real" not in be["sentence"]

    def test_an_across_row_over_a_quoted_rate_labels_its_point(self):
        from hde.break_even import across_row_sentence, read_back_block
        raw = self._nominal()
        base = solve_break_even(raw, "rent.monthly_rent")
        across = solve_break_even_across(raw, "rent.monthly_rent", None, None,
                                         "condo.value_growth_rate", [0.0, 0.02])
        assert across["real_equivalent_inflation"] == self.PI
        text = across_row_sentence("rent.monthly_rent", "condo.value_growth_rate",
                                   across["rows"][0], BAND, pi=self.PI)
        assert text.startswith("condo.value_growth_rate=0.00% (-2.06% real): ")
        base["across"] = [across]
        assert any(line.startswith("break-even rent.monthly_rent at condo.value_growth_rate=0.00% (-2.06% real): ")
                   for line in read_back_block(base))
        assert any("at condo.value_growth_rate=2.00% (-0.10% real): " in line
                   for line in format_break_even(base).splitlines() + read_back_block(base))


def _with_income(raw=None):
    """`_base()` with an income block: rent $2,000/mo is 30.0% of $80,000, and
    the condo's ratio climbs with the price: 31.95% at $375,000, and 32.03%,
    past the 32% default, at $376,000 (2026-10-01)."""
    raw = _base() if raw is None else raw
    raw["income"] = {"annual_income": 80_000, "income_growth_rate": 0.0}
    return raw


def _affordability_at(raw, key, value):
    """The per-option affordability a single run at `value` prints, computed
    here without the break-even code, so a test can tell which point the
    solver priced."""
    from hde.sweep import affordability_of
    return affordability_of(compute_deterministic(load_config_dict(with_value(raw, key, value))))


class TestNoCrossingPricesAffordabilityAtBothSearchedEnds:
    """Board round 12 item 3 (2026-10-01, docs/specs/2026-10-01-threshold-seed-above-the-line.md
    §4): a break-even with no crossing printed no affordability at all, in the
    text or the JSON, while a sweep over the same range found the top of it
    past the household's threshold. The no-crossing line now carries the
    crossing branch's affordability figures at the two ends it searched.

    The bracket 250,000–390,000 on `_with_income()` has no crossing (condo is
    cheaper throughout). The seed, 400,000, lies outside it, and its condo
    ratio, 34.0%, differs from both ends: 21.9% at 250,000 and 33.2% at 390,000."""

    KEY = "condo.initial_value"
    LO, HI = 250_000.0, 390_000.0
    LINE = ("no crossing between 250,000 and 390,000: condo is cheaper at both ends — "
            "widen with --break-even condo.initial_value=250000:530000")
    BLOCK = [
        f"  {LINE}",
        "  affordability at both searched ends (highest cost/income ratio; years above the 32% threshold):",
        "    rent 30.0% (0 yr(s) over) at every quoted point",
        "    at the low end 250,000: condo 21.9% (0 yr(s) over)",
        "    at the high end 390,000: condo 33.2% (10 yr(s) over)",
    ]

    def _solve(self, raw=None):
        return solve_break_even(_with_income() if raw is None else raw, self.KEY, lo=self.LO, hi=self.HI)

    def test_the_text_block_prints_the_ratio_at_both_ends(self):
        out = self._solve()
        assert out["break_evens"] == []
        lines = format_break_even(out).splitlines()
        start = lines.index(self.BLOCK[0])
        assert lines[start:start + len(self.BLOCK)] == self.BLOCK

    def test_the_figures_are_the_searched_ends_and_not_the_seed(self):
        raw = _with_income()
        out = self._solve(raw)
        record = out["no_crossing"]["affordability"]
        lo, hi = _affordability_at(raw, self.KEY, self.LO), _affordability_at(raw, self.KEY, self.HI)
        seed = _affordability_at(raw, self.KEY, raw["condo"]["initial_value"])
        assert record == {"threshold": 0.32, "lo": lo, "hi": hi}
        assert seed["condo"] != lo["condo"] and seed["condo"] != hi["condo"]
        text = format_break_even(out)
        assert f"condo {seed['condo']['max_ratio']:.1%}" not in text
        assert f"at the low end 250,000: condo {lo['condo']['max_ratio']:.1%}" in text
        assert f"at the high end 390,000: condo {hi['condo']['max_ratio']:.1%}" in text

    def test_the_read_back_carries_both_ends_on_the_line_it_pastes(self):
        from hde.break_even import read_back_block
        header, line = read_back_block(self._solve())[:2]
        assert header == ("break-even condo.initial_value (bracket 250,000–390,000; band = 5% of the "
                          "cheaper option's PV; affordability = highest cost/income ratio; years above "
                          "the 32% threshold; rent 30.0% (0 yr(s) over) at every quoted point)")
        assert line == (f"break-even condo.initial_value: {self.LINE}; affordability at the low end "
                        f"250,000: condo 21.9% (0 yr(s) over) · at the high end 390,000: condo 33.2% "
                        f"(10 yr(s) over)")

    def test_an_across_row_with_no_crossing_carries_it_too(self):
        from hde.break_even import across_row_sentence, read_back_block
        raw = _with_income()
        out = self._solve(raw)
        out["across"] = [solve_break_even_across(raw, self.KEY, self.LO, self.HI,
                                                 "rent.monthly_rent", [1_500, 2_200])]
        crossed, flat = out["across"][0]["rows"]
        assert crossed["break_evens"] and not flat["break_evens"]
        at = with_value(raw, "rent.monthly_rent", 2_200)
        assert flat["no_crossing"]["affordability"] == {
            "threshold": 0.32, "lo": _affordability_at(at, self.KEY, self.LO),
            "hi": _affordability_at(at, self.KEY, self.HI)}
        row = ("rent.monthly_rent=2,200: " + self.LINE + "; affordability (highest cost/income ratio; "
               "years above the 32% threshold): rent 33.0% (10 yr(s) over) at every quoted point · "
               "at the low end 250,000: condo 21.9% (0 yr(s) over) · at the high end 390,000: "
               "condo 33.2% (10 yr(s) over)")
        assert across_row_sentence(self.KEY, "rent.monthly_rent", flat, BAND) == row
        assert f"    {row}" in format_break_even(out).splitlines()
        assert ("break-even condo.initial_value at rent.monthly_rent=2,200: " + self.LINE
                + "; affordability rent 33.0% (10 yr(s) over) at every quoted point · at the low end "
                "250,000: condo 21.9% (0 yr(s) over) · at the high end 390,000: condo 33.2% "
                "(10 yr(s) over)") in read_back_block(out)

    def test_the_at_floor_branch_prints_both_ends_it_priced(self):
        """`no crossing down to 0`: the fee of 0 is a point the loader accepts
        and the scan priced, so it is an end like any other."""
        raw = _with_income()
        raw["rent"]["monthly_rent"] = 1_200
        out = solve_break_even(raw, "condo.monthly_fee", lo=0.0, hi=200.0)
        assert out["no_crossing"]["at_floor"] is True
        assert out["no_crossing"]["affordability"]["lo"] == _affordability_at(raw, "condo.monthly_fee", 0.0)
        lines = format_break_even(out).splitlines()
        start = lines.index("  no crossing down to 0 on condo.monthly_fee: rent is cheaper throughout "
                            "that range — widen upward with --break-even condo.monthly_fee=0:400")
        assert lines[start + 1:start + 5] == [
            "  affordability at both searched ends (highest cost/income ratio; years above the 32% threshold):",
            "    rent 18.0% (0 yr(s) over) at every quoted point",
            "    at the low end 0: condo 29.5% (0 yr(s) over)",
            "    at the high end 200: condo 32.5% (10 yr(s) over)",
        ]

    def test_without_an_income_block_nothing_new_prints(self):
        from hde.break_even import across_row_sentence, read_back_block
        raw = _base()
        out = self._solve(raw)
        assert out["break_evens"] == [] and out["no_crossing"]["affordability"] is None
        out["across"] = [solve_break_even_across(raw, self.KEY, self.LO, self.HI,
                                                 "rent.monthly_rent", [2_200])]
        [row] = out["across"][0]["rows"]
        assert not row["break_evens"] and row["no_crossing"]["affordability"] is None
        assert "affordability" not in format_break_even(out)
        assert not any("affordability" in line for line in read_back_block(out))
        assert across_row_sentence(self.KEY, "rent.monthly_rent", row, BAND) == (
            "rent.monthly_rent=2,200: " + self.LINE)

    def test_the_cli_prints_and_serializes_it(self, tmp_path, monkeypatch, capsys):
        import json, sys
        import yaml
        from hde.cli import main as cli_main
        for raw, priced in ((_with_income(), True), (_base(), False)):
            cfg = tmp_path / "two.yaml"
            cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
            args = ["hde", str(cfg), "--no-monte-carlo", "--break-even", f"{self.KEY}=250000:390000"]
            monkeypatch.setattr(sys, "argv", args + ["--json"])
            assert cli_main() == 0
            record = json.loads(capsys.readouterr().out)["break_evens"][0]["no_crossing"]
            monkeypatch.setattr(sys, "argv", args)
            assert cli_main() == 0
            lines = capsys.readouterr().out.splitlines()
            start = lines.index(self.BLOCK[0])
            if priced:
                assert set(record["affordability"]) == {"threshold", "lo", "hi"}
                assert record["affordability"]["hi"]["condo"]["years_exceeding"] == list(range(1, 11))
                assert lines[start:start + len(self.BLOCK)] == self.BLOCK
                assert ("break-even condo.initial_value: " + self.LINE + "; affordability at the low end "
                        "250,000: condo 21.9% (0 yr(s) over) · at the high end 390,000: condo 33.2% "
                        "(10 yr(s) over)") in lines
            else:
                assert record["affordability"] is None
                assert not any("affordability at both searched ends" in line for line in lines)
                assert f"break-even condo.initial_value: {self.LINE}" in lines


def _montreal(**condo):
    """The shipped first-time buyer, Montréal, seeded at $380,000, a step above
    the $361,762 its cash covers at 20% down, with any `condo` key overridden."""
    import yaml
    from pathlib import Path
    doc = yaml.safe_load((Path(__file__).resolve().parents[1] / "examples"
                          / "first_time_buyer_montreal.yaml").read_text(encoding="utf-8"))
    doc["condo"].update({"initial_value": 380_000, **condo})
    return doc


def _priced_at(raw, key, value):
    """`_affordability_at` for a config with a `sources:` block: `load_at`
    lifts the declaration on the scanned key, as every scan path does."""
    from hde.sweep import affordability_of, load_at
    return affordability_of(compute_deterministic(load_at(raw, key, value)))


class TestTheNoCrossingGuardsPriceWhatTheSolverSearched:
    """Three guards a fresh verifier found unpinned on 2026-10-01: each one
    survived a mutant that drops or misplaces a figure the user reads. Every
    test reads the rendered lines, not only the record behind them."""

    KEY = "condo.initial_value"
    RENT = "    rent 23.4% (0 yr(s) over) at every quoted point"

    def test_a_refused_bracket_is_priced_at_the_ends_it_searched_not_the_ends_asked(self):
        """`=0:300000` refuses 0, 37,500 and 75,000 (the cash nets a down
        payment above the price), so the search runs from the refusal edge,
        75,450, to 300,000 (rev-r11 B1: it ran from the grid point 112,500).
        The asked low end of 0 is a price the loader refuses: priced there, the
        whole record would read as no income block and nothing would print."""
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=0.0, hi=300_000.0)
        assert out["break_evens"] == [] and out["refused"]["count"] == 3
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == (75_450.0, 300_000.0)
        assert record["affordability"] == {
            "threshold": 0.32, "lo": _priced_at(raw, self.KEY, 75_450.0),
            "hi": _priced_at(raw, self.KEY, 300_000.0)}
        lines = format_break_even(out).splitlines()
        start = lines.index("  no crossing between 75,450 and 300,000: condo is cheaper at both ends — "
                            "widen with --break-even condo.initial_value=75450:524550")
        assert lines[start - 1].endswith("; searched 75,450–300,000")
        assert lines[start + 1:start + 5] == [
            "  affordability at both searched ends (highest cost/income ratio; years above the 32% threshold):",
            self.RENT,
            "    at the low end 75,450: condo 8.3% (0 yr(s) over)",
            "    at the high end 300,000: condo 24.5% (0 yr(s) over)",
        ]

    def test_an_end_the_config_refuses_beyond_still_carries_both_ends(self):
        """`widen` is None when the gap narrows toward an end the config
        refuses beyond (the minimum down payment past 855,650 here, the edge
        itself since rev-r11 B1, not the last grid point, 725,000): the record
        still carries the affordability, on the base line and on an `across`
        row alike."""
        from hde.break_even import read_back_block
        refused_beyond = ("no crossing between 200,000 and 855,650: condo is cheaper at both ends — "
                          "the gap narrows toward the high end, which the config refuses beyond; "
                          "no wider bracket reaches a crossing")
        ends = ("at the low end 200,000: condo 17.3% (0 yr(s) over) · "
                "at the high end 855,650: condo 67.3% (10 yr(s) over)")
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=200_000.0, hi=1_600_000.0)
        out["across"] = [solve_break_even_across(raw, self.KEY, 200_000.0, 1_600_000.0,
                                                 "condo.value_growth_rate", [0.021, 0.051])]
        crossed, flat = out["across"][0]["rows"]
        assert crossed["break_evens"] and flat["no_crossing"]["widen"] is None
        hot = with_value(raw, "condo.value_growth_rate", 0.051)
        assert flat["no_crossing"]["affordability"] == {
            "threshold": 0.32, "lo": _priced_at(hot, self.KEY, 200_000.0),
            "hi": _priced_at(hot, self.KEY, 855_650.0)}
        row = next(line for line in format_break_even(out).splitlines()
                   if line.startswith("    condo.value_growth_rate=5.10% (2.94% real): "))
        assert refused_beyond in row and row.endswith(" · " + ends)
        assert (f"break-even condo.initial_value at condo.value_growth_rate=5.10% (2.94% real): "
                f"{refused_beyond}; affordability {ends}") in read_back_block(out)

        base = solve_break_even(hot, self.KEY, lo=200_000.0, hi=1_600_000.0)
        assert base["break_evens"] == [] and base["no_crossing"]["widen"] is None
        # the refused tail is named by its edge, the first price refused past
        # the search, not by a farther one
        assert "of the $855,651 price)" in base["refused"]["reason"], base["refused"]
        assert "$1,600,000" not in base["refused"]["reason"]
        lines = format_break_even(base).splitlines()
        start = lines.index(f"  {refused_beyond}")
        assert lines[start + 1:start + 5] == [
            "  affordability at both searched ends (highest cost/income ratio; years above the 32% threshold):",
            self.RENT,
            "    at the low end 200,000: condo 17.3% (0 yr(s) over)",
            "    at the high end 855,650: condo 67.3% (10 yr(s) over)",
        ]
        assert read_back_block(base)[1] == (
            f"break-even condo.initial_value: {refused_beyond}; affordability {ends}")

    def test_a_band_edge_outside_the_bracket_leaves_the_crossing_and_the_other_edge_priced(self):
        """The band's low edge, 452,037, lies below a bracket that starts at
        460,000, so it is None. The crossing and the high edge are still
        priced: one missing point does not withhold the two that exist. (The
        edge was 435,461 and the bracket 440,000 before Québec's first-time-buyer
        credit was counted.)"""
        from hde.break_even import read_back_block
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=460_000.0, hi=900_000.0)
        [be] = out["break_evens"]
        assert be["tie_band"][0] is None and be["tie_band"][1] is not None
        aff = be["affordability"]
        assert aff["tie_band"][0] is None
        assert aff["value"] == _priced_at(raw, self.KEY, be["value"])
        assert aff["tie_band"][1] == _priced_at(raw, self.KEY, be["tie_band"][1])
        lines = format_break_even(out).splitlines()
        start = lines.index("  affordability at the crossing and the band edges (highest cost/income "
                            "ratio; years above the 32% threshold):")
        assert lines[start + 1:start + 4] == [
            self.RENT,
            "    at the crossing 481,713: condo 38.7% (8 yr(s) over)",
            "    at the band's high edge 516,859: condo 41.3% (10 yr(s) over)",
        ]
        assert read_back_block(out)[1].endswith(
            "; affordability at the crossing 481,713: condo 38.7% (8 yr(s) over) · "
            "at the band's high edge 516,859: condo 41.3% (10 yr(s) over)")


class TestAnIntegerEndIsPricedAndLabelledAtTheWholeNumberTheSolverPriced:
    """ruling 2026-10-01 (F4): the solver prices an integer key at
    `int(round(v))`, so the grid point 3.75 of `mortgage_term_years=0:30` is a
    4-year term to the solver. The no-crossing record printed `3.75` and priced
    affordability at a 3.75-year term, 130.0%, a point no solve priced; at 4 the
    figure is 101.6%. The record now carries the whole number at both ends, and
    the sentence, the affordability lines and the JSON all name it. The refusal
    line's `searched` span and the widen hint are not the record's and do not
    move.

    rev-r11 B1: a refused low tail is now searched to its edge, the first
    whole number the config accepts, so `0:30` runs from 1, not from the grid
    point 3.75; a fractional end is witnessed where no refusal moves it."""

    KEY = "condo.mortgage_term_years"
    LINE = ("no crossing between 1 and 30: condo is cheaper at both ends — the gap narrows toward "
            "the low end, which the config refuses beyond; no wider bracket reaches a crossing")

    def test_a_refused_low_end_is_the_first_term_the_config_accepts(self):
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=0.0, hi=30.0)
        assert out["break_evens"] == [] and out["searched"] == [[1.0, 30.0]]
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == (1, 30)
        assert all(type(record[end]) is int for end in ("lo", "hi"))
        one = _priced_at(raw, self.KEY, 1)
        assert record["affordability"] == {"threshold": 0.32, "lo": one,
                                           "hi": _priced_at(raw, self.KEY, 30)}
        lines = format_break_even(out).splitlines()
        start = lines.index(f"  {self.LINE}")
        assert lines[start - 1].endswith("; searched 1.0–30.0")
        assert lines[start + 1:start + 5] == [
            "  affordability at both searched ends (highest cost/income ratio; years above the 32% threshold):",
            "    rent 23.4% (0 yr(s) over) at every quoted point",
            "    at the low end 1: condo 357.6% (1 yr(s) over)",
            "    at the high end 30: condo 29.0% (0 yr(s) over)",
        ]

    def test_a_fractional_low_end_is_the_term_the_solver_priced(self):
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=3.75, hi=30.0)
        assert out["searched"] == [[3.75, 30.0]]
        record = out["no_crossing"]
        assert record["lo"] == 4 and type(record["lo"]) is int
        four = _priced_at(raw, self.KEY, 4)
        assert four["condo"]["years_exceeding"] == [1, 2, 3, 4]
        assert four != _priced_at(raw, self.KEY, 3.75)
        assert record["affordability"]["lo"] == four
        assert "    at the low end 4: condo 101.6% (4 yr(s) over)" in format_break_even(out)

    @pytest.mark.parametrize("lo, hi, searched, ends", [
        (1.25, 10.0, [1.25, 10.0], (1, 10)),
        (0.0, 3.5, [1.0, 3.5], (1, 4)),
        (0.0, 2.5, [1.0, 2.5], (1, 2)),
        (2.5, 20.0, [2.5, 20.0], (2, 20)),
        (3.5, 28.0, [3.5, 28.0], (4, 28)),
    ], ids=["low-end-a-quarter", "high-end-odd-half", "high-end-even-half", "low-end-even-half",
            "low-end-odd-half"])
    def test_the_ends_are_rounded_by_the_solvers_own_rule(self, lo, hi, searched, ends):
        """The record's whole numbers are the solver's `int(round(v))`: the
        nearest whole number, and a half to the even one, at either end. The
        witnesses hold a point off a half and a half rounding up and down at each
        end (2.5 to 2 and 3.5 to 4, low and high), on the engine's own prices.
        That the record names what the solver priced across 193 brackets is
        `test_the_record_names_the_values_the_solver_priced`'s; a bracket split
        into runs, and a lone accepted point, are the ladder tests'.
        *Kills it:* rounding up, rounding inward, truncating, a half rounded up,
        down, away from the bracket or to the odd number."""
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=lo, hi=hi)
        assert out["break_evens"] == [] and out["searched"] == [searched]
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == ends
        assert record["affordability"]["lo"] == _priced_at(raw, self.KEY, ends[0])
        assert record["affordability"]["hi"] == _priced_at(raw, self.KEY, ends[1])
        text = format_break_even(out)
        assert f"  no crossing between {ends[0]} and {ends[1]}: condo is cheaper at both ends" in text
        assert f"    at the low end {ends[0]}: condo " in text
        assert f"    at the high end {ends[1]}: condo " in text

    @staticmethod
    def _brackets():
        """Ends off a half, at halves, near a half and at whole numbers, on
        both sides, with and without a refused low tail."""
        named = [(5.45, 30.0), (5.46, 30.0), (5.497, 30.0), (5.55, 30.0), (4.5, 30.0),
                 (0.0, 10.25), (0.0, 10.75), (0.0, 2.5), (0.0, 20.0), (0.0, 28.0),
                 (0.0, 3.5), (0.0, 10.0), (0.0, 30.0), (1.5, 9.5), (2.5, 6.5)]
        swept = [(round(0.13 * i, 2), round(0.13 * i + w, 2))
                 for i in range(60) for w in (2.5, 7.3, 10.75)]
        return list(dict.fromkeys(named + swept))

    def test_the_record_names_the_values_the_solver_priced(self):
        """The no-crossing record reads its ends from the solver's own memo of
        what it priced, so it cannot round them by a second rule. This test
        records every value the solver asks `totals_at` to price and the spy
        accepts, and checks that an integer key's ends are the lowest and
        highest of them on one accepted run, on 193
        brackets, each with the gap narrowing toward either end and either
        option cheaper. Any rounding at the record that differs from the
        solver's on one of them fails. A float key's ends stay the searched grid
        points.
        *Kills it:* the record rounding its ends by any rule other than the
        solver's."""
        from hde.break_even import solve_crossings
        # The gap condo minus rent, never crossing zero: narrowing toward the
        # low end or the high end, with either option cheaper.
        gaps = [lambda v: 100.0 + v, lambda v: 200.0 - v,
                lambda v: -(100.0 + v), lambda v: -(200.0 - v)]
        for is_int, gap, (lo, hi) in itertools.product((True, False), gaps, self._brackets()):
            asked = []

            def totals_at(v, asked=asked, gap=gap):
                if v < 1:
                    return None  # a term under a year is refused
                asked.append(v)
                return (gap(v), 0.0)

            out = solve_crossings(self.KEY, ("condo", "rent"), lo, hi, totals_at,
                                  is_int=is_int, refused=[])
            record = out["no_crossing"]
            if is_int:
                assert (record["lo"], record["hi"]) == (min(asked), max(asked)), (lo, hi)
                assert all(type(record[end]) is int for end in ("lo", "hi"))
            else:
                assert [record["lo"], record["hi"]] == [out["searched"][0][0],
                                                        out["searched"][-1][1]], (lo, hi)

    @staticmethod
    def _ladder():
        """The 380,000 fixture with a renewal ladder of four 5-year terms, which
        the loader refuses on an amortization that renews one to three times
        (more rates than renewals), so a term bracket splits into runs."""
        raw = _montreal()
        raw["condo"]["mortgage_renewal_years"] = 5
        raw["condo"]["mortgage_renewal_rates"] = [0.05] * 4
        return raw

    def test_a_bracket_split_into_runs_names_the_first_runs_low_and_the_last_runs_high(self):
        """`1:30` searches 1–5 and 21–30 (each run to its refusal edges since
        rev-r11 B1): the record's ends are the first run's low end and the
        last run's high end, as priced.
        *Kills it:* naming the first run's high end (5) or the last run's low
        end (23)."""
        raw = self._ladder()
        out = solve_break_even(raw, self.KEY, lo=1.0, hi=30.0)
        assert out["searched"] == [[1.0, 5.0], [21.0, 30.0]]
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == (1, 30)
        assert record["affordability"]["lo"] == _priced_at(raw, self.KEY, 1)
        assert record["affordability"]["hi"] == _priced_at(raw, self.KEY, 30)
        text = format_break_even(out)
        assert "  no crossing between 1 and 30: condo is cheaper at both ends" in text
        assert "    at the low end 1: condo 357.6% (1 yr(s) over)" in text
        assert "    at the high end 30: condo 29.0% (0 yr(s) over)" in text

    def test_a_lone_accepted_point_is_searched_to_its_edges(self):
        """`0:30` accepts the grid point 3.75 alone, between refused points;
        since rev-r11 B1 it is carried to its refusal edges, 1 and 5, as a run
        of its own, and the record names 1 and 30 (it named 22 and 30 when a
        lone point was dropped).
        *Kills it:* dropping a run of one grid point."""
        raw = self._ladder()
        out = solve_break_even(raw, self.KEY, lo=0.0, hi=30.0)
        assert out["searched"] == [[1.0, 5.0], [21.0, 30.0]]
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == (1, 30)
        assert "  no crossing between 1 and 30: condo is cheaper at both ends" in format_break_even(out)

    @pytest.mark.parametrize("rent, lo, hi, ends, widen, line", [
        (None, 5.45, 30.0, (5, 30), [2.0, 30.0],
         "condo is cheaper at both ends — widen with --break-even condo.mortgage_term_years=2:30"),
        (1_500, 1.0, 29.5, (1, 30), [1.0, 58.0],
         "rent is cheaper at both ends — widen with --break-even condo.mortgage_term_years=1:58"),
    ], ids=["narrows-toward-the-low-end", "narrows-toward-the-high-end"])
    def test_the_widen_hint_is_derived_from_the_grid_point_not_the_whole_number(
            self, rent, lo, hi, ends, widen, line):
        """At either end the hint widens from the grid point, not the whole
        number. On `5.45:30` the gap narrows toward the low end, and the hint
        goes one width down from 5.45, held at half of it (2.725), then floored
        to a whole number: `=2:30`. On `1:29.5` at a rent of $1,500 it narrows
        toward the high end, and the hint goes one width up from 29.5: `=1:58`.
        Rounded to 5 or 30 first, the open-end test no longer matches the
        bracket asked, and the line wrongly says the config refuses beyond.
        *Kills it:* rounding either end before `widen` is derived."""
        raw = _montreal()
        if rent is not None:
            raw["rent"]["monthly_rent"] = rent
        out = solve_break_even(raw, self.KEY, lo=lo, hi=hi)
        record = out["no_crossing"]
        assert (record["lo"], record["hi"]) == ends
        assert record["widen"] == widen
        assert (f"  no crossing between {ends[0]} and {ends[1]}: {line}") in format_break_even(out)

    def test_an_across_row_names_the_whole_numbers_and_keeps_its_widen_hint(self):
        from hde.break_even import read_back_block
        raw = _montreal()
        out = solve_break_even(raw, self.KEY, lo=0.0, hi=30.0)
        out["across"] = [solve_break_even_across(raw, self.KEY, 0.0, 30.0,
                                                 "rent.monthly_rent", [1_500, 1_850])]
        cheap = out["across"][0]["rows"][0]
        assert (cheap["no_crossing"]["lo"], cheap["no_crossing"]["hi"]) == (1, 30)
        assert ("break-even condo.mortgage_term_years at rent.monthly_rent=1,500: no crossing "
                "between 1 and 30: rent is cheaper at both ends — widen with --break-even "
                "condo.mortgage_term_years=1:59; affordability rent 18.9% (0 yr(s) over) at every "
                "quoted point · at the low end 1: condo 357.6% (1 yr(s) over) · at the high end 30: "
                "condo 29.0% (0 yr(s) over)") in read_back_block(out)


def _renewal_cfg(monthly_rent):
    """A house that renews from 3% to 5% after `mortgage_renewal_years`: the
    earlier the renewal, the dearer the house, so an integer threshold on that
    key has a tie band of whole years; 0 years is refused."""
    return {
        "years": 10, "discount_rate": 0.03, "province": "QC", "rates": "real",
        "house": {"initial_value": 600_000, "value_growth_rate": 0.0,
                  "cash_available": 130_000, "purchase_costs": 5_000,
                  "mortgage_rate": 0.03, "mortgage_term_years": 25,
                  "mortgage_rate_compounding": "effective_annual",
                  "mortgage_renewal_years": 5, "mortgage_renewal_rates": [0.05]},
        "rent": {"monthly_rent": monthly_rent, "rent_escalation_rate": 0.0,
                 "invested_down_payment": 125_000, "investment_return_rate": 0.03},
        "simulation": {"num_sims": 50, "random_seed": 42},
    }


def test_an_integer_lower_band_edge_on_a_refusal_is_named():
    """An integer key's lower band edge is probed across the two whole values
    below it (edge − 1, edge): at an edge of 1 year the value below, 0, is
    refused, so the band is bounded by the refusal, not by near-ties. Probing
    the edge against itself, or against the value above it, never sees that."""
    key = "house.mortgage_renewal_years"
    result = solve_break_even(_renewal_cfg(2_200), key, 0, 9)
    (entry,) = result["break_evens"]
    assert entry["tie_band"][0] == 1 and entry["value"] > 1
    assert ("the tie band's lower edge at 1 sits on the edge of what the config accepts: "
            "values just below it are refused") in result["note"], result.get("note")


def test_an_integer_lower_band_edge_clear_of_a_refusal_stays_quiet():
    """The same key with the band's lower edge at 3: both whole values across
    it are accepted and price the same mortgage, so no step is named."""
    result = solve_break_even(_renewal_cfg(2_100), "house.mortgage_renewal_years", 0, 9)
    (entry,) = result["break_evens"]
    assert entry["tie_band"][0] == 3
    assert "lower edge" not in (result.get("note") or ""), result.get("note")


def test_a_refused_value_below_an_integer_band_is_never_called_cheaper():
    """The band starts at 1 year and 0 is refused: no option is cheaper
    "up to 0", so that clause goes; the note states the refusal."""
    key = "house.mortgage_renewal_years"
    result = solve_break_even(_renewal_cfg(2_200), key, 0, 9)
    (entry,) = result["break_evens"]
    assert entry["tie_band"][0] == 1
    assert "cheaper up to" not in entry["sentence"], entry["sentence"]
    assert entry["sentence"].startswith(f"too close to call from {key}=1 to {key}=5; ")
    assert "values just below it are refused" in result["note"]


def test_an_accepted_value_below_an_integer_band_keeps_its_clause():
    key = "house.mortgage_renewal_years"
    (entry,) = solve_break_even(_renewal_cfg(2_100), key, 0, 9)["break_evens"]
    assert entry["sentence"].startswith(f"rent is cheaper up to {key}=2; "), entry["sentence"]


def _stepped_totals(refuse_from):
    """Synthetic integer totals: house 100 + 10·v against rent 155, so the
    crossing is 5.5 and the 5% band holds the whole values 4 to 7; the loader
    refuses every whole value from `refuse_from` up."""
    def totals_at(v):
        v = int(round(v))
        return None if v >= refuse_from else (100.0 + 10 * v, 155.0)
    return totals_at


@pytest.mark.parametrize("refuse_from, kept", [(8, False), (20, True)])
def test_a_refused_value_above_an_integer_band_is_never_called_cheaper(refuse_from, kept):
    from hde.break_even import solve_crossings
    key = "house.mortgage_term_years"
    (entry,) = solve_crossings(key, ("house", "rent"), 1, 9, _stepped_totals(refuse_from),
                               is_int=True, refused=[])["break_evens"]
    assert entry["tie_band"] == [4, 7]
    assert (f"; rent is cheaper from {key}=8 " in entry["sentence"]) is kept, entry["sentence"]
    assert entry["sentence"].startswith(f"house is cheaper up to {key}=3; too close to call from "
                                        f"{key}=4 to {key}=7")


@pytest.mark.parametrize("rent, lo, hi, sentence", [
    # rev-r3 D4: 0 is refused, the band runs from 1 to the bracket's end
    (2_200, 0, 4, "too close to call from {k}=1 to the bracket's high end "
                  "(house first cheaper at {k}=4)"),
    # the band starts at 3, not at 2 where rent is still cheaper
    (2_100, 0, 5, "rent is cheaper up to {k}=2; too close to call from {k}=3 to the bracket's "
                  "high end (house first cheaper at {k}=5)"),
    (2_100, 4, 9, "too close to call from the bracket's low end to {k}=6; house is cheaper "
                  "from {k}=7 (house first cheaper at {k}=5)"),
])
def test_an_integer_band_open_at_one_end_is_worded_by_its_own_edges(rent, lo, hi, sentence):
    """rev-r3 D4: with one band edge at the bracket's end, the band text used
    the whole values outside the band (edge − 1, edge + 1), so a refused 0 or
    a value where rent is still cheaper sat inside "too close to call"; and a
    side whose band reaches the bracket's end called an option cheaper beyond
    it, where nothing was searched."""
    key = "house.mortgage_renewal_years"
    (entry,) = solve_break_even(_renewal_cfg(rent), key, lo, hi)["break_evens"]
    assert entry["sentence"] == sentence.format(k=key)


@pytest.mark.parametrize("lo, hi, sentence", [
    (5, 9, "too close to call between the bracket's low end and 6; rent is cheaper above 6 "
           "(crossing 6)"),
    (1, 5.6, "house is cheaper below 5; too close to call between 5 and the bracket's high end "
             "(crossing 6)"),
])
def test_a_band_open_at_one_end_calls_nothing_cheaper_past_the_bracket(lo, hi, sentence):
    """The float sibling of D4: "cheaper below the bracket's low end" is a
    claim about values never searched."""
    from hde.break_even import solve_crossings
    (entry,) = solve_crossings("house.initial_value", ("house", "rent"), lo, hi,
                               lambda v: (100.0 + 10 * v, 155.0), is_int=False,
                               refused=[])["break_evens"]
    assert entry["sentence"] == sentence
