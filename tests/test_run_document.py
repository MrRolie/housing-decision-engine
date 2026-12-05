"""`hde.run.run_document`: the `--json` document as a function of the parsed
config mapping. It must equal what the CLI prints, read no file of its own,
leave the mapping it was given untouched, and refuse with the CLI's exact
lines."""

import copy
import json

import pytest
import yaml

from hde.run import RunRefused, run_document
from tests.cli_pin import PIN_DATE, REPO, run_cli

MORTGAGE = "examples/mortgage_house_vs_rent.yaml"


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _dumps(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def test_the_document_is_what_the_cli_prints():
    raw = _raw(MORTGAGE)
    kept = copy.deepcopy(raw)
    doc = run_document(raw, today=PIN_DATE, sweeps=["years=5,10"],
                       break_evens=["rent.monthly_rent"], monte_carlo=False)
    assert raw == kept
    code, out, _ = run_cli([MORTGAGE, "--json", "--no-monte-carlo", "--sweep", "years=5,10",
                            "--break-even", "rent.monthly_rent"])
    assert code == 0
    assert _dumps(doc) == out


def test_no_deterministic_reaches_the_pipeline(tmp_path):
    """`deterministic=False` is the CLI's --no-deterministic: the document
    carries no deterministic block and is the bytes the CLI prints."""
    raw = _raw(MORTGAGE)
    raw.setdefault("simulation", {})["num_sims"] = 200
    doc = run_document(raw, today=PIN_DATE, deterministic=False)
    assert doc["deterministic"] is None
    assert doc["monte_carlo"] is not None
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    code, out, _ = run_cli([str(path), "--json", "--no-deterministic"])
    assert code == 0
    assert _dumps(doc) == out


def test_a_block_rides_the_document_because_it_was_asked_for():
    doc = run_document(_raw(MORTGAGE), today=PIN_DATE, monte_carlo=False)
    assert not {"sweeps", "break_evens", "decomposition", "crash_panel"} & set(doc)
    doc = run_document(_raw(MORTGAGE), today=PIN_DATE, monte_carlo=False,
                       crash_panel="drop=0.10;year=99;recovery=permanent")
    assert doc["crash_panel"]["refused"]["code"] == "year_out_of_range"


@pytest.mark.parametrize("raw,kwargs,message", [
    ({"years": 10, "rent": {"monthly_rent": 2000, "monthly_rnet": 1}}, {},
     "Configuration error: unknown key 'rent.monthly_rnet' — did you mean 'monthly_rent'?"),
    (None, {"sweeps": ["years"]},
     "Error: --sweep expects KEY=v1,v2,... or KEY=start:stop:n, got 'years'"),
    (None, {"decompose": True, "decompose_paths": 0},
     "Error: --decompose takes a path count of 1 or more, got 0"),
    (None, {"crash_panel": "drop=0.1"},
     "Error: --crash-panel needs year, recovery: nothing defaults"),
])
def test_refusals_carry_the_cli_line(raw, kwargs, message):
    with pytest.raises(RunRefused) as caught:
        run_document(_raw(MORTGAGE) if raw is None else raw, today=PIN_DATE,
                     monte_carlo=False, **kwargs)
    assert str(caught.value) == message


def test_a_refusal_mid_run_keeps_the_warnings_already_gathered():
    with pytest.raises(RunRefused) as caught:
        run_document(_raw(MORTGAGE), today=PIN_DATE, monte_carlo=False, sweeps=["years"])
    assert caught.value.warnings
