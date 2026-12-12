"""The engine-assembled READ-BACK block, and the two warning gaps beside it.

Eight reviewed answers in two days each dropped a line the engine had printed —
a `[warning]`, the `assistant-typed:` line, the decisiveness rule. The remedy is
mechanical: the engine assembles the lines an honest answer must carry, in one
order, as one block, so carrying them is a copy rather than a checklist.
"""

import sys

import pytest

from hde.break_even import prior_band_note, solve_break_even, solve_break_even_across
from hde.cli import main as cli_main
from hde.config import all_warnings, affordability_warnings, coherence_warnings, load_config_dict
from hde.deterministic import compute_deterministic
from hde.market_scenario import load_scenario_prior
from hde.models import Verdict, compute_verdict
from hde.reporting import format_text_report
from hde.serialization import READ_BACK_HEADER, format_assumptions, read_back_lines
from hde.sweep import flip_lines, run_sweep

PRIOR_PATH = "tests/fixtures/scenario_prior_golden.json"


def _rich(**over):
    """A run that carries every read-back class at once: warnings (an insured
    mortgage under the 20% line), a `sources:` block, an income block, and two
    priced options so a threshold and a sweep both run."""
    cfg = {
        "years": 10,
        "discount_rate": 0.03,
        "rates": "real",
        "province": "QC",
        "house": {
            "initial_value": 500_000, "value_growth_rate": 0.0,
            "down_payment": 75_000, "mortgage_rate": 0.04, "mortgage_term_years": 25,
            "mortgage_insurance": "auto", "purchase_costs": 6_000,
            "other_recurring_costs": [
                {"name": "property_tax", "annual_amount": 3_400, "escalation_rate": 0.0}],
        },
        "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                 "invested_down_payment": 75_000, "investment_return_rate": 0.03},
        "income": {"annual_income": 70_000},
        "simulation": {"num_sims": 200, "random_seed": 42, "investment_return_vol": 0.10},
        "sources": {"years": "user", "rent.monthly_rent": "user",
                    "house.initial_value": "assistant",
                    # rev-r16 B2, rev-r17 S2: every figure that prints a row,
                    # or would once listed, is listed
                    **{k: "assistant" for k in (
                        "income.annual_income", "house.mortgage_rate",
                        "house.value_growth_rate", "rent.rent_escalation_rate",
                        "house.other_recurring_costs", "house.purchase_costs",
                        "discount_rate", "house.down_payment", "house.mortgage_term_years",
                        "rent.invested_down_payment", "rent.investment_return_rate")}},
    }
    cfg.update(over)
    return cfg


def _listed():
    """`_rich` with every figure the answer's table shows listed (judge11 C3:
    a block naming the person's figures and the assistant's lists them all)."""
    return _rich(sources={**_rich()["sources"], **{k: "assistant" for k in (
        "income.annual_income", "house.mortgage_rate", "house.value_growth_rate",
        "rent.rent_escalation_rate", "house.other_recurring_costs", "house.purchase_costs")}})


def _yaml(tmp_path, cfg) -> str:
    import yaml

    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return str(path)


def _assembled(cfg, *, break_even=None, sweep=None):
    """The read-back for one config, assembled the way the CLI assembles it."""
    spec = load_config_dict(cfg)
    det = compute_deterministic(spec)
    warnings = all_warnings(spec) + affordability_warnings(det)
    verdict = compute_verdict(det, None, years=spec.simulation.years,
                              discount_rate=spec.simulation.discount_rate)
    break_evens = [solve_break_even(cfg, break_even)] if break_even else []
    sweeps = [run_sweep(cfg, *sweep, monte_carlo=False)] if sweep else []
    # Beside --sweep the CLI re-solves the threshold at every sweep point of a
    # DIFFERENT key; the read-back has to carry those re-solutions too.
    if break_evens and sweeps and sweep[0] != break_even:
        break_evens[0]["across"] = [
            solve_break_even_across(cfg, break_even, None, None, sweep[0], sweeps[0]["values"])
        ]
    return read_back_lines(spec, warnings=warnings, verdict=verdict, det=det,
                           break_evens=break_evens, sweeps=sweeps), warnings


