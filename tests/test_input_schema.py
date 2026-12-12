"""
The published input contract (src/hde/input_schema.py) must be TRUE, not just
complete (2026-09-01): every parser key carries a curated
note, every `required` flag survives a drop-one round trip against the parser,
`required_if` states the capital-structure rule, and the top level enumerates
every block the parser accepts.
"""

import copy
from pathlib import Path

import pytest
import yaml

from hde.config import ConfigValidationError, _SECTION_KEYS, _TOP_LEVEL_KEYS, load_config_dict
from hde.input_schema import _NOTES, input_schema

GOLDEN = str(Path(__file__).parent / "fixtures" / "scenario_prior_golden.json")
SCHEMA = input_schema()


class TestCompleteness:
    def test_every_parser_key_has_a_curated_note(self):
        for section, keys in _SECTION_KEYS.items():
            missing = sorted(set(keys) - set(_NOTES.get(section, {})))
            assert not missing, (section, missing)

    def test_no_note_is_a_placeholder(self):
        for section, block in SCHEMA.items():
            for key, entry in block.items():
                assert entry["note"].strip(), (section, key)
                assert not entry["note"].startswith("see "), (section, key, entry["note"])
                assert "docs/examples" not in entry["note"], (section, key)

    def test_no_stale_note_keys(self):
        for section, notes in _NOTES.items():
            if section == "top":
                continue
            stale = sorted(set(notes) - set(_SECTION_KEYS[section]))
            assert not stale, (section, stale)

    def test_top_level_enumerates_every_accepted_key(self):
        assert set(SCHEMA["top_level"]) == set(_TOP_LEVEL_KEYS)
        for block in ("condo", "house", "rent"):
            assert "at least ONE" in SCHEMA["top_level"][block]["note"]


# Every block present with ONLY its required keys; the capital-structure
# `required_if` satisfied by all_cash. If this parses, every optional key is
# truly optional; dropping any required key must then refuse.
KNOWN_GOOD = {
    "years": 10, "discount_rate": 0.03,
    # a province so the empty tax: block can resolve its marginal rate from income
    "province": "QC",
    "condo": {"initial_value": 300_000, "monthly_fee": 350, "all_cash": True},
    "house": {"initial_value": 400_000, "all_cash": True},
    "rent": {"monthly_rent": 1_500},
    "income": {"annual_income": 80_000},
    "economic": {},
    "simulation": {},
    "market_scenario": {"path": GOLDEN, "geography": "MTL_RMR"},
    "tax": {},
}
# The `renewal_rates` section's known-good config. KNOWN_GOOD's options are all
# cash, and a path file beside no financed option prices nothing, so the loader
# refuses it there (R15 of docs/specs/2026-10-01-renewal-rate-path-file.md, its
# case for no option on a mortgage);
# the opt-in fixture is a house on a mortgage with the section's one key.
ROOT = Path(__file__).resolve().parents[1]
RATE_PATHS_GOOD = yaml.safe_load(
    (ROOT / "tests" / "fixtures" / "renewal_rate_paths.yaml").read_text(encoding="utf-8"))
# A wait buys one owned block from a rent: block; beside KNOWN_GOOD's prior it is
# refused, so its known-good config is its own: an all-cash house in real mode,
# the pile already above the price.
SECTION_GOOD = {"renewal_rates": RATE_PATHS_GOOD,
                "wait": {"years": 10,
                         "house": {"initial_value": 400_000, "all_cash": True},
                         "rent": {"monthly_rent": 1_500, "invested_down_payment": 450_000},
                         "wait": {"years": 3}}}


def _known_good(section):
    return copy.deepcopy(SECTION_GOOD.get(section, KNOWN_GOOD))


REQUIRED = [
    (section, key)
    for section, block in SCHEMA.items() if section != "top_level"
    for key, entry in block.items() if entry["required"]
]
CONDITIONAL = [
    (section, key)
    for section, block in SCHEMA.items() if section != "top_level"
    for key, entry in block.items() if entry.get("required_if")
]


