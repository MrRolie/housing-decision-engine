"""
`closing_at`: the purchase's closing figures at any price, from terms resolved once.

The loader used to derive the closing costs (the user's own costs, the transfer
tax, the insured mortgage's premium and its cash tax) in one pass over the raw
YAML, at today's price. A purchase priced at a later year's price needs the
same arithmetic at another price and another pile, so the loader now resolves
the schedules once into `ClosingTerms` and every price goes through one pure
call. Two things are pinned here:

* the loader's year-0 figures ARE `closing_at(initial_value, pile=… | down=…)` for every
  shipped example and a grid of variants (one home: a loader figure that drifts
  from the function the later-year purchase will call turns this red);
* a transfer-tax knee and a premium band crossed between two prices move the
  figures by exactly the published step — the oracles are literals from the
  published tables, never the engine's own schedules.
"""

import copy
import glob
import os

import pytest
import yaml

from hde.closing import ClosingTerms, closing_at
from hde.config import closing_inputs, load_config_dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS = sorted(glob.glob(os.path.join(ROOT, "examples", "*.yaml"))) + [
    os.path.join(ROOT, "tests", "fixtures", "uncertainty_surface.yaml"),
]


def _load(path):
    with open(path) as fh:
        return yaml.safe_load(fh)


def _montreal(**condo):
    """The shipped first-time-buyer example with condo keys overridden
    (a value of None deletes the key)."""
    raw = _load(os.path.join(ROOT, "examples", "first_time_buyer_montreal.yaml"))
    raw.pop("sources", None)
    for key, value in condo.items():
        if value is None:
            raw["condo"].pop(key, None)
        else:
            raw["condo"][key] = value
    return raw


def _variants():
    no_tax = _montreal()
    no_tax.pop("tax")
    explicit_bands = {"bands": [{"ltv_max": 0.85, "rate": 0.028},
                                {"ltv_max": 0.90, "rate": 0.031},
                                {"ltv_max": 0.95, "rate": 0.04}],
                      "premium_tax_rate": 0.09}
    explicit_brackets = {"brackets": [{"up_to": 100_000, "rate": 0.01}, {"rate": 0.02}],
                         "first_time_buyer_rebate": 4_000}
    out = {
        "typed down payment": _montreal(cash_available=None, down_payment=60_000),
        "no insurance": _montreal(mortgage_insurance="none"),
        "no transfer tax": _montreal(land_transfer_tax="none"),
        "explicit schedules": _montreal(mortgage_insurance=explicit_bands,
                                        land_transfer_tax=explicit_brackets),
        "rate closing costs": _montreal(purchase_costs=None, purchase_costs_rate=0.01),
        "conventional, 20% down or more": _montreal(cash_available=140_000),
        "provincial table, over the knee": _montreal(municipality=None, initial_value=600_000,
                                                     cash_available=150_000),
        "not a first-time buyer": no_tax,
    }
    no_tax["condo"]["first_time_buyer"] = False
    return out


def _cases():
    for path in CONFIGS:
        yield os.path.relpath(path, ROOT), _load(path)
    yield from _variants().items()


def _pile_and_down(raw, opt):
    """The cash the buyer brings (`cash_available`, as typed), or the typed
    down payment, or neither."""
    if opt.cash_available is not None:
        return opt.cash_available, None
    if "down_payment" in raw:
        return None, float(raw["down_payment"])
    return None, None