class TestReadBackContent:
    def test_every_class_appears_once_in_the_stated_order(self):
        lines, warnings = _assembled(
            _rich(), break_even="rent.monthly_rent", sweep=("years", [5, 10]))
        assert lines[:len(warnings)] == [f"[warning] {w}" for w in warnings]
        assert warnings, "the fixture is meant to carry warnings"

        def index_of(*prefixes: str) -> int:
            return next(i for i, line in enumerate(lines) if line.startswith(prefixes))

        order = [
            index_of("assistant-typed:"),
            index_of("unattributed:"),
            index_of("defaults applied:"),
            index_of("decisiveness:"),
            index_of("house financing:"),
            index_of("Year-1 cash"),
            index_of("house other costs:"),
            index_of("Affordability (threshold:"),
            index_of("break-even rent.monthly_rent:"),
            index_of("break-even rent.monthly_rent at years="),
            index_of("flip years:", "no flip along years:"),
        ]
        assert order == sorted(order), lines
        assert order[0] >= len(warnings)

    def test_user_stated_line_never_rides_the_read_back(self):
        lines, _ = _assembled(_rich())
        assert not any(line.startswith("user-stated:") for line in lines)
        assert any(line.startswith("assistant-typed:") for line in lines)

    def test_without_a_sources_block_the_read_back_says_so(self):
        cfg = _rich()
        cfg.pop("sources")
        lines, _ = _assembled(cfg)
        assert any(line.startswith("sources: none declared") for line in lines)
        assert not any(line.startswith(("assistant-typed:", "unattributed:")) for line in lines)

    def test_affordability_line_names_the_ratio_and_the_breach_years(self):
        """One fact once: an option's breach is stated by its `[warning]`; the
        section keeps its header (the threshold and the caps) and the
        max-ratio line of every option NO warning names — never both."""
        lines, warnings = _assembled(_rich())
        block = [line for line in lines
                 if line.startswith(("Affordability", "House: max", "Rent: max"))]
        assert block and block[0].startswith("Affordability (threshold:")
        assert "CMHC caps GDS at 39%, TDS at 44%" in block[0]
        warned = {w.split()[1] for w in warnings if w.startswith("affordability: ")
                  and "exceeds" in w}
        for option, label in (("rent", "Rent: max"), ("house", "House: max")):
            stated = any(line.startswith(label) for line in block)
            assert stated != (option in warned), (option, block, warnings)

    def test_an_option_without_a_breach_keeps_its_max_ratio_line(self):
        cfg = _rich(income={"annual_income": 90_000})
        lines, warnings = _assembled(cfg)
        assert not any(w.startswith("affordability: rent") for w in warnings)
        assert any(line.startswith("Rent: max ratio") for line in lines)
        # the warning itself is untouched
        assert any(l.startswith("[warning] affordability: house") for l in lines)

    def test_break_even_carries_the_sentence_and_the_note(self):
        cfg = _rich()
        cfg["house"]["initial_value"] = 500_000
        lines, _ = _assembled(cfg, break_even="house.initial_value")
        assert any("too close to call between" in line for line in lines)
        # the price-scan coherence note (dollar-stated tax + purchase costs)
        assert any("held fixed in dollars while the price moves" in line for line in lines)

    def test_sweep_flip_lines_ride_the_block(self):
        lines, _ = _assembled(_rich(), sweep=("years", [5, 10]))
        assert any(line.startswith(("flip years:", "no flip along years:")) for line in lines)


class TestOneFactOnce:
    """B4 (2026-09-04): a sweep + break-even read-back said the band rule per
    sentence, the refused clause per row, the renter's price-invariant ratio
    per quoted point, the base threshold twice, and the cliff in two
    sentences. Nothing that is a distinct fact, warning or source line is
    dropped; each is said once."""

    def _lines(self, cfg=None, **kw):
        lines, _ = _assembled(cfg or _rich(), break_even="house.initial_value",
                              sweep=("years", [5, 10]), **kw)
        return lines

    def test_the_band_rule_is_in_the_header_once(self):
        lines = self._lines()
        band = [l for l in lines if "band = 5% of the cheaper option's PV" in l]
        assert len(band) == 1 and band[0].startswith("break-even house.initial_value (")

    def test_the_across_row_at_the_base_says_so_instead_of_repeating(self):
        lines = self._lines()
        assert "break-even house.initial_value at years=10: (= base)" in lines
        base = next(l for l in lines if l.startswith("break-even house.initial_value: "))
        assert "too close to call" in base and "at the crossing" in base

    def test_the_refused_clause_is_said_once(self):
        lines = self._lines()
        refused = [l for l in lines if "config refuses" in l]
        assert len(refused) == 1, refused
        assert refused[0].startswith("break-even house.initial_value (")

    def test_the_renters_ratio_is_said_once_per_line(self):
        """The renter's ratio does not move with the price: within one solve
        it is the same at the crossing and both edges, so each threshold line
        says it once, `at every quoted point`; the sub-header moved to the
        block header."""
        lines = self._lines()
        header = next(l for l in lines if l.startswith("break-even house.initial_value ("))
        assert "affordability = highest cost/income ratio; years above the 32% threshold" in header
        quoted = [l for l in lines if l.startswith("break-even house.initial_value")
                  and "affordability rent" in l]
        assert len(quoted) == 2, lines  # the base line and the years=5 row
        for line in quoted:
            assert line.count("rent 34.3%") == 1, line
            assert "at every quoted point" in line
            assert "highest cost/income ratio" not in line

    def test_the_sweep_lines_ride_the_block_between_the_thresholds_and_the_flips(self):
        lines = self._lines()
        header = next(i for i, l in enumerate(lines) if l.startswith("sweep years (2 points"))
        points = [i for i, l in enumerate(lines) if l.startswith("years=")]
        flip = next(i for i, l in enumerate(lines) if l.startswith("no flip along years"))
        note = next(i for i, l in enumerate(lines) if l.startswith("break-even house.initial_value note:"))
        assert note < header < points[0] < points[-1] < flip

    def test_no_warning_or_source_line_is_dropped(self):
        lines, warnings = _assembled(_rich(), break_even="house.initial_value",
                                     sweep=("years", [5, 10]))
        assert lines[:len(warnings)] == [f"[warning] {w}" for w in warnings]
        assert any(l.startswith("assistant-typed:") for l in lines)
        assert any(l.startswith("unattributed:") for l in lines)


