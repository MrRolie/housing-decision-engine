"""FHSA contributions during a wait (judge round 6, item 6b, ruled 2026-12-08:
option ii, stated only). With a wait, tax.fhsa.annual_contribution is the
amount put in each wait year, capped by the FHSA's room as the buy-now
saving years are; each year's deduction refund (the contribution times the
marginal rate) joins the pile that year. Nothing is invented: with no
contribution stated the wait prices none and the read-back says how to.
Keep renting is counted with the same contributions and refunds (item 3,
2026-12-08), its FHSA haircut at the retirement rate at the horizon; the
read-back says what the wait keeps: the tax-free withdrawal for the home."""

from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest
import yaml

from hde.run import run_pipeline

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)


def _home(**fhsa):
    raw = yaml.safe_load((REPO / "examples/living_with_family.yaml").read_text(encoding="utf-8"))
    raw["tax"]["fhsa"].update(fhsa)
    for key in fhsa:
        raw.setdefault("sources", {})[f"tax.fhsa.{key}"] = "user"
    return raw


def _run(raw):
    return run_pipeline(copy.deepcopy(raw), today=TODAY, monte_carlo=False)


def _line(run):
    return next(l for l in run.read_back if l.startswith("wait FHSA:"))


def test_unstated_prices_nothing_and_says_how_to():
    run = _run(_home())
    assert _line(run) == ("wait FHSA: state tax.fhsa.annual_contribution to price the refunds "
                          "on what you'd put in an FHSA while waiting")


def test_a_stated_contribution_refunds_each_wait_year_into_the_pile():
    base, paid = _run(_home()), _run(_home(annual_contribution=8_000))
    rate = paid.spec.tax.marginal_rate
    b, p = base.det.wait_central.record, paid.det.wait_central.record
    assert b.purchase_year == p.purchase_year == 2
    assert p.build[1].pile - b.build[1].pile == pytest.approx(rate * 8_000)
    # year 2: year 1's refund grown a year, plus year 2's
    assert 2 * rate * 8_000 < p.build[2].pile - b.build[2].pile < 2.1 * rate * 8_000
    assert paid.det.wait_central.result.total_pv < base.det.wait_central.result.total_pv
    # buying now and renting are untouched: the contributions are the wait's
    for name in ("condo", "rent"):
        assert getattr(paid.det, name).total_pv == getattr(base.det, name).total_pv


def test_the_room_caps_it():
    """$36,000 already in: $4,000 of lifetime room is left, then none."""
    base = _run(_home(balance=36_000))
    paid = _run(_home(balance=36_000, annual_contribution=8_000))
    rate = paid.spec.tax.marginal_rate
    b, p = base.det.wait_central.record, paid.det.wait_central.record
    assert p.build[1].pile - b.build[1].pile == pytest.approx(rate * 4_000)
    line = _line(paid)
    # rev-r7 L3: per year, not "$8,000 a year", and the room named as the cause
    assert line.startswith("wait FHSA: $4,000, $0 into the FHSA in years 1–2, $4,000 in all; "
                           "the FHSA's room allows $4,000 of the $16,000 you stated ($8,000 a "
                           f"year), refunds ${rate * 4_000:,.0f} at the {rate:.1%} marginal rate")


def _savings_short(**fhsa):
    """All the renter's capital taxable and $200 a month saved: the sheltered
    pile the contribution moves out of holds less than $8,000 a year."""
    raw = _home(**fhsa)
    raw["tax"]["renter_capital"] = {"taxable": 19_000}
    raw["sources"]["tax.renter_capital.taxable"] = raw["sources"].pop("tax.renter_capital.tfsa")
    raw["wait"]["monthly_saving"] = 200
    return raw


def test_a_refund_is_paid_only_on_what_goes_in():
    """rev-r7 S1: the contribution moves out of the sheltered pile, so it
    cannot exceed it; the refund was paid on the full $8,000 stated while
    $2,400 went in. The taxable account is not drawn on."""
    base = _run(_savings_short())
    paid = _run(_savings_short(annual_contribution=8_000))
    rate = paid.spec.tax.marginal_rate
    b, p = base.det.wait_central.record, paid.det.wait_central.record
    assert p.fhsa_puts[0] == pytest.approx(200 * 12)
    assert p.build[1].pile - b.build[1].pile == pytest.approx(rate * 200 * 12)