@pytest.mark.parametrize("label,raw", list(_cases()), ids=lambda v: v if isinstance(v, str) else "")
def test_the_loader_figures_are_closing_at_today(label, raw):
    spec = load_config_dict(copy.deepcopy(raw))
    seen = 0
    for name in ("condo", "house"):
        opt = getattr(spec, name)
        if opt is None:
            continue
        seen += 1
        terms, _down, _cash = closing_inputs(raw[name], name, raw.get("province"))
        # A first-time buyer's FHSA refunds and HBP withdrawal join the pile
        # after the closing costs are netted.
        additions = (spec.tax.day_one_additions
                     if spec.tax is not None and opt.first_time_buyer else 0.0)
        pile, down = _pile_and_down(raw[name], opt)
        got = closing_at(terms, opt.initial_value, pile=pile, down=down,
                         additions=additions)
        assert (got.down, got.cash_costs, got.financed_premium) == (
            opt.down_payment, opt.purchase_costs, opt.financed_purchase_costs), label
        assert got.records == (opt.land_transfer_tax, opt.mortgage_insurance), label
    assert seen, f"{label}: no owned option was checked"


def test_the_shipped_examples_reach_all_three_capital_modes():
    """Every example goes through the mode its config states: `cash_available`
    through pile=, `down_payment` through down=, and an all-cash purchase (no
    capital, still a transfer tax) through neither — which is why neither is
    lawful. The count pins the claim, so a new example cannot slip past it."""
    modes = {"pile": [], "down": [], "neither": []}
    for path in CONFIGS:
        raw = _load(path)
        for name in ("condo", "house"):
            if name not in raw:
                continue
            opt = raw[name]
            mode = ("pile" if "cash_available" in opt
                    else "down" if "down_payment" in opt else "neither")
            if mode == "neither":
                assert opt.get("all_cash") is True, (path, name)
            modes[mode].append(os.path.relpath(path, ROOT))
    assert all(modes.values()), modes


def test_the_grid_reaches_every_schedule_branch():
    """The equality above is only as wide as its cases: the variants must wire
    an insured loan, an uninsured one, a transfer tax and none, a typed down
    payment and a pile — else a branch of closing_at goes unexercised."""
    insured = taxed = typed = piled = uninsured = untaxed = 0
    for _label, raw in _cases():
        spec = load_config_dict(copy.deepcopy(raw))
        for opt in (spec.condo, spec.house):
            if opt is None:
                continue
            insured += bool(opt.mortgage_insurance and opt.mortgage_insurance.required)
            uninsured += opt.mortgage_insurance is None
            taxed += opt.land_transfer_tax is not None
            untaxed += opt.land_transfer_tax is None
            typed += opt.cash_available is None and opt.down_payment is not None
            piled += opt.cash_available is not None
    assert min(insured, taxed, typed, piled, uninsured, untaxed) > 0


# ---------------------------------------------------------------------------
# Crossing a knee or a band between two prices: exact steps, literal oracles
# ---------------------------------------------------------------------------

def _terms(**condo):
    data = {"initial_value": 1.0, "monthly_fee": 0, "purchase_costs": 0}
    data.update(condo)
    data = {key: value for key, value in data.items() if value is not None}
    return closing_inputs(data, "condo", "QC")[0]


def test_the_montreal_knee_moves_the_tax_from_one_and_a_half_to_two_percent():
    """Montréal 2026: 0.5% to $62,900, 1% to $315,000, 1.5% to $552,300, 2% to
    $1,104,700 (montreal.ca). The dollar past the knee is taxed at 2%."""
    terms = _terms(land_transfer_tax="auto", municipality="montreal", purchase_costs=2_000)
    at_knee = 62_900 * 0.005 + (315_000 - 62_900) * 0.010 + (552_300 - 315_000) * 0.015
    below = closing_at(terms, 552_200, pile=200_000)
    knee = closing_at(terms, 552_300, pile=200_000)
    above = closing_at(terms, 552_400, pile=200_000)

    assert knee.cash_costs == pytest.approx(2_000 + at_knee, abs=1e-6)
    assert knee.down == pytest.approx(200_000 - 2_000 - at_knee, abs=1e-6)
    assert knee.cash_costs - below.cash_costs == pytest.approx(100 * 0.015, abs=1e-6)
    assert above.cash_costs - knee.cash_costs == pytest.approx(100 * 0.020, abs=1e-6)
    assert knee.financed_premium == 0.0
    assert knee.records[1] is None
    # The read-back's "$2,000 stated" reads this field, not the cash total.
    assert knee.records[0].stated_purchase_costs == 2_000


