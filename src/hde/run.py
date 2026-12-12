"""
The run pipeline: one parsed config mapping in, the `--json` document out.

`run_document` is what `hde <config> --json` prints, as a function: it takes
the mapping the YAML parses to (no path, no file IO), the opt-in blocks the
CLI's flags ask for, and the date the run reads as today, and returns the
document. `run_pipeline` is the same run with its intermediate results kept
(the spec, the prior, the deterministic and Monte Carlo results, the verdict,
every block, the read-back lines), which the CLI's text, `--read-back`,
`--story` and `--plots` surfaces render; `document` turns one into the other.
One assembly, so no surface re-implements the run and drifts from it.

Every refusal the CLI prints raises `RunRefused`, whose message is the CLI's
exact stderr line. A renewal-rate path file that changes during the run
raises `RatePathsChanged`, as before, for the caller to catch once around
everything.
"""

import copy
import datetime
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from .config import (
    ConfigValidationError, affordability_warnings, all_warnings, load_config_dict,
    single_path_run, uncertainty_source_warnings,
)
from .deterministic import compute_deterministic
from .market_scenario import ScenarioPriorError
from .models import InputError, compute_verdict
from .monte_carlo import run_monte_carlo
from .unpriced import unpriced_warnings

# A demographic prior enters the Monte Carlo only: a run that skips it shows
# the deterministic line alone, and says so rather than let the prior's
# presence in the echo read as its presence in the numbers (2026-09-04).
PRIOR_WITHOUT_MONTE_CARLO = (
    "market_scenario prior acts only in Monte Carlo — this run shows the "
    "deterministic line alone (the prior's drift is not in it)"
)

# Its sibling for a renewal-rate path file: the deterministic case prices the
# file's central row, and the other rows are drawn only in the Monte Carlo.
RATES_WITHOUT_MONTE_CARLO = (
    "renewal_rates draws only in Monte Carlo — this run prices the central row alone"
)


class RunRefused(Exception):
    """A run the engine refuses. `str(e)` is the exact line the CLI prints to
    stderr before exiting 1; `warnings` holds the warnings the run had already
    gathered when it stopped (the CLI has printed them as they came)."""

    def __init__(self, message: str, warnings: Sequence[str] = ()):
        super().__init__(message)
        self.warnings = list(warnings)


@dataclass
class RunResult:
    """One run, every intermediate kept. Which blocks were ASKED for is part
    of the result: the document carries a block because its option was given,
    whatever the block holds."""
    spec: Any
    raw: Dict[str, Any]
    prior: Any
    warnings: List[str]
    det: Any = None
    mc: Any = None
    verdict: Any = None
    decomposition: Any = None
    sweeps: List[Dict[str, Any]] = field(default_factory=list)
    break_evens: List[Dict[str, Any]] = field(default_factory=list)
    # rev-r16 S2: the keys earlier calls of this answer broke even on
    break_even_done: List[str] = field(default_factory=list)
    crash_panel: Optional[Dict[str, Any]] = None
    read_back: List[str] = field(default_factory=list)
    read_back_short: List[str] = field(default_factory=list)
    asked_sweeps: bool = False
    asked_break_evens: bool = False
    asked_decompose: bool = False
    asked_crash_panel: bool = False


def check_options(*, decompose: bool = False, decompose_paths: Optional[int] = None,
                  deterministic: bool = True, read_back_only: bool = False) -> None:
    """The refusals the options alone decide, taken before anything is
    priced: each would otherwise run the whole Monte Carlo first and then
    refuse, or — under the read-back — compute the decomposition and print
    none of it, since stdout is then the read-back block alone."""
    if not decompose:
        return
    # The sample-size override is the ASSEMBLER's figure (it is consumed at
    # compute time); this layer only refuses a value that cannot be a path
    # count rather than passing it on.
    if decompose_paths is not None and decompose_paths < 1:
        raise RunRefused(f"Error: --decompose takes a path count of 1 or more, got "
                         f"{decompose_paths}")
    if not deterministic:
        raise RunRefused("Error: --decompose needs the deterministic run — the block is "
                         "priced against the central case; re-run without "
                         "--no-deterministic")
    if read_back_only:
        raise RunRefused("Error: --decompose is not part of the read-back — --read-back "
                         "prints the read-back lines alone, so this run would price the "
                         "decomposition and show none of it. Run --decompose without "
                         "--read-back: the block prints in the text, or rides --json "
                         "as 'decomposition'")


