"""The CLI pin: every shipped example, the uncertainty fixture and one case of
each opt-in block, run through `hde.cli.main` with the clock fixed, compared
byte for byte (stdout, stderr and exit code) to a committed capture.

It exists so the run pipeline can move out of `cli._main` and be shown to
print the same bytes afterwards. A change that MEANS to move an output
regenerates the capture and lets the diff say what moved:

    uv run python -m tests.cli_pin --write

The capture lives in `tests/fixtures/cli_pin/`: `<case>.stdout`,
`<case>.stderr`, and `manifest.json` (each case's argv and exit code).
"""

import contextlib
import datetime
import io
import json
import sys
import types
from pathlib import Path
from typing import Dict, List, Tuple

REPO = Path(__file__).resolve().parent.parent
CAPTURE = REPO / "tests" / "fixtures" / "cli_pin"

# The date every pinned run reads as today: the anchors' validity warnings and
# the prior's time-anchor guard both read it.
PIN_DATE = datetime.date(2026, 12, 1)

_MORTGAGE = "examples/mortgage_house_vs_rent.yaml"
_FTB = "examples/first_time_buyer_montreal.yaml"
_THREE = "examples/rent_vs_condo_vs_house.yaml"
_BAD = "tests/fixtures/cli_pin/unknown_key.yaml"


def cases() -> List[Tuple[str, List[str]]]:
    """(name, argv) for every pinned run; argv is relative to the repo root."""
    out: List[Tuple[str, List[str]]] = []
    for path in sorted((REPO / "examples").glob("*.yaml")):
        out.append((f"json-{path.stem}", [f"examples/{path.name}", "--json"]))
    out += [
        ("json-uncertainty_surface", ["tests/fixtures/uncertainty_surface.yaml", "--json"]),
        ("json-sweep", [_MORTGAGE, "--json", "--sweep", "years=5,10,15"]),
        ("json-break_even", [_MORTGAGE, "--json", "--break-even", "rent.monthly_rent"]),
        ("json-sweep_break_even_det", [_MORTGAGE, "--json", "--no-monte-carlo",
                                       "--sweep", "house.value_growth_rate=0:0.02:3",
                                       "--break-even", "rent.monthly_rent"]),
        ("json-decompose", [_MORTGAGE, "--json", "--decompose", "300"]),
        ("json-crash_panel", [_MORTGAGE, "--json", "--crash-panel",
                              "drop=0.10,0.20;year=1,5;recovery=permanent,full:5"]),
        ("json-crash_panel_refused", [_MORTGAGE, "--json", "--crash-panel",
                                      "drop=0.10;year=99;recovery=permanent"]),
        ("json-crash_grid_refused", [_MORTGAGE, "--json", "--crash-panel",
                                     "drop=5;year=1;recovery=permanent"]),
        ("json-mc_only", [_MORTGAGE, "--json", "--no-deterministic"]),
        ("json-det_only", [_THREE, "--json", "--no-monte-carlo"]),
        # text surfaces on two configs
        ("text-ftb", [_FTB]),
        ("readback-ftb", [_FTB, "--read-back"]),
        ("readback_short-ftb", [_FTB, "--read-back", "short"]),
        ("text-three", [_THREE]),
        ("readback-three", [_THREE, "--read-back"]),
        ("readback_short-three", [_THREE, "--read-back", "short"]),
        ("quiet-three", [_THREE, "--quiet"]),
        ("text-blocks", [_MORTGAGE, "--sweep", "years=5,10", "--break-even",
                         "rent.monthly_rent", "--decompose", "200", "--crash-panel",
                         "drop=0.15;year=3;recovery=permanent"]),
        ("readback-blocks", [_MORTGAGE, "--read-back", "--sweep", "years=5,10",
                             "--break-even", "rent.monthly_rent", "--crash-panel",
                             "drop=0.15;year=3;recovery=permanent"]),
        # refusals: each prefix the CLI prints, and where in the run it stops
        ("refuse-config", [_BAD, "--json"]),
        ("refuse-missing", ["examples/does_not_exist.yaml", "--json"]),
        ("refuse-sweep_arg", [_MORTGAGE, "--json", "--sweep", "years"]),
        ("refuse-break_even_arg", [_MORTGAGE, "--json", "--break-even", "no.such_key"]),
        ("refuse-decompose_no_det", [_MORTGAGE, "--decompose", "--no-deterministic"]),
        ("refuse-decompose_zero", [_MORTGAGE, "--decompose", "0"]),
        ("refuse-decompose_readback", [_MORTGAGE, "--decompose", "--read-back"]),
        ("refuse-crash_grid", [_MORTGAGE, "--json", "--crash-panel", "drop=0.1"]),
    ]
    return out


class _PinnedDate(datetime.date):
    @classmethod
    def today(cls):  # noqa: D102 - the one clock the pin fixes
        return PIN_DATE


# Stands in for the `datetime` module where the CLI reads the clock.
_PinnedDatetimeModule = types.SimpleNamespace(
    date=_PinnedDate, datetime=datetime.datetime, timedelta=datetime.timedelta)


def run_cli(argv: List[str]) -> Tuple[int, str, str]:
    """Run `hde <argv>` in-process from the repo root with the clock fixed."""
    import os

    from hde import cli, rate_paths

    rate_paths.reset_pins()
    out, err = io.StringIO(), io.StringIO()
    saved = (sys.argv, cli.datetime, os.getcwd())
    sys.argv = ["hde", *argv]
    cli.datetime = _PinnedDatetimeModule
    os.chdir(REPO)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main()
            except SystemExit as e:  # argparse usage errors
                code = e.code if isinstance(e.code, int) else 1
    finally:
        sys.argv, cli.datetime = saved[0], saved[1]
        os.chdir(saved[2])
        rate_paths.reset_pins()
    return code, out.getvalue(), err.getvalue()


def manifest() -> Dict[str, Dict]:
    return json.loads((CAPTURE / "manifest.json").read_text(encoding="utf-8"))


def write() -> None:
    CAPTURE.mkdir(parents=True, exist_ok=True)
    record = {}
    for name, argv in cases():
        code, out, err = run_cli(argv)
        (CAPTURE / f"{name}.stdout").write_bytes(out.encode("utf-8"))
        (CAPTURE / f"{name}.stderr").write_bytes(err.encode("utf-8"))
        record[name] = {"argv": argv, "exit": code}
        print(f"{name}: exit {code}, {len(out)} + {len(err)} chars", file=sys.stderr)
    (CAPTURE / "manifest.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        sys.exit("usage: python -m tests.cli_pin --write")
    write()