def test_the_read_back_says_when_less_than_stated_fits():
    paid = _run(_savings_short(annual_contribution=8_000))
    rate = paid.spec.tax.marginal_rate
    record = paid.det.wait_central.record
    puts = record.fhsa_puts
    assert len(puts) == record.purchase_year and all(p < 8_000 for p in puts)
    total = sum(puts)
    amounts = ", ".join(f"${p:,.0f}" for p in puts)
    assert _line(paid).startswith(
        f"wait FHSA: {amounts} into the FHSA in years 1–{len(puts)}, ${total:,.0f} in all; "
        f"only ${total:,.0f} of the ${8_000 * len(puts):,.0f} you stated ($8,000 a year) "
        f"fits from your TFSA savings (the engine does not move money from a taxable "
        f"account into the FHSA), refunds ${rate * total:,.0f} at the {rate:.1%} "
        f"marginal rate")


def test_the_read_back_names_the_refunds_and_what_the_wait_keeps():
    paid = _run(_home(annual_contribution=8_000))
    rate = paid.spec.tax.marginal_rate
    line = _line(paid)
    assert line.startswith(f"wait FHSA: $8,000 a year into the FHSA while waiting, $16,000 in "
                           f"all to year 2, refunds ${rate * 16_000:,.0f} at the "
                           f"{rate:.1%} marginal rate, each in its own year")
    assert line.endswith("; keep renting is counted with the same contributions and refunds, "
                         "so what the wait keeps is the FHSA's tax-free withdrawal for the home "
                         "(keep renting's is taxed at the retirement rate at the horizon)")


def test_the_20_down_plan_keeps_contributing_until_it_buys():
    base, paid = _run(_home()), _run(_home(annual_contribution=8_000))
    tb, tp = base.det.wait_central.twenty_down, paid.det.wait_central.twenty_down
    assert tb is not None and tp is not None
    assert tp[0] < tb[0]


def test_the_room_and_the_savings_can_both_fall_short():
    """$30,000 already in leaves $10,000 of room over the two years ($8,000,
    then $2,000 with nothing carried), of which only what the sheltered pile
    holds goes in: the $2,400 saved in year 1; in year 2 that year's $2,400
    and year 1's refund."""
    paid = _run(_savings_short(balance=30_000, annual_contribution=8_000))
    puts = paid.det.wait_central.record.fhsa_puts
    assert puts[0] == pytest.approx(2_400)
    assert 2_400 < puts[1] < 2_000 + 8_000 - puts[0]       # under its room: the pile binds
    assert (f"; the FHSA's room allows $10,000 of the $16,000 you stated ($8,000 a year), and "
            f"only ${sum(puts):,.0f} of that fits from your TFSA savings (the engine does not "
            f"move money from a taxable account into the FHSA), refunds") in _line(paid)


def test_a_short_first_year_leaves_its_room_to_the_next():
    """$36,000 already in leaves $4,000 of lifetime room: $2,400 fits in year
    1, and year 2 takes the $1,600 left (rev-r8 S1a: the room runs on what
    goes in; it gave year 2 nothing when it ran on the $8,000 stated)."""
    paid = _run(_savings_short(balance=36_000, annual_contribution=8_000))
    assert paid.det.wait_central.record.fhsa_puts == pytest.approx((2_400, 1_600))


def _tight_short(contribution, saving, capital="tfsa"):
    """The tight example with a $20,000 pile: at $100 a month the wait never
    buys and is refused, quoting the saving that buys at year 3."""
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    raw["rent"]["invested_down_payment"] = 20_000
    raw["tax"]["renter_capital"] = {capital: 20_000}
    raw["sources"][f"tax.renter_capital.{capital}"] = raw["sources"].pop("tax.renter_capital.tfsa")
    raw["tax"]["fhsa"] = {"balance": 0, "annual_contribution": contribution,
                          "years_until_purchase": 0}
    for key in raw["tax"]["fhsa"]:
        raw["sources"][f"tax.fhsa.{key}"] = "user"
    raw["wait"]["monthly_saving"] = saving
    raw["sources"]["wait.monthly_saving"] = "user"
    return raw


def _quoted(raw):
    from hde.run import RunRefused
    with pytest.raises(RunRefused) as caught:
        _run(raw)
    message = str(caught.value)
    assert "never covers the purchase" in message
    return float(message.split("A saving of $")[1].split(" a month")[0].replace(",", ""))


