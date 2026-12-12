"""rev-r12's queue, each item witnessed on the rendered line.

- B1: moving FHSA money into an RRSP is tax-free; the tax falls on the RRSP
  withdrawal in retirement (the haircut prices that). No line says the move
  itself is taxed.
"""
from __future__ import annotations

import copy
import datetime
import json
from pathlib import Path

import yaml

from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _example(name):
    return yaml.safe_load((REPO / "examples" / name).read_text(encoding="utf-8"))


# --- B1: the FHSA move is tax-free ------------------------------------------

def test_no_line_says_the_move_into_an_rrsp_is_taxed():
    for name in ("living_with_family.yaml", "first_time_buyer_montreal.yaml"):
        doc = run_document(copy.deepcopy(_example(name)), today=TODAY, monte_carlo=False)
        text = json.dumps(doc, ensure_ascii=False)
        assert "FHSA" in text, name
        for claim in ("taxed when it moves", "rollover haircut", "the FHSA rollover:"):
            assert claim not in text, (name, claim)
        line = doc["ranking"].get("fhsa_line") if doc.get("ranking") else None
        if line is not None:
            assert "moves to an RRSP with no tax on the move, but you'd pay tax when you " \
                   "take it out in retirement" in line, line   # rev-r15 L3's plain words


# --- B2: the end of a search names the year and the cause at the edge -------

def _tight_cash_changes():
    doc = run_document(copy.deepcopy(_example("wait_then_buy_tight.yaml")), today=TODAY,
                       monte_carlo=False, break_evens=["house.cash_available"])
    return doc["break_evens"][0]["cheapest_changes"]


def test_the_cash_search_ends_where_saving_never_covers_the_purchase():
    """At $211,378 the wait buys in year 14, and a dollar more never covers
    the purchase by year 14: the wait's pile refusal, not a lender's cash
    rule. The end phrase read "where buying after year 7 needs more cash"
    (the plan named at the middle of the stretch; the refusal classed by a
    substring its own text happens to carry)."""
    changes = _tight_cash_changes()
    assert changes["searched"][1] == 211378.0
    assert changes["refused_cause"]["above"] == {"kind": "never_buys", "year": 14}
    assert changes["refused_cause"]["below"] == {"kind": "cash", "option": "house"}


def test_a_wrapped_refusal_is_classed_by_the_error_behind_it():
    """The loader re-raises an insurer's refusal as a ConfigValidationError,
    and the wait wraps its option's: the cause follows the chain to the
    typed error, and a wait's own loan names the wait."""
    from hde.break_even import refusal_cause
    from hde.config import ConfigValidationError
    from hde.mortgage_insurance import UninsurableError

    def wrapped(outer):
        try:
            try:
                raise UninsurableError("house: loan-to-value 96.00% exceeds …", "house")
            except UninsurableError as inner:
                raise ConfigValidationError(outer + "house: loan-to-value …") from inner
        except ConfigValidationError as e:
            return e

    assert refusal_cause(wrapped(""), "house: loan-to-value …") == \
        {"kind": "cash", "option": "house"}
    assert refusal_cause(wrapped("wait: "), "wait: house: loan-to-value …") == \
        {"kind": "cash", "option": "wait"}
    assert refusal_cause(ValueError("anything else")) is None


# --- S1: a loan-to-value a hair past the cap prints the decimals that show it --

def test_a_loan_to_value_a_hair_past_the_cap_prints_distinct_figures():
    """The edge search probes a hair past 95%, and the refusal read
    "95.00% exceeds the maximum insurable 95.00%": both figures now take the
    fewest decimals that separate them (the minimum down payment's rule)."""
    import pytest
    from hde.mortgage_insurance import UninsurableError, _rate_for, anchored_schedule
    schedule = anchored_schedule("QC")
    with pytest.raises(UninsurableError) as near:
        _rate_for(schedule, schedule.max_ltv + 2e-6, None, "house")
    assert "loan-to-value 95.0002% exceeds the maximum insurable 95.0000%" in str(near.value)
    with pytest.raises(UninsurableError) as far:
        _rate_for(schedule, 0.97, None, "house")
    assert "loan-to-value 97.00% exceeds the maximum insurable 95.00%" in str(far.value)


# --- S2: under a move-out year, the at-home keys say so ----------------------

def _at_home_changes(*keys, sweeps=None):
    doc = run_document(copy.deepcopy(_example("living_with_family.yaml")), today=TODAY,
                       monte_carlo=False, break_evens=list(keys), sweeps=sweeps or [])
    return doc