def test_the_tax_on_the_premium_pushes_a_pile_over_the_85_percent_band():
    """A pile whose loan sits under 85% before the premium tax, but over it once
    the tax is paid out of the same pile: 3.10%, not 2.80% (the fixed point the
    loader solves). The schedule is stated, so the literals are the oracle."""
    bands = {"bands": [{"ltv_max": 0.85, "rate": 0.028},
                       {"ltv_max": 0.90, "rate": 0.031},
                       {"ltv_max": 0.95, "rate": 0.04}],
             "premium_tax_rate": 0.09}
    terms = _terms(mortgage_insurance=bands, mortgage_term_years=25)

    under = closing_at(terms, 400_000, pile=62_000)      # 338,000 base loan
    loan = 338_000 / (1 - 0.09 * 0.028)
    assert under.records[1].band_rate == 0.028
    assert under.financed_premium == pytest.approx(0.028 * loan, abs=1e-6)
    assert under.down == pytest.approx(62_000 - 0.09 * 0.028 * loan, abs=1e-6)

    pushed = closing_at(terms, 400_000, pile=60_800)     # 339,200 base: under 340,000
    loan = 339_200 / (1 - 0.09 * 0.031)
    assert pushed.records[1].band_rate == 0.031
    assert pushed.financed_premium == pytest.approx(0.031 * loan, abs=1e-6)
    assert pushed.down == pytest.approx(60_800 - 0.09 * 0.031 * loan, abs=1e-6)
    # The premium tax is cash at closing: it leaves the pile AND is in
    # cash_costs, so down + cash_costs is the whole pile.
    assert pushed.cash_costs == pytest.approx(0.09 * 0.031 * loan, abs=1e-6)
    assert pushed.down + pushed.cash_costs == pytest.approx(60_800, abs=1e-6)


def test_a_typed_down_payment_reads_the_band_edge_inclusively():
    """Typed down payment: loan = price − down, the tax is added to cash costs.
    Exactly 85% is the 2.80% band; one dollar more is 3.10%."""
    bands = {"bands": [{"ltv_max": 0.85, "rate": 0.028},
                       {"ltv_max": 0.90, "rate": 0.031}],
             "premium_tax_rate": 0.09}
    terms = _terms(mortgage_insurance=bands, mortgage_term_years=25)

    edge = closing_at(terms, 400_000, down=60_000)
    assert edge.records[1].band_rate == 0.028
    assert edge.down == 60_000
    assert edge.financed_premium == pytest.approx(0.028 * 340_000, abs=1e-6)
    assert edge.cash_costs == pytest.approx(0.09 * 0.028 * 340_000, abs=1e-6)

    over = closing_at(terms, 400_000, down=59_999)
    assert over.records[1].band_rate == 0.031
    assert over.financed_premium == pytest.approx(0.031 * 340_001, abs=1e-6)


def test_rate_closing_costs_follow_the_price():
    terms = _terms(purchase_costs=None, purchase_costs_rate=0.01)
    assert closing_at(terms, 500_000, pile=100_000).cash_costs == pytest.approx(5_000, abs=1e-9)
    assert closing_at(terms, 600_000, pile=100_000).cash_costs == pytest.approx(6_000, abs=1e-9)


# ---------------------------------------------------------------------------
# The capital argument: a pile, a typed down payment, or neither — never both
# ---------------------------------------------------------------------------

def test_a_pile_and_a_typed_down_payment_together_are_refused():
    terms = _terms(purchase_costs=1_000)
    with pytest.raises(ValueError, match="pile= or down=, not both"):
        closing_at(terms, 400_000, pile=80_000, down=80_000)