class TestTheThreeLinesTheAnswerDropped:
    """Round-9 review of a real answer: the block named neither of the two
    largest engine-set numbers, said nothing about year-1 cash, and carried the
    base threshold sentence alone beside a sweep — so the answer reduced a
    years bracket to "near $300k"."""

    def test_the_defaults_line_names_the_engine_set_numbers_with_their_citations(self):
        cfg = _rich()
        cfg.pop("discount_rate")  # the engine's own 3% real default applies
        cfg["sources"].pop("discount_rate")
        lines, _ = _assembled(cfg)
        line = next(l for l in lines if l.startswith("defaults applied:"))
        # the echo's OWN line, verbatim — one builder, not a second formatter
        assert line in format_assumptions(load_config_dict(cfg))
        assert "simulation.discount_rate=3.0%" in line
        assert "house.selling_cost_rate=5.0% [WOWA 2026]" in line

    def test_year_1_cash_rides_the_block_in_dollars_per_month(self):
        lines, _ = _assembled(_rich())
        assert "Year-1 cash (undiscounted; PV totals above credit equity at sale)" in lines
        house = next(l for l in lines if l.startswith("House: $"))
        assert "/yr (" in house and "/mo)" in house
        assert "principal repaid" in house and "unrecoverable" in house
        assert any(l.startswith("Rent: $") for l in lines)

    def test_the_cash_lines_are_the_reports_own_lines(self):
        """One builder: the text report prints these lines indented under the
        same header, so the two surfaces cannot drift."""
        cfg = _rich()
        spec = load_config_dict(cfg)
        det = compute_deterministic(spec)
        report = format_text_report(det, None, spec.simulation, spec.economic, spec)
        lines, _ = _assembled(cfg)
        cash = [l for l in lines if l.startswith(("Year-1 cash", "House: $", "Rent: $"))]
        assert len(cash) == 3
        assert cash[0] in report
        for line in cash[1:]:
            assert f"  {line}" in report

    def test_the_across_re_solutions_ride_the_block_one_line_each(self):
        lines, _ = _assembled(_rich(), break_even="rent.monthly_rent",
                              sweep=("years", [5, 10]))
        across = [l for l in lines if l.startswith("break-even rent.monthly_rent at years=")]
        assert len(across) == 2, lines
        assert across[0].startswith("break-even rent.monthly_rent at years=5: ")
        assert "cheaper" in across[0]
        # the row at the base config says so instead of repeating the base line
        assert across[1] == "break-even rent.monthly_rent at years=10: (= base)"

    def test_an_across_line_carries_the_affordability_it_implies(self):
        """A reviewed answer called a price a "safe-buy ceiling" while the
        across row it came from sat above the 39% GDS cap."""
        lines, _ = _assembled(_rich(), break_even="house.initial_value",
                              sweep=("years", [5, 10]))
        across = [l for l in lines if l.startswith("break-even house.initial_value at years=")
                  and not l.endswith("(= base)")]
        assert across
        header = next(l for l in lines if l.startswith("break-even house.initial_value ("))
        assert "affordability = highest cost/income ratio" in header
        assert all("; affordability " in line for line in across), across
        assert all("at the crossing" in line and "at the band's high edge" in line
                   for line in across)
        assert all("yr(s) over" in line for line in across)

    def test_the_purchase_costs_line_rides_the_block(self):
        cfg = _rich()
        cfg["house"]["land_transfer_tax"] = "auto"
        lines, _ = _assembled(cfg)
        line = next(l for l in lines if l.startswith("house purchase costs:"))
        assert line in format_assumptions(load_config_dict(cfg))
        assert "transfer tax" in line or "welcome tax" in line
        # it sits with the financing line it reconciles against
        assert lines.index(line) > next(
            i for i, l in enumerate(lines) if l.startswith("house financing:"))


class TestReadBackCli:
    def test_text_block_is_headed_and_last(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, _rich())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--sweep", "years=5,10",
                                          "--break-even", "rent.monthly_rent"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        head = "READ-BACK — carry these lines into any answer, verbatim:"
        assert head in out
        block = out.split(head, 1)[1].strip().splitlines()
        assert block and block[0].startswith("[warning] ")
        # nothing else follows the block
        assert out.rstrip().endswith(block[-1])
        # and the report itself still printed
        assert "Assumptions" in out.split(head, 1)[0]

    def test_read_back_flag_prints_only_the_block(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, _rich())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--read-back"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        assert out.startswith("READ-BACK — carry these lines into any answer, verbatim:")
        assert "Assumptions" not in out and "total PV" not in out
        assert "[warning] " in out

    def test_the_block_is_byte_identical_with_and_without_the_flag(
            self, tmp_path, monkeypatch, capsys):
        """`--read-back` is the same block the run already prints — an answer
        assembled from either surface says the same thing."""
        config = _yaml(tmp_path, _rich())
        argv = ["hde", config, "--no-monte-carlo", "--sweep", "years=5,10",
                "--break-even", "rent.monthly_rent"]
        monkeypatch.setattr(sys, "argv", argv)
        assert cli_main() == 0
        tail = capsys.readouterr().out.split(READ_BACK_HEADER, 1)[1]
        monkeypatch.setattr(sys, "argv", argv + ["--read-back"])
        assert cli_main() == 0
        alone = capsys.readouterr().out.split(READ_BACK_HEADER, 1)[1]
        assert tail.strip("\n") == alone.strip("\n")

    def test_read_back_flag_keeps_the_runs_exit_code(self, tmp_path, monkeypatch, capsys):
        cfg = _rich()
        cfg["house"]["value_growth_rat"] = 0.02  # typo → the loader refuses
        config = _yaml(tmp_path, cfg)
        monkeypatch.setattr(sys, "argv", ["hde", config, "--read-back"])
        assert cli_main() == 1
        assert "READ-BACK" not in capsys.readouterr().out

    def test_json_carries_read_back_and_stdout_stays_one_document(
            self, tmp_path, monkeypatch, capsys):
        import json

        config = _yaml(tmp_path, _listed())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--json",
                                          "--break-even", "rent.monthly_rent"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        doc = json.loads(out)  # the document ALONE — no text block appended
        read_back = doc["assumptions"]["read_back"]
        assert isinstance(read_back, list) and read_back
        assert read_back[0].startswith("[warning] ")
        assert any(line.startswith("decisiveness:") for line in read_back)
        assert any("too close to call between" in line for line in read_back)


