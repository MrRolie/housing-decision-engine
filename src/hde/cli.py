"""
Command-line interface for the housing decision engine.

Usage:
    hde <config.yaml> [options]
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

from .money import money
from .reporting import format_text_report, verdict_line
from .run import (  # noqa: F401 - the two warning constants are re-exported
    PRIOR_WITHOUT_MONTE_CARLO, RATES_WITHOUT_MONTE_CARLO, RunRefused, check_options,
    document, dumps, parse_crash_panel, run_pipeline,
)
from .rate_paths import RatePathsChanged

# `--decompose` bare vs `--decompose N`: a sentinel rather than a number, so
# "asked for it" and "asked for it at N paths" are never the same value. A bool
# would not do — `isinstance(True, int)` is True, which is exactly how a
# sentinel silently becomes a sample size.
_DECOMPOSE_AT_NUM_SIMS = object()


def main() -> int:
    """
    Main entry point for the CLI.

    Returns:
        Exit code (0 for success, non-zero for errors)

    A renewal-rate path file whose bytes change while the process runs is
    caught HERE, once, around everything: every sweep point, break-even probe
    and reversal probe re-enters the loader, and none of their per-point
    captures may fold the change into one row's reason (it subclasses neither
    exception they catch).
    """
    try:
        return _main()
    except RatePathsChanged as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog="hde",
        description="Rent vs condo vs house present-value comparison, "
                    "deterministic and Monte Carlo",
    )

    parser.add_argument(
        "config",
        type=str,
        nargs="?",
        help="Path to YAML configuration file (omit with --print-schema)",
    )

    parser.add_argument(
        "--no-monte-carlo",
        action="store_true",
        help="Skip Monte Carlo simulation (deterministic only)",
    )

    parser.add_argument(
        "--no-deterministic",
        action="store_true",
        help="Skip deterministic calculation (Monte Carlo only)",
    )

    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Suppress detailed output, print only summary line",
    )

    parser.add_argument(
        "--plots",
        type=str,
        default=None,
        metavar="DIR",
        help="Render the six-act decision story into DIR after the run",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full result document as JSON (agent-native; the "
             "serialization core every surface uses)",
    )

    parser.add_argument(
        "--read-back",
        nargs="?",
        const="full",
        default=None,
        choices=("full", "short"),
        metavar="{full,short}",
        help="Print ONLY the read-back block — the lines an answer must carry "
             "verbatim (exit code as the run). Bare or 'full': every [warning], "
             "the source classes the user did not state, the defaults applied, "
             "the decisiveness rule, the financing, purchase-cost, year-1 cash and "
             "other-cost lines, affordability, and any threshold or sweep lines. "
             "'short' (the gist): the [warning] lines, the source lines and the "
             "decisiveness rule alone, closed by one line counting what the full "
             "block adds. Give the config before this flag",
    )

    parser.add_argument(
        "--print-schema",
        action="store_true",
        help="Print the input contract (sections, keys, required, notes) and exit",
    )

    parser.add_argument(
        "--print-anchors",
        action="store_true",
        help="Print the provenance registry — every engine default with its "
             "value, source, URL, rationale, band, retrieved_on — and exit",
    )

    parser.add_argument(
        "--refresh-plan",
        action="store_true",
        help="Print the refresh work order for every anchor whose source says "
             "when its figure changes: grouped by the release that publishes it, "
             "ranked by how soon it lapses, with the figure as quoted, the "
             "publisher and edition to look for, where to look, when the source "
             "was last checked and what was found — plus the steps of a correct "
             "refresh. Exits 3 if any figure has already lapsed",
    )

    parser.add_argument(
        "--refresh-plan-as-of",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Date --refresh-plan measures against (default: today). The only "
             "clock that surface reads",
    )

    parser.add_argument(
        "--story",
        type=str,
        default=None,
        metavar="DIR",
        help="Write the full story package into DIR: six-act plots, "
             "text report, and a STORY.md one-pager",
    )

    parser.add_argument(
        "--sweep",
        action="append",
        default=[],
        metavar="KEY=v1,v2,...|KEY=start:stop:n",
        help="Re-run the comparison across values of one input (repeatable), e.g. "
             "--sweep years=5,10,20 or --sweep condo.value_growth_rate=0:0.04:5; a cost line "
             "by its name, --sweep 'house.other_recurring_costs.property_tax.annual_amount=3000,6000'; "
             "prints per-point verdicts and where the cheapest option flips; rides --json as 'sweeps'",
    )
    parser.add_argument(
        "--decompose",
        nargs="?",
        const=_DECOMPOSE_AT_NUM_SIMS,
        default=None,
        metavar="N",
        help="Which risk decides it. The spread register prices N futures of the "
             "block's own (N defaults to simulation.num_sims), the level register "
             "the first min(N, 2000) of them, and the reversal register reads the "
             "run's own simulation.num_sims paths whatever N is. What each figure "
             "means: docs/reference/API_CONTRACT.md, the decomposition block",
    )
    parser.add_argument(
        "--break-even",
        action="append",
        default=[],
        metavar="KEY|KEY=lo:hi",
        help="Solve one input for the value where the two priced options' total PVs cross, "
             "with the tie-band edges around it (repeatable), e.g. --break-even rent.monthly_rent "
             "or --break-even condo.initial_value=300000:900000; needs exactly two options; "
             "beside --sweep the threshold is re-solved at every sweep point ('across'); "
             "rides --json as 'break_evens'",
    )
    parser.add_argument(
        "--break-even-done",
        action="append",
        default=[],
        metavar="KEY[,KEY...]",
        help="Keys earlier calls of this answer broke even on (repeatable): the "
             "'[next call] break even:' lines leave them out",
    )
    parser.add_argument(
        "--crash-panel",
        type=str,
        default=None,
        metavar="'drop=d1,...;year=y1,...;recovery=r1,...[;jump=j]'",
        help="Price stated one-time drops in the home's value, each a conditional row "
             "with its central line and its futures, e.g. --crash-panel "
             "'drop=0.10,0.20;year=1,9;recovery=permanent,full:5,share:0.5:7'; every "
             "field but jump is required; jump adds a rate to the first renewal; rides "
             "--json as 'crash_panel'. What each figure means: "
             "docs/reference/API_CONTRACT.md, the crash_panel block",
    )
    args = parser.parse_args()

    # `hde --decompose config.yaml`: an optional value takes the next token
    # whatever it is, so the config path arrives HERE and the positional is
    # left empty. A whole number is the path count; anything else, with no
    # config given, is the config and the flag was bare. With a config given
    # as well, a whole number in the config's place means the two were swapped,
    # and anything else is a malformed count; each gets its own error.
    if isinstance(args.decompose, str):
        token = args.decompose
        if re.fullmatch(r"[+-]?[0-9]+", token):
            args.decompose = int(token)
        elif args.config is None:
            args.config, args.decompose = token, _DECOMPOSE_AT_NUM_SIMS
        elif re.fullmatch(r"[+-]?[0-9]+", str(args.config)):
            # `--decompose config.yaml 300`: the count landed where the config
            # goes. Naming the config as a bad count misdiagnoses it.
            parser.error(f"argument --decompose: the path count goes right after the "
                         f"flag — --decompose {args.config} {token}, or {token} "
                         f"--decompose {args.config} — and {token!r} is in its place")
        else:
            parser.error(f"argument --decompose: invalid int value: {token!r}")

    if args.print_schema:
        import json as _json
        from .input_schema import input_schema
        print(_json.dumps(input_schema(), indent=2))
        return 0

    if args.print_anchors:
        import json as _json
        from .serialization import anchors_to_dict
        print(_json.dumps(anchors_to_dict(), indent=2, ensure_ascii=False))
        return 0

    if args.refresh_plan:
        import datetime as _dt
        import json as _json
        from .serialization import refresh_plan
        if args.refresh_plan_as_of is None:
            as_of = _dt.date.today()
        else:
            try:
                as_of = _dt.date.fromisoformat(args.refresh_plan_as_of)
            except ValueError:
                print(f"Error: --refresh-plan-as-of must be an ISO date "
                      f"(YYYY-MM-DD), got {args.refresh_plan_as_of!r}", file=sys.stderr)
                return 1
        plan = refresh_plan(as_of)
        print(_json.dumps(plan, indent=2, ensure_ascii=False))
        # A figure that has lapsed is a registry the engine can no longer stand
        # behind, so the surface REFUSES rather than reporting success. A figure
        # still in force is information: a gate that went red for the three
        # months before an edition is published, with nothing to fetch, would be
        # a red that means nothing.
        if plan["lapsed_anchors"]:
            print(f"REFUSING: {plan['lapsed_anchors']} anchored figure(s) are past "
                  f"their validity date as of {plan['as_of']} — the registry states "
                  f"figures their own sources say have changed.", file=sys.stderr)
            return 3
        return 0

    if args.config is None:
        print("Error: config path required (or use --print-schema / --print-anchors "
              "/ --refresh-plan)", file=sys.stderr)
        return 1

    # The run itself is `hde.run.run_pipeline` (the --json document is
    # `hde.run.run_document`); this surface parses the flags, reads the YAML,
    # reads the clock, and renders what the run returns.
    run_options = dict(
        sweeps=args.sweep,
        break_evens=args.break_even,
        decompose=args.decompose is not None,
        decompose_paths=(None if args.decompose in (None, _DECOMPOSE_AT_NUM_SIMS)
                         else args.decompose),
        crash_panel=args.crash_panel,
        break_even_done=args.break_even_done,
        monte_carlo=not args.no_monte_carlo,
        deterministic=not args.no_deterministic,
        read_back_only=bool(args.read_back),
    )

    # The refusals the FLAGS alone decide, taken before the config is read or
    # anything is priced (the run takes them again, for callers that skip
    # this surface).
    try:
        check_options(decompose=run_options["decompose"],
                      decompose_paths=run_options["decompose_paths"],
                      deterministic=run_options["deterministic"],
                      read_back_only=run_options["read_back_only"])
        parse_crash_panel(args.crash_panel)
    except RunRefused as e:
        print(e, file=sys.stderr)
        return 1

    # Validate config path
    config_path = Path(args.config)
    if not config_path.exists():
        print(f"Error: Configuration file not found: {args.config}", file=sys.stderr)
        return 1

    # Read the configuration: the mapping the run takes.
    import yaml as _yaml
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            raw = _yaml.safe_load(f)
    except Exception as e:
        print(f"Error loading configuration: {e}", file=sys.stderr)
        return 1
    if raw is None:
        print("Configuration error: Empty configuration file", file=sys.stderr)
        return 1
    # The story and its plots draw no wait: refused on the config's own key,
    # before anything is priced or printed, as the flags alone refuse above.
    story_flag = "--story" if args.story else "--plots" if args.plots else None
    if story_flag is not None and isinstance(raw, dict) and "wait" in raw:
        from .story_plots import WAIT_REFUSAL
        print(f"Error: {story_flag} {WAIT_REFUSAL}", file=sys.stderr)
        return 1
    if story_flag is not None and isinstance(raw, dict):
        from .story_plots import AT_HOME_REFUSAL, at_home
        if isinstance(raw.get("rent"), dict) and at_home(raw["rent"]):
            print(f"Error: {story_flag} {AT_HOME_REFUSAL}", file=sys.stderr)
            return 1

    # Warnings print to stderr as the run gathers them, so --quiet and piped
    # stdout stay clean; the same list rides the --json document. The wall
    # clock is read here, at the edge.
    today = datetime.date.today()
    try:
        run = run_pipeline(raw, today=today,
                           on_warning=lambda w: print(f"[warning] {w}", file=sys.stderr),
                           **run_options)
    except RunRefused as e:
        print(e, file=sys.stderr)
        return 1
    spec, prior, warnings = run.spec, run.prior, run.warnings
    det_result, mc_result, verdict = run.det, run.mc, run.verdict
    decomposition, crash_panel = run.decomposition, run.crash_panel
    sweeps, break_evens = run.sweeps, run.break_evens
    read_back, read_back_short = run.read_back, run.read_back_short

    # Output results. --read-back keeps stdout to the block alone, so a caller
    # that wants only the lines to carry does not have to parse them out.
    if args.json and not args.read_back:
        print(dumps(document(run)))
        # plots/story still render below when requested
    elif args.read_back:
        pass  # the block below is the whole of stdout
    elif args.quiet:
        # Print summary line only: the totals, then the report's own verdict
        # sentence (three states; a disagreement names both figures).
        if det_result is not None:
            parts = []
            if det_result.condo is not None:
                parts.append(f"Condo: {money(det_result.condo.total_pv)}")
            if det_result.house is not None:
                parts.append(f"House: {money(det_result.house.total_pv)}")
            if det_result.rent is not None:
                parts.append(f"Rent: {money(det_result.rent.total_pv)}")
            sentence = verdict_line(verdict)
            print("  ".join(parts) + (f" | {sentence}" if sentence else ""))
        elif mc_result is not None:
            parts = []
            if mc_result.condo is not None:
                parts.append(f"Condo MC mean: {money(mc_result.condo.summary.mean)}")
            if mc_result.house is not None:
                parts.append(f"House MC mean: {money(mc_result.house.summary.mean)}")
            if mc_result.rent is not None:
                parts.append(f"Rent MC mean: {money(mc_result.rent.summary.mean)}")
            print("  ".join(parts))
    else:
        # Print full report — requires deterministic results
        if det_result is not None:
            report = format_text_report(det_result, mc_result, spec.simulation, spec.economic,
                                        spec=spec, prior=prior, raw=raw)
            print(report)
        elif mc_result is not None:
            # MC-only mode: build a minimal det result placeholder to satisfy signature
            from .models import ComparisonDeterministicResult
            empty_det = ComparisonDeterministicResult()
            report = format_text_report(empty_det, mc_result, spec.simulation, spec.economic,
                                        spec=spec, prior=prior, raw=raw)
            print(report)

    if args.plots:
        if det_result is None:
            print(
                "Note: --plots needs the deterministic run; re-run without "
                "--no-deterministic to render the story plots.",
                file=sys.stderr,
            )
        else:
            from .story_plots import render_decision_story

            try:
                saved = render_decision_story(
                    spec, det_result, mc_result, prior=prior, out_dir=args.plots,
                )
            except Exception as e:
                print(f"Error rendering story plots: {e}", file=sys.stderr)
                return 1
            # Under --json stdout is the document; status lines go to stderr
            # (round-6 evaluation: a saved `--story --json` output did not parse).
            status_out = sys.stderr if (args.json or args.read_back) else sys.stdout
            for path in saved:
                print(f"Saved plot: {path}", file=status_out)

    # The block goes under the verdict the report just printed, and before the
    # threshold lines, in the same channel the other opt-in surfaces use (a
    # flag the user asked for is not suppressed by -q, exactly as --sweep is
    # not). Silence is the empty string, so a refusal is the only thing that
    # can print here besides the block.
    if decomposition is not None and not args.json and not args.read_back:
        from .decomposition_text import format_decomposition
        rendered = format_decomposition(decomposition)
        if rendered:
            print(f"\n{rendered}")

    if crash_panel is not None and not args.json and not args.read_back:
        from .crash_panel import format_crash_panel
        print(f"\n{format_crash_panel(crash_panel, paths=spec.simulation.num_sims)}")

    if sweeps and not args.json and not args.read_back:
        from .sweep import format_sweep
        for sweep_result in sweeps:
            print(format_sweep(sweep_result))
    if break_evens and not args.json and not args.read_back:
        from .break_even import format_break_even
        for be_result in break_evens:
            print(format_break_even(be_result))

    if args.story:
        if det_result is None:
            print(
                "Note: --story needs the deterministic run; re-run without "
                "--no-deterministic to render the story package.",
                file=sys.stderr,
            )
        else:
            from .story_page import render_story_package

            try:
                package = render_story_package(
                    spec, det_result, mc_result, prior=prior,
                    out_dir=args.story,
                    command=f"uv run hde {args.config} --story {args.story}",
                    warnings=warnings,
                )
            except Exception as e:
                print(f"Error rendering story package: {e}", file=sys.stderr)
                return 1
            status_out = sys.stderr if (args.json or args.read_back) else sys.stdout
            for path in package["act_images"]:
                print(f"Saved plot: {path}", file=status_out)
            print(f"Story written: {package['report']}", file=status_out)
            print(f"Story written: {package['story']}", file=status_out)

    # LAST, so the lines to carry are the last thing on the screen. Under --json
    # stdout stays the document alone and `assumptions.read_back` carries them;
    # --quiet asked for one line and gets one, unless --read-back overrides.
    if read_back and (args.read_back or not (args.json or args.quiet)):
        from .serialization import READ_BACK_HEADER
        print(READ_BACK_HEADER if args.read_back else f"\n{READ_BACK_HEADER}")
        for line in (read_back_short if args.read_back == "short" else read_back):
            print(line)

    return 0


if __name__ == "__main__":
    sys.exit(main())