def parse_crash_panel(text: Optional[str]):
    """The crash panel's grid, read before anything is priced: `(grid,
    refusal)`. A grid without the grid's shape is a usage error (RunRefused),
    while a grid the panel refuses (a drop, recovery or row count out of
    range) comes back as the refusal, printed in place of the block while the
    run goes on."""
    if text is None:
        return None, None
    from .crash_panel import CrashPanelRefusal, parse_grid
    try:
        return parse_grid(text), None
    except CrashPanelRefusal as e:
        return None, e
    except ValueError as e:
        raise RunRefused(f"Error: {e}") from e


def run_pipeline(
    raw: Dict[str, Any],
    *,
    today: datetime.date,
    sweeps: Sequence[str] = (),
    break_evens: Sequence[str] = (),
    break_even_done: Sequence[str] = (),
    decompose: bool = False,
    decompose_paths: Optional[int] = None,
    crash_panel: Optional[str] = None,
    monte_carlo: bool = True,
    deterministic: bool = True,
    read_back_only: bool = False,
    on_warning: Optional[Callable[[str], None]] = None,
) -> RunResult:
    """Run one config mapping. `sweeps` and `break_evens` are the CLI's
    `--sweep` / `--break-even` argument strings; `decompose` asks for the
    decomposition block, at `decompose_paths` futures or, with None,
    `simulation.num_sims`; `crash_panel` is the `--crash-panel` grid string.
    `read_back_only` is the CLI's `--read-back`: the crash panel then prices
    no row, since only its refusal and its one line are printed. Each warning
    is passed to `on_warning` as it is gathered, in the run's order. `raw` is
    not mutated."""
    check_options(decompose=decompose, decompose_paths=decompose_paths,
                  deterministic=deterministic, read_back_only=read_back_only)
    crash_grid, crash_refusal = parse_crash_panel(crash_panel)

    def emit(warning: str) -> None:
        if on_warning is not None:
            on_warning(warning)

    # The loader builds from its own copy: `raw` is kept as the YAML parsed,
    # because the sweeps and thresholds re-run the loader on copies of it and
    # the financing line solves the 20%-down price through the same loader.
    try:
        spec = load_config_dict(copy.deepcopy(raw))
    except ConfigValidationError as e:
        raise RunRefused(f"Configuration error: {e}") from e
    except Exception as e:
        raise RunRefused(f"Error loading configuration: {e}") from e
    unlisted = unlisted_keys(raw, spec, break_evens)
    if unlisted:
        raise RunRefused(UNLISTED + ", ".join(unlisted)
                         + " (each as user, assistant or anchor:<name>)")

    # The demographic prior is loaded ONCE here (the prior-vs-constant
    # mismatch hard-fails inside load_scenario_prior and surfaces as a clean
    # refusal) and reused by the run, the plots and the story.
    prior = None
    if spec.market_scenario is not None:
        from .monte_carlo import _load_prior_if_any
        try:
            prior = _load_prior_if_any(spec)
        except ScenarioPriorError as e:
            raise RunRefused(f"Error: {e}") from e

    # Warnings (audit U2 coherence + the time-anchor staleness guard + anchors
    # used past their validity date): surface, never refuse. The clock is
    # `today`, read by the caller at its edge; `raw` reaches the price ceiling.
    warnings = all_warnings(spec, prior, current_year=today.year, run_date=today, raw=raw)
    if not monte_carlo and spec.market_scenario is not None:
        warnings.append(PRIOR_WITHOUT_MONTE_CARLO)
    if not monte_carlo and spec.renewal_rate_paths is not None:
        warnings.append(RATES_WITHOUT_MONTE_CARLO)
    for warning in warnings:
        emit(warning)

    def add(warning: str) -> None:
        warnings.append(warning)
        emit(warning)

    def refuse(message: str) -> RunRefused:
        return RunRefused(message, warnings)

    done = searched_before(raw, break_even_done)
    result = RunResult(spec=spec, raw=raw, prior=prior, warnings=warnings,
                       break_even_done=done,
                       asked_sweeps=bool(sweeps), asked_break_evens=bool(break_evens),
                       asked_decompose=decompose, asked_crash_panel=crash_panel is not None)

    # Typed refusals (bad prior file, mode composition, direct-construction
    # violations) come back as RunRefused, no traceback.
    try:
        if deterministic:
            result.det = compute_deterministic(spec)
            # Warnings that need the result (affordability breaches) join the
            # same channel.
            for warning in affordability_warnings(result.det):
                add(warning)
            from .series import money_left_warnings, saving_warnings
            for warning in money_left_warnings(spec, result.det):
                add(warning)
            if spec.wait is not None:
                # The wait's own: the rate it opens at, then a saving larger
                # than the room it sits in.
                for warning in result.det.wait_central.warnings:
                    add(warning)
                for warning in saving_warnings(spec, result.det):
                    add(warning)
        if monte_carlo:
            result.mc = run_monte_carlo(spec)
            if result.mc.wait_paths is not None:
                from .wait import never_reached_warning
                never = never_reached_warning(spec, result.mc.wait_paths)
                if never is not None:
                    add(never)
    except (ConfigValidationError, InputError, ScenarioPriorError) as e:
        raise refuse(f"Error: {e}") from e
    det, mc = result.det, result.mc

    # The decision, computed ONCE here: the source echo's warning needs it (a
    # Monte-Carlo verdict resting on uncertainty inputs the user never stated),
    # and the document serializes this same object. Before the sweeps, so the
    # story package's `warnings=` list carries the warning too.
    if det is not None:
        result.verdict = compute_verdict(
            det, mc,
            years=spec.simulation.years,
            discount_rate=spec.simulation.discount_rate,
            single_path=single_path_run(spec),
        )
        for warning in uncertainty_source_warnings(spec, det, result.verdict):
            add(warning)

        # The dimensions this RUN does not price, measured on its own numbers
        # (docs/specs/2026-09-21-unpriced-dimensions.md §6: this channel, this
        # position — after the verdict, beside the decisiveness provenance).
        # Silent whenever nothing qualifies, which is the design's own guard
        # (§5): a line that cannot come out silent is a disclaimer, not a
        # measurement.
        for warning in unpriced_warnings(spec, det, raw, lender=True):
            add(warning)

    # Which risk decides it (docs/specs/2026-09-22-which-risk-decides-it.md).
    # Silent unless asked: no flag, no stream built, no draw consumed (§8
    # case 1). The ESTIMATORS live behind one seam, `hde.decomposition_run`
    # (spec §0.1 item 17); this layer passes on what that seam returns and
    # decides none of §8's refusals, which are judgments about data the
    # assembler is the only thing that sees.
    if decompose:
        # A build that carries the surface without the estimators REFUSES here
        # rather than printing an empty block: a flag that comes out silent
        # because half the feature is missing is the cheap all-clear this repo
        # treats as the cardinal failure.
        try:
            from .decomposition_run import decompose as _decompose
        except ImportError as e:
            # ONLY the seam's own absence is a refusal. An ImportError raised
            # from inside a landed `decomposition_run` is a real defect, and
            # reporting it as "not in this build" would be a wrong diagnosis
            # of someone else's bug.
            if getattr(e, "name", None) != "hde.decomposition_run":
                raise
            raise refuse("Error: --decompose needs the decomposition estimators "
                         "(hde.decomposition_run), which this build does not carry — the "
                         "surface is here, the registers are not") from e
        # `paths` is passed ONLY when the caller gave one (§0.1 item 16).
        extra = {} if decompose_paths is None else {"paths": decompose_paths}
        try:
            result.decomposition = _decompose(spec, det=det, mc=mc,
                                              verdict=result.verdict, raw=raw, **extra)
        except (ConfigValidationError, InputError, ScenarioPriorError) as e:
            raise refuse(f"Error: {e}") from e
        # A check inside the block that cannot pass comes back as the block's
        # refusal (§0.1 item 58), so no exception is caught here as a failed
        # check.

    # Parameter sweeps (flip points) — through the same loader and verdict rule.
    sweep_specs = []  # (key, values) pairs; a break-even re-solves at each
    if sweeps:
        from .sweep import one_sided_sweep_warning, parse_sweep, run_sweep
        for sweep_arg in sweeps:
            try:
                key, values = parse_sweep(sweep_arg)
            except ValueError as e:
                raise refuse(f"Error: {e}") from e
            result.sweeps.append(run_sweep(raw, key, values, monte_carlo=monte_carlo))
            # the sweep's own (deduped) grid, so a break-even re-solved "across"
            # it does not repeat itself at a collapsed integer point
            sweep_specs.append((key, result.sweeps[-1]["values"]))
            # A placeholder swept in one direction only tests half the guess.
            one_sided = one_sided_sweep_warning(raw, key, result.sweeps[-1]["values"])
            if one_sided is not None:
                add(one_sided)

    # Break-evens (threshold questions) — same loader, deterministic line.
    if break_evens:
        from .break_even import parse_break_even, solve_break_even, solve_break_even_across
        for be_arg in break_evens:
            try:
                key, lo, hi = parse_break_even(be_arg)
                solved = solve_break_even(raw, key, lo, hi, prior=prior)
                from .answer_tables import tied_ladder
                tied = tied_ladder(raw, key)
                if tied is not None:
                    solved["moves_with"] = [tied]     # judge12 J3: one figure, one chain
                # Beside a sweep, the threshold is re-solved at every sweep point
                # ("the rent threshold at 0% and at 2% growth" in one call).
                across = [solve_break_even_across(raw, key, lo, hi, skey, vals)
                          for skey, vals in sweep_specs if skey != key]
                if across:
                    solved["across"] = across
                result.break_evens.append(solved)
            except ValueError as e:
                raise refuse(f"Error: {e}") from e

    # The crash panel (docs/specs/2026-10-03-crash-stress-panel.md): priced on
    # the base config beside the sweeps and thresholds, re-solving neither.
    # Under the read-back only its refusals and its one line are needed, so no
    # row is priced there.
    crash_line = None
    if crash_panel is not None:
        from .crash_panel import (CrashPanelRefusal, apply_jump, check_panel, grid_to_dict,
                                  read_back_line, refused_panel, run_crash_panel)
        if crash_refusal is not None:
            result.crash_panel = refused_panel(crash_refusal)
        elif read_back_only:
            try:
                check_panel(spec, crash_grid)
                result.crash_panel = {"grid": grid_to_dict(crash_grid,
                                                           apply_jump(spec, crash_grid.jump)[1]),
                                      "refused": None}
            except CrashPanelRefusal as e:
                result.crash_panel = refused_panel(e, crash_grid)
        else:
            try:
                result.crash_panel = run_crash_panel(spec, crash_grid, monte_carlo=monte_carlo)
            except (ConfigValidationError, InputError, ScenarioPriorError) as e:
                raise refuse(f"Error: {e}") from e
        if result.crash_panel["refused"] is None:
            crash_line = read_back_line(result.crash_panel["grid"])

    # The read-back block (2026-09-04): the lines an honest answer must carry,
    # assembled by the engine in one order rather than gathered by hand from
    # four surfaces. Built here, after the sweeps and thresholds, so the same
    # list rides the document and the CLI's text block.
    from .serialization import read_back_lines
    read_back_kw = dict(warnings=warnings, verdict=result.verdict, det=det, prior=prior,
                        break_evens=result.break_evens, sweeps=result.sweeps, raw=raw)
    if crash_line is not None:
        read_back_kw["crash_panel"] = crash_line
    result.read_back = read_back_lines(spec, **read_back_kw)
    # The short block (2026-09-05): the gist shape's paste — warnings, source
    # lines, decisiveness, and one closing line counting what the full block
    # adds. Both ride the document; `--read-back short` prints this one alone.
    result.read_back_short = read_back_lines(spec, short=True, **read_back_kw)
    return result