@pytest.mark.parametrize("pile,down,expected", [
    (80_000, None, 79_000),     # the pile pays the closing costs
    (None, 80_000, 80_000),     # a typed down payment is the down payment
    (None, None, None),         # all cash, or no capital stated
])
def test_each_lawful_capital_argument_is_served(pile, down, expected):
    terms = _terms(purchase_costs=1_000)
    got = closing_at(terms, 400_000, pile=pile, down=down)
    assert got.down == expected
    assert got.cash_costs == 1_000


def test_terms_are_a_frozen_record():
    terms = _terms()
    assert isinstance(terms, ClosingTerms)
    with pytest.raises(Exception):
        terms.purchase_costs = 5.0


def test_day_one_additions_are_cash_in_the_pile_after_the_costs_are_netted():
    """A first-time buyer's FHSA refunds and HBP withdrawal join the pile after
    the closing costs are netted and before the tier is read: $55,000 plus
    $7,000 insures exactly as a $62,000 pile does (2.80%, 338,000 base loan)."""
    bands = {"bands": [{"ltv_max": 0.85, "rate": 0.028},
                       {"ltv_max": 0.90, "rate": 0.031}],
             "premium_tax_rate": 0.09}
    terms = _terms(mortgage_insurance=bands, mortgage_term_years=25)
    joined = closing_at(terms, 400_000, pile=55_000, additions=7_000)
    loan = 338_000 / (1 - 0.09 * 0.028)
    assert joined.records[1].band_rate == 0.028
    assert joined.financed_premium == pytest.approx(0.028 * loan, abs=1e-6)
    assert joined.down == pytest.approx(62_000 - 0.09 * 0.028 * loan, abs=1e-6)

    uninsured = closing_at(_terms(purchase_costs=1_000), 400_000, pile=55_000, additions=7_000)
    assert uninsured.down == 61_000
    typed = closing_at(_terms(purchase_costs=1_000), 400_000, down=55_000,
                       additions=7_000)
    assert typed.down == 62_000
    insured_typed = closing_at(terms, 400_000, down=53_000, additions=7_000)
    assert insured_typed.down == 60_000
    assert insured_typed.records[1].band_rate == 0.028      # 340,000: the 85% edge


def test_only_the_first_time_buyers_option_takes_the_day_one_additions():
    """Two owned options on one tax: block, one bought by a first-time buyer
    and one not. The FHSA refunds and the HBP withdrawal ($17,889.40 here)
    join the condo's pile only; the house nets its costs out of the $60,000
    as typed and nothing more."""
    raw = _montreal()
    house = copy.deepcopy(raw["condo"])
    house.pop("monthly_fee")
    house["first_time_buyer"] = False
    raw["house"] = house
    spec = load_config_dict(raw)
    additions = spec.tax.day_one_additions
    assert additions == pytest.approx(15_000 + 2_889.40, abs=0.005)

    for opt, joined in ((spec.condo, additions), (spec.house, 0.0)):
        assert opt.mortgage_insurance.premium_tax > 0
        cash_out = opt.down_payment + opt.purchase_costs   # the premium tax is in purchase_costs
        assert cash_out == pytest.approx(60_000 + joined, abs=1e-6)


def test_an_options_own_province_prices_its_transfer_tax():
    """`house.province: ON` under a top-level `province: QC` prices Ontario's
    brackets: 0.5% to $55,000, 1% to $250,000, 1.5% to $400,000, 2% to
    $2,000,000 (ontario.ca) — $9,475 at $650,000."""
    spec = load_config_dict({
        "years": 10, "province": "QC",
        "house": {"initial_value": 650_000, "all_cash": True,
                  "land_transfer_tax": "auto", "province": "ON"},
        "rent": {"monthly_rent": 2_000},
    })
    ontario = 55_000 * 0.005 + 195_000 * 0.010 + 150_000 * 0.015 + 250_000 * 0.020
    assert spec.house.land_transfer_tax.total == pytest.approx(ontario, abs=1e-6)
    assert spec.house.purchase_costs == pytest.approx(ontario, abs=1e-6)
    assert spec.house.province == "ON"