def test_the_at_home_words():
    from hde.sweep import _plain_key
    home = _example("living_with_family.yaml")
    flat = _example("wait_then_buy_tight.yaml")
    assert _plain_key("rent.monthly_rent", home) == "what you pay at home"
    assert _plain_key("rent.rent_escalation_rate", home) == "the yearly growth of what you pay at home"
    assert _plain_key("rent.monthly_rent", flat) == "the rent"   # " a month" rides the figure


def test_an_at_home_sweep_flip_says_at_home():
    from hde.sweep import _point_head
    home = _example("living_with_family.yaml")
    line = _point_head("rent.monthly_rent", 300, 900, home, "as_quoted")
    assert line.startswith("If you pay $900 a month at home rather than $300 "), line


# --- S4: every searchable key in plain words, every "assumed" with its figure --

def _searchable_keys():
    """Every numeric input a break-even takes: the keys the shipped examples
    give a number (their named cost lines and events aside), and every key
    with a default bracket or read as a whole number."""
    import glob
    import numbers

    from hde.break_even import _MONEY_KEYS, RATE_BRACKETS
    from hde.input_schema import input_schema
    from hde.sweep import INT_KEYS

    def leaves(node, path):
        for name, child in node.items():
            if isinstance(child, dict) and ("note" in child or "required" in child):
                yield ".".join(path + [name])
            if isinstance(child, dict):
                yield from leaves(child, path + [name])

    def numeric(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                yield from numeric(v, path + [str(k)])
        elif isinstance(node, numbers.Number) and not isinstance(node, bool):
            yield ".".join(path)

    keys = {k.replace("top_level.", "") for k in leaves(input_schema(), [])
            if k.rsplit(".", 1)[-1] in RATE_BRACKETS or k.rsplit(".", 1)[-1] in _MONEY_KEYS
            or k.replace("top_level.", "") in INT_KEYS}
    for path in sorted(glob.glob(str(REPO / "examples" / "*.yaml"))):
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        keys |= {k for k in numeric(raw, []) if k.split(".")[0] not in
                 ("sources", "market_scenario", "renewal_rates")
                 and "other_recurring_costs" not in k and ".events" not in k}
    return sorted(keys | {"tax.retirement_marginal_rate", "tax.marginal_rate"})


def test_no_searchable_key_reads_as_its_raw_leaf():
    """Each key's words come from a table, or the volatility rule: never the
    schema leaf with its underscores spaced ("the balance", "the tfsa",
    "the annual hazard")."""
    from hde.sweep import _LEAF_WORDS, _plain_key, key_words
    raw_words = []
    for key in _searchable_keys():
        leaf = key.rsplit(".", 1)[-1]
        explicit = (key_words(key) is not None or leaf in _LEAF_WORDS
                    or leaf.endswith("_vol"))
        if not explicit or "_" in _plain_key(key):
            raw_words.append((key, _plain_key(key)))
    assert raw_words == []


def test_the_reviewers_keys_read_as_asked():
    from hde.sweep import _plain_key
    assert _plain_key("tax.fhsa.balance") == "your FHSA balance"
    assert _plain_key("tax.renter_capital.tfsa") == "your TFSA savings"
    assert _plain_key("tax.fhsa.annual_contribution") == "your yearly FHSA contribution"
    # rev-r13 2: the unit rides the figures, not the words
    assert _plain_key("house.mortgage_term_years") == "the house's amortization"


def test_an_assumed_figure_always_says_its_figure():
    """A bare "(assumed)" names no figure: wait.buffer, the retirement rate
    and the FHSA contribution printed it. Every key the run itself carries
    says the run's value."""
    import re

    from hde.config import load_config_dict
    from hde.sweep import base_value, own_clause, rate_convention
    bare = []
    for name in ("living_with_family.yaml", "first_time_buyer_montreal.yaml",
                 "wait_then_buy_tight.yaml"):
        raw = _example(name)
        spec = load_config_dict(copy.deepcopy(raw))
        for key in _searchable_keys():
            node = spec
            for part in key.split("."):
                node = getattr(node, part, None)
            if base_value(raw, key) is not None or not isinstance(node, (int, float)):
                continue
            clause = own_clause(raw, key, None, rate_convention(raw))
            if not re.search(r"\d", clause):
                bare.append((name, key, clause))
    assert bare == []


def test_the_discount_rate_alias_inherits_the_run_s_rate():
    """In a nominal run the omitted discount rate is the anchor composed with
    inflation, 5.16%; the `simulation.discount_rate` alias said 3.00%."""
    from hde.sweep import own_clause, rate_convention
    raw = _example("living_with_family.yaml")
    for key in ("discount_rate", "simulation.discount_rate"):
        assert own_clause(raw, key, None, rate_convention(raw)) == "assumed 5.16%", key


def test_the_reviewers_assumed_figures():
    from hde.sweep import own_clause, rate_convention
    raw = _example("living_with_family.yaml")
    said = {k: own_clause(raw, k, None, rate_convention(raw)) for k in (
        "wait.buffer", "tax.retirement_marginal_rate", "tax.fhsa.annual_contribution",
        "condo.down_payment", "condo.financed_purchase_costs")}
    assert said == {"wait.buffer": "assumed $0",
                    "tax.retirement_marginal_rate": "assumed 36.12%, your current rate",
                    "tax.fhsa.annual_contribution": "assumed $0",
                    "condo.down_payment": "$26,615, from the cash available",
                    "condo.financed_purchase_costs": "assumed $0"}


# --- LOW: the squeeze line with money short ----------------------------------

def _squeeze(take_home):
    raw = _example("living_with_family.yaml")
    raw["wait"]["years"] = 3
    raw["condo"].update(monthly_fee=350, mortgage_renewal_years=5,
                        mortgage_renewal_rates=raw["condo"]["mortgage_rate"],
                        value_growth_rate=raw["economic"]["inflation_rate"])
    raw["sources"].update({k: "assistant" for k in ("condo.mortgage_renewal_rates", "condo.mortgage_renewal_years",
                                                    "condo.value_growth_rate")})  # judge11 C3: a typed figure is listed
    raw["income"]["monthly_take_home"] = take_home
    doc = run_document(raw, today=TODAY, monte_carlo=False)
    left = doc["series"]["money_left"]
    after = round(left["wait"][2] - left["of_which_saving"][2])
    return doc["ranking"]["squeeze_line"], after, round(left["buy_now"][2])


def test_a_squeeze_below_zero_says_how_much_short():
    """It read "-$480 a month left after saving $1,500, less than the -$342
    buying now leaves"."""
    line, after, now = _squeeze(2_600)
    assert after < 0 and now < 0
    assert line == (f"While saving, year 3 is the tightest: you'd be ${-after:,} a month short "
                    f"after saving $1,500, against ${-now:,} short buying now that year."), line


def test_a_squeeze_short_beside_money_left_buying_now():
    line, after, now = _squeeze(2_950)
    assert after < 0 <= now
    assert line == (f"While saving, year 3 is the tightest: you'd be ${-after:,} a month short "
                    f"after saving $1,500, while buying now leaves ${now:,} that year."), line


def test_a_squeeze_above_zero_keeps_its_words():
    line, after, now = _squeeze(3_200)
    assert line == (f"While saving, year 3 is the tightest: ${after:,} a month left after saving "
                    f"$1,500, less than the ${now:,} buying now leaves that year."), line


# --- rev-r13 2 and 5: a key's words, its verb and the unit on its figures ----

def test_the_amortization_carries_years_on_its_figures():
    """It read "If the house's amortization, in years is above 28"."""
    from hde.sweep import _plain_key, own_clause, rate_convention
    raw = _example("wait_then_buy_tight.yaml")
    assert _plain_key("house.mortgage_term_years") == "the house's amortization"
    assert own_clause(raw, "house.mortgage_term_years", 25, rate_convention(raw)).endswith(
        " 25 years")


def test_every_key_s_words_carry_no_unit_or_clause_of_their_own():
    """The words are a noun; a unit goes on the figures (rev-r13 2's scan):
    no comma, no "a month", no trailing "in years" in the words."""
    from hde.sweep import _plain_key
    for key in _searchable_keys():
        words = _plain_key(key)
        assert "," not in words and not words.endswith((" a month", " a year")), (key, words)


# --- rev-r13 5: a degenerate span, and a search a refusal ends -------------

def test_a_span_two_dollars_wide_is_searched_as_pinned():
    """rent.invested_down_payment is pinned by the renter's accounts to
    $70,000; the search spans $69,999 to $70,001."""
    doc = run_document(copy.deepcopy(_example("wait_then_buy_tight.yaml")), today=TODAY,
                       monte_carlo=False, break_evens=["rent.invested_down_payment"])
    changes = doc["break_evens"][0]["cheapest_changes"]
    assert changes["searched"] == [69999.0, 70001.0]


def test_a_search_a_refusal_ends_carries_its_cause():
    doc = run_document(copy.deepcopy(_example("living_with_family.yaml")), today=TODAY,
                       monte_carlo=False, break_evens=["condo.purchase_costs"])
    changes = doc["break_evens"][0]["cheapest_changes"]
    assert changes["refused_cause"] == {"below": None, "above": {"kind": "cash", "option": "condo"}}