def document(result: RunResult) -> Dict[str, Any]:
    """The `--json` document of one run."""
    from .serialization import (
        assumptions_to_dict, det_to_dict, engine_version, mc_to_dict, verdict_to_dict,
    )
    assumptions = assumptions_to_dict(result.spec, result.prior, result.raw)
    assumptions["read_back"] = result.read_back
    assumptions["read_back_short"] = result.read_back_short
    doc = {
        "engine_version": engine_version(),
        "warnings": result.warnings,
        "assumptions": assumptions,
        "verdict": verdict_to_dict(result.verdict),
        "deterministic": det_to_dict(result.det) if result.det is not None else None,
        "monte_carlo": mc_to_dict(result.mc) if result.mc is not None else None,
    }
    if result.spec.wait is not None and doc["verdict"] is not None:
        # The tie headline's figure (spec A.11): null unless it fires, and the
        # key absent on a run with no wait.
        from .wait import tie_rent_gap
        doc["verdict"]["rent_gap_pv"] = tie_rent_gap(result.spec, result.det, result.verdict)
    from .series import series
    charted = series(result.spec, result.det, result.mc)
    if charted is not None:
        doc["series"] = charted
        if result.spec.wait is not None and result.det is not None:
            from .series import attach_stress_shares
            attach_stress_shares(charted, result.spec, result.det, result.raw)
    if result.asked_sweeps:
        doc["sweeps"] = result.sweeps
    if result.asked_break_evens:
        doc["break_evens"] = result.break_evens
    if result.asked_decompose:
        from .serialization import decomposition_to_dict
        doc["decomposition"] = decomposition_to_dict(result.decomposition)
    if result.asked_crash_panel:
        doc["crash_panel"] = result.crash_panel
    if result.det is not None:
        # The answer's table (judge round 7), on every run that prices two
        # plans since the friend's voice (2026-12-09): every answer opens on it.
        from .ranking import ranking
        ranked = ranking(result.spec, result.det, result.verdict, result.mc is not None,
                         raw=result.raw, break_evens=result.break_evens or ())
        if ranked is not None:
            _next_call(result, ranked)
            doc["ranking"] = ranked
    if charted is not None or "ranking" in doc:
        # Last, so a sweep or break-even this call ran can cover a warning.
        from .series import buy_now_option
        from .warning_notes import warning_notes
        doc["warning_notes"] = warning_notes(doc, buy_now_option(result.spec))
    return doc


