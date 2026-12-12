"""Rent now, buy later beside the surfaces that price condo, house and rent
alone: each refuses a wait with its own message, and lets the same config
without the wait through."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path

import pytest

from hde.config import ConfigValidationError, load_config_dict
from hde.decomposition import DecompositionRefusal
from hde.run import run_pipeline
from tests.test_wait_central import _base

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = str(ROOT / "tests" / "fixtures" / "scenario_prior_golden.json")
TODAY = datetime.date(2026, 12, 6)
RICH = {"rent.invested_down_payment": 900_000}
GRID = "drop=0.1;year=1;recovery=permanent"


def _without_wait(raw):
    raw = copy.deepcopy(raw)
    raw.pop("wait")
    return raw


# ---------------------------------------------------------------------------
# --crash-panel
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("read_back_only", [False, True])
def test_the_crash_panel_refuses_a_wait(read_back_only):
    raw = _base(**RICH)
    result = run_pipeline(raw, today=TODAY, monte_carlo=False, crash_panel=GRID,
                          read_back_only=read_back_only)
    assert result.crash_panel["refused"] == {"code": "beside_wait", "fact": "wait.years is 3"}
    assert result.crash_panel["rows"] == []
    # the run itself still answers, the wait ranked
    assert result.det.wait is not None
    without = run_pipeline(_without_wait(raw), today=TODAY, monte_carlo=False,
                           crash_panel=GRID, read_back_only=read_back_only)
    assert without.crash_panel["refused"] is None


# ---------------------------------------------------------------------------
# --decompose
# ---------------------------------------------------------------------------

def test_the_decomposition_refuses_a_wait():
    raw = _base(**RICH)
    result = run_pipeline(raw, today=TODAY, monte_carlo=False, decompose=True)
    assert result.decomposition == DecompositionRefusal(code="beside_wait",
                                                        reason="this run prices a wait")
    without = run_pipeline(_without_wait(raw), today=TODAY, monte_carlo=False, decompose=True)
    assert isinstance(without.decomposition, DecompositionRefusal)
    assert without.decomposition.code == "no_futures"


# ---------------------------------------------------------------------------
# --story and --plots
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ["plots", "story"])
def test_the_story_refuses_a_wait_and_writes_nothing(entry, tmp_path):
    from hde.story_page import render_story_package
    from hde.story_plots import render_decision_story
    raw = _base(**RICH)
    result = run_pipeline(raw, today=TODAY, monte_carlo=False)
    out = tmp_path / entry
    render = (render_decision_story if entry == "plots" else
              lambda *a, **kw: render_story_package(*a, command="hde", **kw))
    with pytest.raises(ValueError, match="not drawn beside a wait: block"):
        render(result.spec, result.det, None, out_dir=out)
    assert not out.exists()
    without = run_pipeline(_without_wait(raw), today=TODAY, monte_carlo=False)
    render(without.spec, without.det, None, out_dir=out)
    assert any(out.iterdir())


def test_the_cli_story_reports_the_refusal(tmp_path, capsys, monkeypatch):
    import sys
    import yaml
    from hde.cli import main
    config = tmp_path / "wait.yaml"
    config.write_text(yaml.safe_dump(_base(**RICH)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["hde", str(config), "--no-monte-carlo", "-q",
                                      "--story", str(tmp_path / "story")])
    code = main()
    assert code == 1
    assert "not drawn beside a wait: block" in capsys.readouterr().err
    assert not (tmp_path / "story").exists()


# ---------------------------------------------------------------------------
# A market_scenario prior (the renewal-rate file: test_wait_central)
# ---------------------------------------------------------------------------

def test_the_loader_refuses_a_wait_beside_a_prior(monkeypatch):
    monkeypatch.chdir(ROOT)
    raw = _base(**{"market_scenario": {"path": GOLDEN, "geography": "MTL_RMR"}, **RICH})
    with pytest.raises(ConfigValidationError,
                       match="wait: is not priced beside a market_scenario prior"):
        load_config_dict(copy.deepcopy(raw))
    assert load_config_dict(_without_wait(raw)).market_scenario is not None
