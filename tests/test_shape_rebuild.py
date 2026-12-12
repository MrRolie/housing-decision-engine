"""The shape rebuild's quoted sentences (judge round 7, 2026-12-08): every
sentence the answer quotes verbatim from the engine (the table's header and
cells, its lead, the 20%-down line, the losing line, a sweep's plain lines and the lender
sentence)
is read on the three trial shapes and scanned for the flow's ban list and
for anything that reads as a config key."""
from __future__ import annotations

import copy
import re

import pytest

from hde import connector_work as work
from hde.run import run_document
from tests.test_ranking import TODAY, _shape

KEY_LIKE = re.compile(r"\b[a-z]+_[a-z_]+\b|\b[a-z]+\.[a-z_]+\b")


def _banned():
    rules = work.answer_flow_section("The answer")
    clause = next(s for s in re.split(r"(?<=\.)\s", rules) if s.startswith("Never say"))
    return re.findall(r'"([^"]+)"', clause)


def _owned(raw):
    return "condo" if "condo" in raw else "house"


@pytest.fixture(scope="module", params=["A", "C", "D"])
def quoted(request):
    raw = _shape(request.param)
    owned = _owned(raw)
    keys = [f"{owned}.value_growth_rate"]
    if raw[owned].get("mortgage_renewal_rates") is not None:
        keys.append(f"{owned}.mortgage_renewal_rates")
    doc = run_document(copy.deepcopy(raw), today=TODAY, monte_carlo=False, break_evens=keys,
                       sweeps=[f"{owned}.value_growth_rate=-0.02,0,0.02,0.04,0.06,0.08"])
    ranking = doc["ranking"]
    lines = [*ranking["columns"], *(c for r in ranking["rows"] for c in r["cells"])]
    lines += [ranking[k] for k in ("lead", "twenty_down_line", "wait_down_line", "losing_line")
              if ranking.get(k)]
    lines += [r["if_different"] for r in ranking["numbers"] if r["if_different"]]
    # trial 15 A K3: a sweep's lines in the table's words, as the cells are
    changes = doc["sweeps"][0]["lead_changes"]
    assert changes, request.param
    lines += [c["plain"] for c in changes]
    lines += [w for w in doc["warnings"] if w.startswith("lender test: ")]
    return request.param, doc, lines


def test_the_ban_list_is_read_off_the_flow():
    assert {"PV", "P(", "GDS", "Monte Carlo", "floor", "tie band"} <= set(_banned())


def test_no_quoted_sentence_says_a_banned_word_or_a_key(quoted):
    name, doc, lines = quoted
    assert doc["ranking"]["lead"], name
    for line in lines:
        for word in _banned():
            assert word not in line, (name, word, line)
        assert not KEY_LIKE.search(line), (name, line)
        # trial 15 A K3: one vocabulary, the lead's; a pairwise call is the fine print's
        for word in ("too close to call", " beats ", "stays ahead", " is cheapest"):
            assert word not in line, (name, word, line)


def test_every_shape_fills_a_cell_per_key_it_searched(quoted):
    """Trial 15 A K3: the cell is a search's one plain home; the pairwise
    plain line ("renting beats buying now, too close to call") is gone from
    the record and the read-back alike."""
    name, doc, _ = quoted
    from hde.break_even import read_back_block
    cells = {k: r["if_different"] for r in doc["ranking"]["numbers"] for k in r["keys"]}
    for entry in doc["break_evens"]:
        assert cells[entry["key"]], (name, entry["key"])
        assert not {"plain", "every_step"} & set(entry["cheapest_changes"]), name
        assert not any(" plain: " in l or " every step: " in l for l in read_back_block(entry))


def test_a_ranked_break_even_says_the_leads_tie_groups(quoted):
    """The break-even sentence the read-back prints, and the skill quotes,
    spoke a second vocabulary: "house is cheapest at this run's 2.10%" beside
    a lead saying buying now and saving then buying come out about even.
    It says the run's own tie group, then the cell's steps."""
    name, doc, _ = quoted
    from hde.break_even import read_back_block
    lead = doc["ranking"]["lead"]
    cells = {k: r["if_different"] for r in doc["ranking"]["numbers"] for k in r["keys"]}
    for entry in doc["break_evens"]:
        said = entry["cheapest_changes"]["sentence"]
        for word in ("too close to call", " beats ", "stays ahead", " is cheapest",
                     "stays cheapest"):
            assert word not in said, (name, word, said)
        head = lead.split(",")[0].split(";")[0]
        assert head[:1].lower() + head[1:] in said, (name, head, said)
        assert said.endswith(cells[entry["key"]].replace(": ask me", "")), (name, said)
        assert "ask me" not in said, (name, said)
        assert any(said in line for line in read_back_block(entry)), name