class TestShortReadBack:
    """The gist shape (2026-09-05): a user who asked for the gist gets the
    header, every `[warning]`, the source lines and the `decisiveness:` line,
    closed by ONE engine line counting what the full block adds. Every other
    shape keeps the full block, byte for byte. Since 2026-09-08 the short block
    alone also carries a `you said:` line (the user's own figures) and a one-line
    `tax:` summary between the source lines and `decisiveness:` — two facts the
    served answers lost from the prose in two consecutive rounds."""

    # The lines the short block carries that the full block does not (by design).
    SHORT_ONLY = ("you said:",)

    def _both(self):
        spec = load_config_dict(_rich())
        det = compute_deterministic(spec)
        warnings = all_warnings(spec) + affordability_warnings(det)
        verdict = compute_verdict(det, None, years=spec.simulation.years,
                                  discount_rate=spec.simulation.discount_rate)
        cfg = _rich()
        break_evens = [solve_break_even(cfg, "rent.monthly_rent")]
        sweeps = [run_sweep(cfg, "years", [5, 10], monte_carlo=False)]
        kw = dict(warnings=warnings, verdict=verdict, det=det,
                  break_evens=break_evens, sweeps=sweeps)
        return read_back_lines(spec, **kw), read_back_lines(spec, short=True, **kw)

    @staticmethod
    def _is_ordered_subsequence(part, whole):
        it = iter(whole)
        return all(any(line == candidate for candidate in it) for line in part)

    def test_short_block_is_a_subsequence_of_the_full_block_plus_its_own_lines_and_closing_line(self):
        full, short = self._both()
        closing = short[-1]
        body = short[:-1]
        assert closing.startswith("full read-back: ")
        assert closing.endswith("— rerun with --read-back full")
        shared = [line for line in body if not line.startswith(self.SHORT_ONLY)]
        assert self._is_ordered_subsequence(shared, full)
        assert len(shared) < len(body) < len(full)  # the rich config has user-stated keys
        # the count is the number of lines the full block has beyond the short
        # body, and the sections named are the ones this run actually holds
        # beyond the short lines
        omitted = len(full) - len(body)
        assert closing.startswith(f"full read-back: {omitted} more lines (")
        named = closing.split("(", 1)[1].split(")", 1)[0]
        for section in ("defaults applied", "financing", "affordability", "thresholds", "sweeps"):
            assert section in named, section
        assert "mode" not in named.split(", ")  # a real-mode run has no mode: line

    def test_every_warning_source_and_decisiveness_line_of_the_full_block_is_in_the_short_one(self):
        full, short = self._both()
        kept = [line for line in full
                if line.startswith(("[warning] ", "assistant-typed:", "unattributed:",
                                    "anchor-sourced:", "swept:", "sources: none declared",
                                    "decisiveness:"))]
        assert kept, "the rich config carries every class"
        assert [line for line in short[:-1] if not line.startswith(self.SHORT_ONLY)] == kept
        assert any(line.startswith("[warning] ") for line in short)
        assert any(line.startswith("decisiveness:") for line in short)
        # and nothing from the omitted sections leaked in
        assert not any(line.startswith(("defaults applied:", "house financing:",
                                        "Affordability", "break-even", "sweep "))
                       for line in short)

    def test_read_back_full_is_byte_identical_to_the_bare_flag(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, _rich())
        argv = ["hde", config, "--no-monte-carlo", "--sweep", "years=5,10",
                "--break-even", "rent.monthly_rent"]
        monkeypatch.setattr(sys, "argv", argv + ["--read-back"])
        assert cli_main() == 0
        bare = capsys.readouterr().out
        monkeypatch.setattr(sys, "argv", argv + ["--read-back", "full"])
        assert cli_main() == 0
        assert capsys.readouterr().out == bare
        # the bare flag still prints the whole block, nothing shorter
        assert "full read-back:" not in bare and "break-even rent.monthly_rent" in bare

    def test_read_back_short_prints_only_the_short_block(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, _rich())
        argv = ["hde", config, "--no-monte-carlo", "--sweep", "years=5,10",
                "--break-even", "rent.monthly_rent"]
        monkeypatch.setattr(sys, "argv", argv + ["--read-back", "full"])
        assert cli_main() == 0
        full = capsys.readouterr().out.rstrip("\n").splitlines()
        monkeypatch.setattr(sys, "argv", argv + ["--read-back", "short"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        short = out.rstrip("\n").splitlines()
        assert short[0] == READ_BACK_HEADER == full[0]
        assert "Assumptions" not in out and "total PV" not in out
        assert short[-1].startswith(f"full read-back: {len(full) - len(short) + 1} more lines (")
        assert self._is_ordered_subsequence(
            [l for l in short[:-1] if not l.startswith(self.SHORT_ONLY)], full)
        assert [l for l in full if l.startswith("[warning] ")] == \
            [l for l in short if l.startswith("[warning] ")]

    def test_json_carries_read_back_short_beside_read_back(self, tmp_path, monkeypatch, capsys):
        import json

        config = _yaml(tmp_path, _listed())
        argv = ["hde", config, "--no-monte-carlo", "--break-even", "rent.monthly_rent"]
        monkeypatch.setattr(sys, "argv", argv + ["--json"])
        assert cli_main() == 0
        doc = json.loads(capsys.readouterr().out)
        assert "read_back" in doc["assumptions"] and "read_back_short" in doc["assumptions"]
        short = doc["assumptions"]["read_back_short"]
        assert short[-1].startswith("full read-back: ")
        assert self._is_ordered_subsequence(
            [l for l in short[:-1] if not l.startswith(self.SHORT_ONLY)],
            doc["assumptions"]["read_back"])
        # the user's own figures ride the short block alone — the full block
        # never carried them, by design
        assert any(l.startswith("you said:") for l in short)
        assert not any(l.startswith("you said:") for l in doc["assumptions"]["read_back"])
        monkeypatch.setattr(sys, "argv", argv + ["--read-back", "short"])
        assert cli_main() == 0
        assert capsys.readouterr().out.rstrip("\n").splitlines()[1:] == short

    def test_the_short_block_says_what_the_user_said_after_the_source_lines(self):
        """Two rounds of served answers lost the user's own figures from the
        prose. The full block never carried the `user-stated:` line by design
        (they are the user's numbers, not the engine's); the gist shape now
        echoes them once, in the config's own units, right after the source
        lines and before the decisiveness rule."""
        full, short = self._both()
        you_said = [line for line in short if line.startswith("you said:")]
        assert you_said == ["you said: years=10, rent.monthly_rent=$2,000/mo"]
        at = short.index(you_said[0])
        last_source = max(i for i, line in enumerate(short)
                          if line.startswith(("assistant-typed:", "unattributed:", "anchor-sourced:")))
        decisiveness = next(i for i, line in enumerate(short) if line.startswith("decisiveness:"))
        assert last_source < at < decisiveness
        assert not any(line.startswith(("you said:", "user-stated:")) for line in full)

    def test_no_you_said_line_without_a_user_key_or_without_a_sources_block(self):
        cfg = _rich(sources={"years": "assistant", "rent.monthly_rent": "assistant"})
        spec = load_config_dict(cfg)
        assert not any(line.startswith("you said:") for line in read_back_lines(spec, short=True))
        cfg = _rich()
        cfg.pop("sources")
        spec = load_config_dict(cfg)
        short = read_back_lines(spec, short=True)
        assert not any(line.startswith("you said:") for line in short)
        assert any(line.startswith("sources: none declared") for line in short)

    def test_the_bare_run_still_prints_the_full_block_last(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, _rich())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--no-monte-carlo"])
        assert cli_main() == 0
        tail = capsys.readouterr().out.split(READ_BACK_HEADER, 1)[1]
        assert "house financing:" in tail and "full read-back:" not in tail


class TestOneSidedUncertaintyIsSymmetric:
    """Round-8 review: the one-sided warnings fired only when the RENTER was the
    point mass. A single-path owned side against a stochastic renter measured
    the renter's dispersion alone and said nothing."""

    def _cfg(self, **over):
        cfg = {
            "years": 10, "discount_rate": 0.03,
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 100, "random_seed": 42, "investment_return_vol": 0.10},
        }
        cfg.update(over)
        return cfg

    def test_renter_only_dispersion_warns_and_names_the_renter(self):
        warns = coherence_warnings(load_config_dict(self._cfg()))
        one_sided = [w for w in warns if w.startswith("one-sided uncertainty")]
        assert one_sided, warns
        assert "renter" in one_sided[0]
        assert "OVERconfident" in one_sided[0]
        assert "simulation.investment_return_vol" in one_sided[0]

    def test_owned_side_dispersion_alone_warns_the_other_way(self):
        cfg = self._cfg(simulation={"num_sims": 100, "random_seed": 42,
                                    "house_maintenance_vol": 0.20})
        cfg["house"]["annual_maintenance_rate"] = 0.01
        one_sided = [w for w in coherence_warnings(load_config_dict(cfg))
                     if w.startswith("one-sided uncertainty")]
        assert one_sided
        assert "house_maintenance_vol" in one_sided[0] and "OVERconfident" in one_sided[0]

    def test_both_sides_stochastic_is_quiet(self):
        cfg = self._cfg()
        cfg["house"]["price_shock"] = {"annual_hazard": 0.02}
        assert not [w for w in coherence_warnings(load_config_dict(cfg))
                    if w.startswith("one-sided uncertainty")]

    def test_a_specific_warning_is_not_repeated_by_the_general_one(self):
        """`asymmetric tails` and the prior warning each carry their own fix;
        the symmetric check stands down where one of them already fired, so the
        same diagnosis is never printed twice."""
        cfg = self._cfg(simulation={"num_sims": 100, "random_seed": 42})
        cfg["house"]["price_shock"] = {"annual_hazard": 0.02}
        warns = coherence_warnings(load_config_dict(cfg))
        family = [w for w in warns
                  if w.startswith(("asymmetric tails", "one-sided uncertainty"))]
        assert len(family) == 1 and family[0].startswith("asymmetric tails"), family

    def test_neither_side_stochastic_is_quiet(self):
        cfg = self._cfg(simulation={"num_sims": 100, "random_seed": 42})
        assert not [w for w in coherence_warnings(load_config_dict(cfg))
                    if w.startswith("one-sided uncertainty")]


class TestPriorWithoutMonteCarlo:
    """A config carrying a `market_scenario` prior run with `--no-monte-carlo`
    shows the deterministic line alone: the prior's drift enters the Monte
    Carlo only, so the run says so rather than let the prior's presence in the
    echo read as its presence in the numbers (2026-09-04)."""

    LINE = ("market_scenario prior acts only in Monte Carlo — this run shows the "
            "deterministic line alone (the prior's drift is not in it)")

    def _raw(self, prior=True):
        raw = {
            "years": 10, "discount_rate": 0.03,
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        if prior:
            raw["market_scenario"] = {"path": PRIOR_PATH, "geography": "MTL_RMR"}
        return raw

    def test_it_warns_on_stderr_and_reaches_the_read_back(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, self._raw())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--no-monte-carlo", "--read-back"])
        assert cli_main() == 0
        captured = capsys.readouterr()
        assert f"[warning] {self.LINE}" in captured.err.splitlines()
        assert f"[warning] {self.LINE}" in captured.out.splitlines()

    def test_it_rides_json_warnings_beside_a_sweep(self, tmp_path, monkeypatch, capsys):
        import json

        config = _yaml(tmp_path, self._raw())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--no-monte-carlo", "--json",
                                          "--sweep", "years=5,10"])
        assert cli_main() == 0
        doc = json.loads(capsys.readouterr().out)
        assert doc["warnings"].count(self.LINE) == 1

    def test_a_monte_carlo_run_is_quiet(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, self._raw())
        monkeypatch.setattr(sys, "argv", ["hde", config, "--json"])
        assert cli_main() == 0
        assert self.LINE not in capsys.readouterr().err

    def test_without_a_prior_it_is_quiet(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, self._raw(prior=False))
        monkeypatch.setattr(sys, "argv", ["hde", config, "--no-monte-carlo"])
        assert cli_main() == 0
        assert self.LINE not in capsys.readouterr().err