@pytest.mark.parametrize("contribution, capital", [(2_000, "tfsa"), (8_000, "tfsa"),
                                                   (8_000, "taxable")])
def test_the_refusals_saving_counts_the_fhsa_refunds(contribution, capital):
    """rev-r7 L6: the refusal quoted $1,385.13 a month with or without FHSA
    contributions, though $1,315 bought in year 3 with $2,000 a year in. It
    now quotes the least saving, to the cent, that buys at year 3 with the
    refunds counted: a cent less misses."""
    without = _quoted(_tight_short(0, 100, capital))
    solved = _quoted(_tight_short(contribution, 100, capital))
    assert solved < without
    assert _run(_tight_short(contribution, solved, capital)).det.wait_central.record \
        .purchase_year == 3
    assert _run(_tight_short(contribution, round(solved - 0.01, 2), capital)).det \
        .wait_central.record.purchase_year > 3


def test_without_contributions_the_refusals_saving_is_unchanged():
    assert _quoted(_tight_short(0, 100)) == 1_385.13


def _refusal(raw):
    from hde.run import RunRefused
    with pytest.raises(RunRefused) as caught:
        _run(raw)
    return str(caught.value)


def test_the_refusal_says_its_saving_counts_the_refunds():
    """Ruling 2026-12-08: a quote that counts FHSA refunds says on what."""
    message = _refusal(_tight_short(2_000, 100))
    assert message.endswith("a month (today's dollars, carried at inflation), counting the "
                            "refunds on the $2,000 a year you said you'd put in an FHSA, "
                            "reaches the target at year 3")


@pytest.mark.parametrize("room", [False, True])
def test_with_no_refund_counted_the_refusal_is_unchanged(room):
    """No contribution stated, or one stated with no room left ($40,000 in):
    no refund enters the quote, and the sentence says nothing of one."""
    raw = _tight_short(2_000 if room else 0, 0 if room else 100)
    if room:
        raw["tax"]["fhsa"]["balance"] = 40_000
        raw["rent"]["invested_down_payment"] = 40_000
        raw["tax"]["renter_capital"] = {"tfsa": 0}
    message = _refusal(raw)
    assert "FHSA" not in message
    assert message.endswith("a month (today's dollars, carried at inflation) reaches the "
                            "target at year 3")


def test_stated_amounts_per_year_are_named_as_the_amounts():
    message = _refusal(_tight_short([2_000, 2_000, 1_000], 100))
    assert message.endswith(", counting the refunds on the amounts you said you'd put in an "
                            "FHSA, reaches the target at year 3")


def test_at_a_zero_marginal_rate_there_is_no_refund_to_name():
    raw = _tight_short(2_000, 100)
    raw["tax"]["marginal_rate"] = 0.0
    raw["sources"]["tax.marginal_rate"] = "user"
    message = _refusal(raw)
    assert "FHSA" not in message
    assert message.endswith("$1,385.13 a month (today's dollars, carried at inflation) reaches "
                            "the target at year 3")


def _split(tfsa, taxable, contribution, balance=0, saving=300, years=4, rate=0.06):
    """The wait_central base with a tax block: the renter's capital split
    between a TFSA and a taxable account, the stated FHSA contribution."""
    from tests.test_wait_central import _base
    raw = _base(**{"rent.investment_return_rate": rate, "wait.monthly_saving": saving,
                   "wait.years": years})
    raw["rent"].pop("invested_down_payment", None)
    raw["house"]["first_time_buyer"] = True
    raw["tax"] = {"marginal_rate": 0.40, "retirement_marginal_rate": 0.20,
                  "renter_capital": {"tfsa": tfsa, "taxable": taxable},
                  "fhsa": {"balance": balance, "annual_contribution": contribution}}
    return raw


def test_room_left_unused_by_a_short_year_carries_forward():
    """rev-r8 S1(a): $30,000 already in, $8,000 a year stated, the TFSA too
    small to take it all in year 1. The room ran on the STATED amounts, so
    year 2 got $2,000; on what actually went in, year 2's room is the
    $8,000 limit plus year 1's unused room, within the $10,000 lifetime
    left: $10,000 − year 1's put."""
    run = _run(_split(1_000, 59_000, 8_000, balance=30_000))
    puts = run.det.wait_central.record.fhsa_puts
    assert 0 < puts[0] < 8_000
    assert puts[1] == pytest.approx(10_000 - puts[0])        # $5,340 here, not $2,000
    assert round(puts[1]) == 5_340
    assert sum(puts) == pytest.approx(10_000)               # the lifetime room, all used


