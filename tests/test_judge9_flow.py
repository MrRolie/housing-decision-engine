"""Judge round 9's flow items (D: not yet). Each pin reads the rule the
item changed; the engine sides are in test_apartment_rent_growth.py and
test_judge9_lines.py."""
from __future__ import annotations

from hde import connector_work as work


def _rule(n):
    return next(l for l in work.answer_flow_section("The answer").splitlines()
                if l.startswith(f"{n}. "))


def _opener():
    return work.answer_flow_section("The answer").split("\n\n")[1]


def test_the_guess_slate_is_ranked_by_effect_placeholders_and_one_rate_guess_included():
    """Item 1: D's $350 fee placeholder was not named (at $330 buying after
    year 3 is cheapest, at $450 renting is clearly cheapest), and the rate
    now and at renewal took two of the three slots."""
    # the friend's voice (2026-12-09): the engine's table holds every guess
    # (fee, tax, apartment rent growth, the rate with its renewal as one
    # row), ordered by its flip's nearness (tests/test_friend_voice.py);
    # the answer breaks even on each guess that moves the verdict
    assert "Break even on every guess you typed" in \
        work.answer_flow_section("Before calling housing_compare")
    assert "a table of ranking.numbers" in _rule(3)


def test_every_warning_keeps_its_direction_and_the_label_and_pointers_say_once():
    """Item 2: the rent line dropped its direction (the engine's warning now
    says it), "lender test:" was printed raw, "today's money" never said,
    "more in the fine print" printed twice."""
    assert "figure, point and direction kept" in _rule(8)
    assert "the lender-test warning, unlabelled;" in _rule(6)
    # the engine's method line says "today's dollars" once (2026-12-09)
    assert "today's money" not in _opener() and "ranking.method_line" in _rule(4)
    assert "fine print" not in _rule(3)


def test_one_flip_each_way():
    """Item 4: D's renting-clearly-cheapest points were only in the fine print."""
    # the friend's voice (2026-12-09): each row's "If it's different" cell
    # holds the nearest flip each way (tests/test_friend_voice.py)
    assert '"If it\'s different"' in _rule(3)


def test_the_tightest_year_and_the_fhsa_rollover_are_quoted_lines():
    """Items 5 and 6."""
    assert "ranking.squeeze_line" in _rule(6)
    assert "the FHSA rollover as ranking.fhsa_line." in _rule(8)


def test_quoted_only_on_mortgage_rates():
    """Item 5: "quoted" ran eleven times in C and D, on growth too."""
    assert '"effective" on rates typed so' in _opener()