class TestPriorAgainstTheTieBand:
    """`--break-even <owned>.value_growth_rate` on a config with a prior: three
    reviewed answers assembled this comparison by hand."""

    def _entry(self, band):
        return {"value": 0.0123, "tie_band": list(band),
                "cheaper_below": "rent", "cheaper_above": "house"}

    def test_inside_the_band_says_the_prior_does_not_settle_it(self):
        note = prior_band_note("house.value_growth_rate", {2030: 0.0136}, None,
                               [self._entry((0.0097, 0.0149))])
        assert "+1.36%/yr (2030 band)" in note
        assert "INSIDE the tie band 0.97%–1.49%" in note
        assert "does not settle it" in note

    def test_below_the_band_points_at_the_cheaper_below_option(self):
        note = prior_band_note("house.value_growth_rate", {2030: 0.0026}, None,
                               [self._entry((0.0097, 0.0149))])
        assert "BELOW the tie band" in note and "rent" in note

    def test_above_the_band_points_at_the_cheaper_above_option(self):
        note = prior_band_note("house.value_growth_rate", {2030: 0.02}, None,
                               [self._entry((0.0097, 0.0149))])
        assert "ABOVE the tie band" in note and "house" in note

    def test_bands_on_the_same_side_collapse_to_one_sentence(self):
        note = prior_band_note("house.value_growth_rate",
                               {2030: 0.0026, 2035: 0.0025, 2040: 0.0009}, None,
                               [self._entry((0.0097, 0.0149))])
        assert note.count("BELOW the tie band") == 1
        assert "+0.09%…+0.26%/yr (2030, 2035, 2040 bands)" in note

    def test_bands_on_different_sides_get_their_own_sentence(self):
        note = prior_band_note("house.value_growth_rate", {2030: 0.02, 2035: 0.0026}, None,
                               [self._entry((0.0097, 0.0149))])
        assert "ABOVE the tie band" in note and "BELOW the tie band" in note
        assert "(2030 band)" in note and "(2035 band)" in note

    def test_an_edge_outside_the_bracket_is_said_not_guessed(self):
        note = prior_band_note("house.value_growth_rate", {2030: 0.02}, None,
                               [self._entry((0.0097, None))])
        assert "outside the searched bracket" in note

    def test_the_note_reaches_a_real_break_even_run(self):
        raw = {
            "years": 10, "discount_rate": 0.03,
            "market_scenario": {"path": PRIOR_PATH, "geography": "MTL_RMR"},
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        prior = load_scenario_prior(PRIOR_PATH, "MTL_RMR")
        result = solve_break_even(raw, "house.value_growth_rate", prior=prior)
        assert "tie band" in result["note"]
        # a 10-year run touches three bands, all on the same side of the band:
        # one sentence, not three
        assert "(2030, 2035, 2040 bands)" in result["note"]
        # and the drift is described as what the Monte Carlo does with it
        assert "added to value_growth_rate" in result["note"]


class TestMortgageInsuranceCliff:
    """A reviewed answer read a $651,163 'crossing' as a cost crossing; it was
    the 20%-down line — the premium switching on, not costs meeting."""

    def _cfg(self, monthly_rent=2_300):
        return {
            "years": 10, "discount_rate": 0.03, "province": "QC", "rates": "real",
            "house": {"initial_value": 600_000, "value_growth_rate": 0.0,
                      "cash_available": 130_000, "purchase_costs": 5_000,
                      "mortgage_rate": 0.04, "mortgage_term_years": 25,
                      "mortgage_rate_compounding": "effective_annual",  # the cliff figures use 4% as the effective rate
                      "mortgage_insurance": "auto"},
            "rent": {"monthly_rent": monthly_rent, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 125_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }

    def test_a_crossing_on_the_cliff_is_named_as_one(self):
        result = solve_break_even(self._cfg(), "house.initial_value")
        crossing = result["break_evens"][0]["value"]
        assert crossing == pytest.approx(625_000, abs=50)
        assert "mortgage-insurance cliff" in result["note"]
        assert "not a smooth cost crossing" in result["note"]

    def test_an_insured_mortgage_on_both_sides_is_not_a_step(self):
        """The loan-to-value moves with every price, so a regime comparison that
        read it would report a step at every crossing — a false claim of exactly
        the kind this note exists to prevent. Only the TIER counts."""
        raw = {
            "years": 10, "discount_rate": 0.03, "province": "QC", "rates": "real",
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0,
                      "down_payment": 75_000, "mortgage_rate": 0.04,
                      "mortgage_term_years": 25, "mortgage_insurance": "auto",
                      "purchase_costs": 6_000},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 75_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        note = solve_break_even(raw, "house.initial_value").get("note") or ""
        assert "the crossing at" not in note and "cliff" not in note
        # …while a REAL tier step inside the band is still named: with $75,000
        # down the 85% line is exactly $500,000, and the band spans it.
        assert "tier change for house (2.80% → 3.10% of the loan) lies inside the tie band, at 500,000" in note

    def test_a_band_edge_on_the_cliff_is_named_as_one(self):
        """Round-9 review: the crossing was smooth but the tie band's UPPER
        edge landed exactly on the 20%-down line — the house PV jumped across
        it, so "band = 5% of the cheaper option's PV" was false at that edge
        and nothing fired. Both edges are probed, and the note says which."""
        result = solve_break_even(self._cfg(monthly_rent=2_200), "house.initial_value")
        entry = result["break_evens"][0]
        assert entry["value"] == pytest.approx(622_820, abs=2_000)
        assert entry["tie_band"][1] == pytest.approx(625_000, abs=1)
        note = result["note"]
        assert "tie band's upper edge at 625,000" in note, note
        assert "mortgage-insurance cliff" in note
        assert "not a range of near-ties" in note

    def test_a_band_edge_clear_of_the_line_stays_quiet(self):
        result = solve_break_even(self._cfg(monthly_rent=2_050), "house.initial_value")
        assert "cliff" not in (result.get("note") or "")

    def test_a_tier_change_inside_the_band_is_reported(self):
        """The crossing and both edges are smooth, but the 85%-LTV tier change
        (2.80% → 3.10%) lies between them: the gap steps inside the band, and
        nothing said so (2026-09-04)."""
        result = solve_break_even(self._cfg(monthly_rent=3_100), "house.initial_value")
        entry = result["break_evens"][0]
        lo, hi = entry["tie_band"]
        assert lo < 821_601 < hi and abs(entry["value"] - 821_601) > 1_000
        note = result["note"]
        assert "lies inside the tie band, at 821," in note, note
        assert "tier change for house (2.80% → 3.10% of the loan)" in note
        assert "cliff" not in note

    def test_an_interior_step_is_not_reported_twice_when_it_is_the_crossing(self):
        note = solve_break_even(self._cfg(), "house.initial_value")["note"]
        assert note.count("625,000") == 1 and "inside the tie band" not in note

    def test_a_smooth_crossing_carries_no_cliff_note(self):
        raw = {
            "years": 10, "discount_rate": 0.03,
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        result = solve_break_even(raw, "rent.monthly_rent")
        assert "cliff" not in (result.get("note") or "")


class TestSweepCarriesTheMonteCarloMajority:
    """A row's `best` is the DETERMINISTIC winner, so a row can read best=rent
    / prob_best=0.34 while the Monte Carlo majority favours house — a
    `disagreement` row since 2026-09-04. The majority fields are the verdict's
    own, so the row's `state` and its `mc_best` cannot disagree."""

    def _raw(self):
        return {
            "years": 10, "discount_rate": 0.03,
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True,
                      "price_shock": {"annual_hazard": 0.05, "severity_mean": 0.2,
                                      "severity_vol": 0.1}},
            "rent": {"monthly_rent": 2_100, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 400, "random_seed": 42, "investment_return_vol": 0.10},
        }

    def test_rows_carry_the_monte_carlo_majority_and_its_probability(self):
        result = run_sweep(self._raw(), "years", [5, 10])
        for row in result["rows"]:
            assert row["mc_best"] in ("condo", "house", "rent")
            assert 0.0 <= row["mc_prob_best"] <= 1.0
            assert row["mc_prob_best"] >= (row["prob_best"] or 0.0)

    def test_majority_flips_are_tracked_and_only_shown_when_they_differ(self):
        rows = [
            {"value": 5, "best": "rent", "mc_mean_best": "rent", "mc_best": "rent"},
            {"value": 10, "best": "rent", "mc_mean_best": "house", "mc_best": "house"},
        ]
        result = {"key": "years", "rows": rows, "flips": [],
                  "mc_mean_flips": [{"from_value": 5, "from_best": "rent",
                                     "to_value": 10, "to_best": "house"}],
                  "mc_majority_flips": [{"from_value": 5, "from_best": "rent",
                                         "to_value": 10, "to_best": "house"}]}
        lines = flip_lines(result)
        assert any(line.startswith("no flip along years:") for line in lines)
        assert any(line.startswith("mean flip years:") for line in lines)
        assert any(line.startswith("majority flip years:") for line in lines)
        # identical to the deterministic flips → nothing new to say
        same = dict(result, flips=result["mc_majority_flips"])
        assert not any(line.startswith("majority flip years:") for line in flip_lines(same))


class TestTheModeLineRidesTheReadBackInNominalMode:
    """A `discount_rate` typed under `rates: real` is a REAL opportunity cost,
    composed with inflation_rate in nominal mode like every other real rate
    (2026-09-04; the as-quoted default reads a typed rate as the figure quoted
    and is pinned in test_rates.py, 2026-09-05). The figure in use is then an
    engine composition of the user's number, and the block must show both: the
    `mode:` line names the typed real rate, the composed nominal rate and the
    inflation between them."""

    def _cfg(self, discount_rate=None, mode="nominal"):
        cfg = {
            "years": 10,
            "rates": "real",
            "economic": {"mode": mode, "inflation_rate": 0.021},
            "house": {"initial_value": 500_000, "value_growth_rate": 0.01,
                      "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.01,
                     "invested_down_payment": 500_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        if discount_rate is not None:
            cfg["discount_rate"] = discount_rate
        return cfg

    def _block(self, cfg):
        spec = load_config_dict(cfg)
        return read_back_lines(spec, warnings=coherence_warnings(spec))

    def test_a_typed_rate_shows_both_figures(self):
        lines = self._block(self._cfg(0.035))
        mode = [l for l in lines if l.startswith("mode:")]
        assert mode == [
            "mode: nominal terms · discount_rate 3.5% real → 5.7% nominal (incl. 2.1% inflation) "
            "(growth, escalation, investment-return and discount-rate inputs are REAL and "
            "composed with inflation_rate; mortgage_rate is used as entered)"]
        # it follows the engine's own numbers — the `defaults applied:` line and
        # the `rates:` line (the convention the typed rates were read under)
        defaults = next(i for i, l in enumerate(lines) if l.startswith("defaults applied:"))
        assert lines[defaults + 1].startswith("rates: real (declared)")
        assert lines[defaults + 2] == mode[0]

    def test_the_composed_default_shows_both_too(self):
        lines = self._block(self._cfg())
        assert any(l.startswith("mode: nominal terms · discount_rate 3.0% real default → 5.2% nominal")
                   for l in lines), lines

    def test_no_warning_names_a_typed_rate(self):
        """The retired tripwire: a typed rate can no longer discount nominal
        flows at a real rate, so nothing is left to warn about."""
        assert not [w for w in coherence_warnings(load_config_dict(self._cfg(0.03)))
                    if "discount_rate" in w]

    def test_real_mode_carries_no_mode_line(self):
        """In real mode the figure is the user's own or the `defaults applied:`
        line's — the block already has it."""
        assert not [l for l in self._block(self._cfg(0.03, mode="real")) if l.startswith("mode:")]

    def test_it_reaches_the_cli(self, tmp_path, monkeypatch, capsys):
        config = _yaml(tmp_path, self._cfg(0.035))
        monkeypatch.setattr(sys, "argv", ["hde", config, "--no-monte-carlo", "--read-back"])
        assert cli_main() == 0
        out = capsys.readouterr().out
        assert any(line.startswith("mode: nominal terms · discount_rate 3.5% real → 5.7% nominal")
                   for line in out.splitlines()), out



class TestNextStepUnderAPrior:
    """A coin flip under a demographic prior has one answer that resolves it:
    `--break-even <owned>.value_growth_rate`, whose note places the prior's
    drift against the tie band. One round ran it; the next shipped the coin
    flip without it — so the block says what to run."""

    LINE = ("next: not decisive under the prior — run --break-even "
            "house.value_growth_rate to see where the prior's drift sits "
            "against the tie band")

    def _raw(self, prior=True):
        raw = {
            "years": 10, "discount_rate": 0.03,
            "house": {"initial_value": 500_000, "value_growth_rate": 0.0, "all_cash": True},
            "rent": {"monthly_rent": 2_000, "rent_escalation_rate": 0.0,
                     "invested_down_payment": 120_000, "investment_return_rate": 0.03},
            "simulation": {"num_sims": 50, "random_seed": 42},
        }
        if prior:
            raw["market_scenario"] = {"path": PRIOR_PATH, "geography": "MTL_RMR"}
        return raw

    def _verdict(self, *, rule="mc_floor", decisive=False):
        return Verdict(best="rent", runner_up="house", margin_pv=1_000.0,
                       margin_frac=0.002, monthly_equivalent=8.0, prob_best=0.42,
                       decisive=decisive, state="option" if decisive else "tie", rule=rule,
                       reason="P(rent cheapest) = 42% < 65% floor [hde verdict rule]",
                       mc_best="rent", mc_prob_best=0.42)

    def _lines(self, *, prior=True, verdict_kw=None, break_evens=()):
        raw = self._raw(prior)
        spec = load_config_dict(raw)
        det = compute_deterministic(spec)
        loaded = load_scenario_prior(PRIOR_PATH, "MTL_RMR") if prior else None
        return read_back_lines(spec, verdict=self._verdict(**(verdict_kw or {})),
                               det=det, prior=loaded, break_evens=break_evens)

    def test_a_coin_flip_under_the_prior_names_the_run_that_resolves_it(self):
        lines = self._lines()
        assert [l for l in lines if l.startswith("next:")] == [self.LINE]
        assert lines[-1] == self.LINE  # last: it is what to do after reading

    def test_a_decisive_verdict_says_nothing(self):
        assert not [l for l in self._lines(verdict_kw={"decisive": True})
                    if l.startswith("next:")]

    def test_without_a_prior_it_says_nothing(self):
        assert not [l for l in self._lines(prior=False) if l.startswith("next:")]

    def test_the_deterministic_rule_says_nothing(self):
        """`--no-monte-carlo` falls back to the margin band; there is no Monte
        Carlo verdict to resolve."""
        assert not [l for l in self._lines(verdict_kw={"rule": "margin_band"})
                    if l.startswith("next:")]

    def test_the_run_that_is_that_break_even_says_nothing(self):
        prior = load_scenario_prior(PRIOR_PATH, "MTL_RMR")
        solved = solve_break_even(self._raw(), "house.value_growth_rate", prior=prior)
        assert not [l for l in self._lines(break_evens=[solved]) if l.startswith("next:")]