def _next_call(result: RunResult, ranked: Dict[str, Any]) -> None:
    """judge11 C2: the calls that fill the cells this one left empty, each
    one "[next call] break even: …" line (`ranking.next_call`), at the
    connector's cap a call. While one is pending a losing line that says no
    guess could flip the answer is held back: it counts this call's only.
    The keys earlier calls searched (`break_even_done`, rev-r16 S2) are not
    named again: without them the second call re-listed the first's. A call
    after another never says "None…" (judge12 J2: D's second call said it
    after the first found a guess that flips it) and calls its finds the
    other guesses."""
    from .answer_tables import LOSING_NONE, LOSING_OTHER, LOSING_SOME, NEXT_CALL, next_call
    from .connector_work import Limits
    searched = [*(result.break_evens or ()), *({"key": k} for k in result.break_even_done)]
    # rev-r17 L1: beside a sweep each key is re-solved at every point, so a
    # batch fits the joint cap: keys x (points + the base run)
    caps = Limits()
    points = sum(len(s.get("values") or ()) for s in result.sweeps or ())
    size = caps.break_evens if not points else max(
        1, min(caps.break_evens, caps.break_even_solves // (points + 1)))
    calls = next_call(result.raw, ranked["numbers"], searched, size)
    ranked["next_call"] = [NEXT_CALL + ", ".join(keys) for keys in calls]
    losing = ranked.get("losing_line") or ""
    if (calls or result.break_even_done) and losing.startswith(LOSING_NONE):
        ranked["losing_line"] = None
    elif result.break_even_done and losing.startswith(LOSING_SOME):
        # judge12 J2: after another call, its guesses are the other ones
        ranked["losing_line"] = LOSING_OTHER + losing[len(LOSING_SOME):]


UNLISTED = "Refused: a sources block lists every figure the table prints; not listed: "


def searched_before(raw: Any, given: Sequence[str]) -> List[str]:
    """The keys earlier calls broke even on (`break_even_done`, rev-r16 S2),
    each entry split on commas as a [next call] line prints them (rev-r17
    B1: a comma string was one unknown key, so nothing was left out). A key
    no break-even here could search is refused by name, as `break_even`
    refuses one: typed in the config, or a key with a default bracket."""
    from .answer_tables import _typed
    from .break_even import default_bracket
    keys = [part.split("=", 1)[0].strip() for entry in given for part in str(entry).split(",")]
    keys = [k for k in dict.fromkeys(keys) if k]
    unknown = []
    for key in keys:
        if isinstance(raw, dict) and _typed(raw, key) is not None:
            continue
        try:
            default_bracket(raw, key)
            known = isinstance(raw, dict) and (key.count(".") == 0 or key.split(".")[0] in raw)
        except Exception:
            known = False
        if not known:
            unknown.append(key)
    if unknown:
        raise RunRefused("Refused: break_even_done names a key no break-even here could search: "
                         + ", ".join(unknown) + " (give the keys the [next call] lines named)")
    return keys


def unlisted_keys(raw: Any, spec: Any, break_evens: Sequence[str] = ()) -> List[str]:
    """judge11 C3, rev-r16 B2: under any `sources` block, a typed figure the
    answer's table would print as "no source given" (C: the stay, the saving
    years and the TFSA read as nobody's). Read before the run from the same
    rows the table builds, the keys this call breaks even on among them;
    and (rev-r17 S2) a typed figure or switch that would get a row once
    listed (`row_when_listed`, the row builder's own predicate), read key
    by key. A run with one
    plan prints no table. A typed figure the table never prints is no one's
    in the fine print only (`unattributed`): silence is reported, never
    inferred."""
    from .answer_tables import _typed, row_when_listed, source, table_rows
    from .sources import attributable_keys
    if not isinstance(raw, dict) or not isinstance(raw.get("sources"), dict) \
            or not raw["sources"]:
        return []
    if sum(isinstance(raw.get(o), dict) for o in ("house", "condo", "rent", "wait")) < 2:
        return []
    rows = table_rows(spec, raw, [k.split("=", 1)[0].strip() for k in break_evens])
    # per key, not per row: a row can speak for a typed key it was not told
    # the source of ("my guess: you didn't say" on a typed first home)
    held = [k for row in rows for k in row["keys"]]
    # rev-r17 S2: and a figure or switch whose row comes only from being listed
    rowed = held + [k for k in attributable_keys(raw)
                    if k not in held and row_when_listed(spec, raw, k) is not None]
    # only a typed key can be "no source given": an untyped one is never
    # looked up (its default would re-enter the loader for nothing)
    return list(dict.fromkeys(k for k in rowed if _typed(raw, k) is not None
                              and source(spec, raw, k) == "no source given"))


def dumps(node: Any, indent: int = 2) -> str:
    """JSON as the doors print it (the CLI's `--json`, the connector's
    document), `indent` spaces deep, but with every array of numbers (or
    nulls) on one line: the longest wait's series at 40 years prints in 3,425
    bytes so, against 5,885 one figure to a line (measured 2026-12-06).
    Parses back to what `json.dumps(node)` parses back to: the node is first
    taken through JSON itself, so tuples, non-string keys and the float forms
    are JSON's own."""
    node = json.loads(json.dumps(node, ensure_ascii=False))

    def encode(value: Any, depth: int) -> str:
        inner, outer = " " * (indent * (depth + 1)), " " * (indent * depth)
        if isinstance(value, dict) and value:
            items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {encode(v, depth + 1)}"
                     for k, v in value.items()]
            return "{\n" + ",\n".join(items) + "\n" + outer + "}"
        if isinstance(value, list) and value and not all(
                v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))
                for v in value):
            items = [inner + encode(v, depth + 1) for v in value]
            return "[\n" + ",\n".join(items) + "\n" + outer + "]"
        return json.dumps(value, ensure_ascii=False)
    return encode(node, 0)


def run_document(
    raw: Dict[str, Any],
    *,
    today: datetime.date,
    sweeps: Sequence[str] = (),
    break_evens: Sequence[str] = (),
    break_even_done: Sequence[str] = (),
    decompose: bool = False,
    decompose_paths: Optional[int] = None,
    crash_panel: Optional[str] = None,
    monte_carlo: bool = True,
    deterministic: bool = True,
) -> Dict[str, Any]:
    """The `hde <config> --json` document for one parsed config mapping.

    `raw` is the mapping the YAML parses to (no path is read here; a config's
    own `market_scenario.path` / `renewal_rates.path` keys still name files,
    resolved against the working directory). `today` is the date the run
    reads as today (anchor validity, the prior's time anchor). The options
    are `run_pipeline`'s. Raises `RunRefused` with the CLI's exact message."""
    return document(run_pipeline(
        raw, today=today, sweeps=sweeps, break_evens=break_evens,
        break_even_done=break_even_done, decompose=decompose,
        decompose_paths=decompose_paths, crash_panel=crash_panel,
        monte_carlo=monte_carlo, deterministic=deterministic,
    ))