def _tfsa_only():
    """Living with family, its capital a $1,000 TFSA (with the $16,000 FHSA
    balance), $500 a month: year 1's $8,000 does not fit."""
    raw = _home(annual_contribution=8_000)
    raw["tax"]["renter_capital"] = {"tfsa": 1_000}
    raw["rent"]["invested_down_payment"] = 17_000
    raw["sources"]["rent.invested_down_payment"] = "user"   # rev-r17 S2: a figure that gets a row once listed is listed
    raw["wait"]["monthly_saving"] = 500
    return raw


@pytest.mark.parametrize("taxable, note", [(0, False), (58_000, True)])
def test_the_shortfall_names_the_account_that_caps_it(taxable, note):
    """rev-r8 S1(b): the put is capped by the TFSA the saving joins (RRSP
    capital is refused beside a wait), not by "the wait's savings": a
    taxable account may hold far more. The sentence names the TFSA, and says
    the engine moves nothing from a taxable account when one holds money."""
    line = _line(_run(_split(2_000, taxable, 8_000, rate=0.08, years=3) if taxable
                      else _tfsa_only()))
    assert "fits from your TFSA savings" in line
    assert ("(the engine does not move money from a taxable account into the FHSA)" in line) \
        is note
    assert "wait's savings" not in line


# --- judge round 7 (J3): an FHSA the saving could go into, and no contribution stated ------

UNSTATED = ("wait FHSA: no yearly FHSA contribution is stated, so the refunds on what you'd "
            "put into an FHSA while waiting, and their tax-free withdrawal for the home, are "
            "not counted; leaving them out leans against waiting")


def _tight(**changes):
    raw = yaml.safe_load((REPO / "examples/wait_then_buy_tight.yaml").read_text(encoding="utf-8"))
    for key, value in changes.items():
        section, field = key.split("__")
        if value is None:
            raw[section].pop(field, None)
        else:
            raw[section][field] = value
    return raw


def _says(raw):
    return [w for w in _run(raw).warnings if w.startswith("wait FHSA:")]


def test_an_fhsa_with_no_contribution_stated_is_a_warning():
    assert _says(_home()) == [UNSTATED]


def test_a_stated_contribution_has_no_such_warning():
    assert _says(_home(annual_contribution=4_000)) == []


@pytest.mark.parametrize("stated", [0, [0, 0]])
def test_a_stated_zero_is_an_answer_and_draws_no_warning(stated):
    """"Nothing" to the intake's FHSA question is stated: the warning says
    no contribution is stated, which would then be untrue; and the read-back
    (rev-r9 S1) says the zero was stated, never asks to state one."""
    run = _run(_home(annual_contribution=stated))
    assert [w for w in run.warnings if w.startswith("wait FHSA:")] == []
    assert _line(run) == ("wait FHSA: the yearly FHSA contribution is stated as $0, so nothing "
                          "goes into the FHSA while waiting and no refund is counted")


def test_an_unstated_contribution_still_asks_for_one_in_the_read_back():
    assert _line(_run(_home())).startswith("wait FHSA: state tax.fhsa.annual_contribution")


def test_a_first_time_buyer_with_no_fhsa_block_is_warned():
    assert _says(_tight()) == [UNSTATED]


def test_not_a_first_time_buyer_and_no_fhsa_is_not_warned():
    assert _says(_tight(house__first_time_buyer=False)) == []


def test_an_fhsa_block_is_always_a_first_time_buyers():
    """Why the warning reads first_time_buyer alone: a tax.fhsa block
    without one is refused."""
    raw = _home()
    raw["condo"]["first_time_buyer"] = False
    with pytest.raises(Exception, match="first_time_buyer: true"):
        _run(raw)


def test_without_a_tax_block_nothing_can_be_priced_and_nothing_is_said():
    raw = _tight()
    raw.pop("tax")
    raw["sources"] = {k: v for k, v in raw["sources"].items() if not k.startswith("tax.")}
    assert _says(raw) == []