class TestRequiredFlagsAreTrue:
    def test_known_good_is_exactly_the_required_keys(self, monkeypatch):
        monkeypatch.chdir(ROOT)
        load_config_dict(KNOWN_GOOD)
        for section, block in SCHEMA.items():
            if section == "top_level":
                continue
            required = {k for k, e in block.items() if e["required"]}
            good = _known_good(section)
            load_config_dict(good)
            present = set(good[section])
            extra = present - required
            # the required_if choices: all_cash, and gross income over take-home
            assert extra <= {"all_cash", "annual_income"}, (section, extra)
            assert required <= present, (section, required - present)

    @pytest.mark.parametrize("section,key", REQUIRED)
    def test_dropping_a_required_key_refuses(self, section, key, monkeypatch):
        monkeypatch.chdir(ROOT)
        cfg = _known_good(section)
        load_config_dict(copy.deepcopy(cfg))
        cfg[section].pop(key)
        with pytest.raises(ConfigValidationError):
            load_config_dict(cfg)

    def test_capital_structure_is_conditional_not_required(self):
        # cash_available is the second way to satisfy the mortgage block (it
        # nets purchase_costs into the down payment), so it carries the same
        # conditional sentence rather than a bare note.
        capital = {"all_cash", "down_payment", "cash_available", "mortgage_rate", "mortgage_term_years"}
        # The renewal ladder is the third conditional class (slice 1,
        # 2026-09-21): each of the two keys requires the other, because a term
        # with no rate has nothing to renew at and no rate is anchored.
        renewal = {"mortgage_renewal_years", "mortgage_renewal_rates"}
        # The lease-reset channel is the fourth conditional class
        # (2026-09-21): a hazard with no market rent has nothing to reset to,
        # and a market rent with no hazard is a figure the engine would
        # silently ignore, so each key requires the other.
        reset = {"reset_hazard", "reset_to_monthly_rent",
                 "reset_market_escalation_rate", "move_out_year"}
        # tax.marginal_rate is the other conditional: typed, or resolved from
        # income + a QC/ON province — its sentence is its own (2026-09-05).
        # Rent now, buy later (2026-12-06): gross OR take-home income, and the
        # wait's option named when two owned blocks are present.
        either = {"annual_income", "option"}
        assert {k for _, k in CONDITIONAL} == (capital | renewal | reset | either
                                               | {"marginal_rate"})
        for section, key in CONDITIONAL:
            assert not SCHEMA[section][key]["required"], (section, key)
            if key in capital:
                assert "declare all_cash: true OR" in SCHEMA[section][key]["required_if"]
            elif key in renewal:
                assert "travel together" in SCHEMA[section][key]["required_if"]
                assert (renewal - {key}).pop() in SCHEMA[section][key]["required_if"]
            elif key in reset:
                # Each member names the pairing rule; the two that carry the
                # channel also name each other. `reset_market_escalation_rate`
                # is accepted only alongside reset_hazard but has a DEFAULT, so
                # it names the gate rather than a partner.
                # Since 2026-12-08 the move-out year steps to the same market
                # rent at a known year: each member names every key it is
                # paired with or refused beside.
                partners = {
                    "reset_hazard": ("reset_to_monthly_rent", "move_out_year"),
                    "reset_to_monthly_rent": ("reset_hazard", "move_out_year"),
                    "reset_market_escalation_rate": ("reset_hazard", "move_out_year"),
                    "move_out_year": ("reset_to_monthly_rent", "reset_hazard"),
                }
                for partner in partners[key]:
                    assert partner in SCHEMA[section][key]["required_if"], (key, partner)
                if key == "reset_hazard":
                    assert "both keys or neither" in SCHEMA[section][key]["required_if"]
            elif key == "annual_income":
                assert "annual_income OR monthly_take_home" in SCHEMA[section][key]["required_if"]
            elif key == "option":
                assert "both a condo and a house" in SCHEMA[section][key]["required_if"]
            else:
                assert "income.annual_income" in SCHEMA[section][key]["required_if"]

    def test_dropping_the_capital_structure_refuses_with_the_quoted_sentence(self):
        cfg = copy.deepcopy(KNOWN_GOOD)
        cfg["house"].pop("all_cash")
        with pytest.raises(ConfigValidationError, match="declare all_cash: true OR a mortgage block"):
            load_config_dict(cfg)

    def test_mortgage_block_satisfies_the_conditional(self):
        cfg = copy.deepcopy(KNOWN_GOOD)
        cfg["house"] = {"initial_value": 400_000, "down_payment": 80_000,
                        "mortgage_rate": 0.05, "mortgage_term_years": 25}
        load_config_dict(cfg)

    def test_omitting_an_optional_block_is_fine(self):
        cfg = {k: v for k, v in KNOWN_GOOD.items() if k not in ("condo", "income", "market_scenario", "tax")}
        load_config_dict(cfg)