@pytest.mark.parametrize("raw_of", [lambda: _home(), lambda: _tight()])
def test_counting_a_contribution_lowers_the_waits_cost(raw_of):
    """The warning's direction, measured: on both examples a stated $4,000 a
    year makes waiting cheaper against renting."""
    raw = raw_of()
    before = _run(raw)
    if "fhsa" not in raw.setdefault("tax", {}):
        raw["tax"]["fhsa"] = {"balance": 0, "years_until_purchase": 0}
        raw["sources"]["tax.fhsa.balance"] = "user"   # rev-r16 B2: a figure the table prints is listed
    raw["tax"]["fhsa"]["annual_contribution"] = 4_000
    raw["sources"]["tax.fhsa.annual_contribution"] = "user"
    after = _run(raw)
    gap = lambda run: run.det.wait.total_pv - run.det.rent.total_pv
    assert gap(after) < gap(before)


def test_a_full_fhsa_draws_no_warning():
    """rev-r9 L1: with the lifetime room used up nothing more can go in, so
    "leaving them out leans against waiting" would be false; one dollar of
    room left keeps the warning."""
    from hde.anchors import ANCHORS
    lifetime = ANCHORS["fhsa.lifetime_limit"].value
    raw = _home(balance=lifetime)
    raw["tax"]["fhsa"].pop("annual_contribution", None)
    assert _says(raw) == []
    # and the read-back no longer asks for a contribution that cannot go in
    assert _line(_run(raw)) == (f"wait FHSA: the FHSA's lifetime room is used up (balance "
                                f"${lifetime:,.0f}), so nothing more goes in while waiting")
    raw = _home(balance=lifetime - 1)
    raw["tax"]["fhsa"].pop("annual_contribution", None)
    assert _says(raw) == [UNSTATED]
    assert _line(_run(raw)).startswith("wait FHSA: state tax.fhsa.annual_contribution")


# --- judge8 item 2: a zero the user never gave is no answer ------------------

@pytest.mark.parametrize("source", ["assistant", None])
def test_a_zero_the_user_did_not_give_is_unstated(source):
    """Judge round 8 (D): the answer typed an FHSA contribution of 0 the user
    never gave, and the "wait FHSA:" warning and the closing question went
    with it, though $4,000 a year moved the verdict. Beside a sources: block,
    a zero counts as an answer only when it is marked the user's."""
    raw = _home(annual_contribution=0)
    if source is None:
        # rev-r17 S2: a typed $0 the block leaves out is refused before the run
        del raw["sources"]["tax.fhsa.annual_contribution"]
        from hde.run import RunRefused
        with pytest.raises(RunRefused, match="not listed: tax.fhsa.annual_contribution"):
            _run(raw)
        return
    raw["sources"]["tax.fhsa.annual_contribution"] = source
    run = _run(raw)
    # the config does hold a $0, so neither line says none is stated: each
    # says whose it is not, and the read-back how to make it count
    assert [w for w in run.warnings if w.startswith("wait FHSA:")] == [UNMARKED]
    assert _line(run) == (
        "wait FHSA: the yearly FHSA contribution of $0 is not marked as the user's in "
        "sources:, so it counts as unstated; state tax.fhsa.annual_contribution, marked user, "
        "to price the refunds on what you'd put in an FHSA while waiting")


UNMARKED = ("wait FHSA: the yearly FHSA contribution of $0 is not marked as the user's, so it "
            "counts as unstated: the refunds on what you'd put into an FHSA while waiting, and "
            "their tax-free withdrawal for the home, are not counted; leaving them out leans "
            "against waiting")


def test_an_assistant_typed_amount_above_zero_is_still_priced():
    raw = _home(annual_contribution=4_000)
    raw["sources"]["tax.fhsa.annual_contribution"] = "assistant"
    run = _run(raw)
    assert _says(raw) == []
    assert _line(run).startswith("wait FHSA: $4,000")


def test_with_no_sources_block_a_typed_zero_is_stated():
    """A config with no sources: block cannot say who typed what; its zero
    stays an answer, as before."""
    raw = _home(annual_contribution=0)
    raw.pop("sources")
    run = _run(raw)
    assert [w for w in run.warnings if w.startswith("wait FHSA:")] == []
    assert _line(run).startswith("wait FHSA: the yearly FHSA contribution is stated as $0")
