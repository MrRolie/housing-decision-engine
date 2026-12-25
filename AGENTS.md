# Housing Decision Engine — AGENTS.md

Canonical operational rules for this repo. Claude reads this first.

## What This Repo Is

Present value comparison engine for housing decisions: rent vs condo vs house.
Extends to employment cash flow modeling and real estate market scenario analysis.
Two doors onto one run (`hde.run`): the `hde` CLI plus the repo-local skill
`.claude/skills/hde/`, for Claude Code with a shell — `--json` for agents,
`--print-schema` for the input contract, `--print-anchors` for provenance — and the
connector (`hde-connector`, a remote MCP server behind the `connector` extra), for a
person in Claude or ChatGPT with no shell (surface doctrine, `CLAUDE.md`).

## Scope

A shipped product: other people run it with their own Claude, on their own numbers.
Nothing here places trades or moves money — it computes present-value comparisons from
parameters you supply.

## What kind of system this is (the artifact boundary)

This engine is an ARTIFACT, not a habitat: it is operated by people whose context this
repo will never see, with nobody who built it present when it runs. Five things follow,
and they bind every change.

1. **Every load-bearing contract lives in this repo's own bytes** — `--print-schema` for
   input, `--print-anchors` for provenance, `--json` for agents, the read-back block for
   the answer, `docs/reference/` for the contract, and the skill at `.claude/skills/hde/`
   for the flow (`src/hde/answer_flow.md` for the connector's, which has no skill). Nothing a correct answer depends on may live in a maintainer's memory,
   notes or habits: none of that exists at use time.
2. **Stability outranks velocity at the shipped edge.** Users take a tagged release; the
   development tree moves underneath them.
3. **The engine fails safe with nobody stewarding it.** A surface that cannot verify warns
   or refuses in its own output — a stale anchor says so on the run that used it, an
   unmatched figure says no source agrees — and no surface tells the user to go ask a
   person.
4. **Scaffolding built for developing the engine is not the product.** `docs/plans/`
   and `docs/research/` are a build record kept for contributors; nothing
   on a user's path may depend on them, and conveniences built for this repo's own work do
   not ship.
5. **The quality bar is "correct for a stranger's Claude, cold"** — never "correct for
   whoever built it".

## Package layout

```
src/hde/            # Core engine (Python package): the module map is in
                    #   docs/reference/ARCHITECTURE.md; a module it does not list
                    #   (closing, wait, series, connector, …) says its role in its docstring
tests/              # pytest suite (fixtures/ holds the golden ScenarioPrior and the
                    #   uncertainty surface: a config wiring every stochastic channel
                    #   at once, with its Monte Carlo block pinned)
examples/           # Example YAML scenario configs + ordered walkthrough (README.md)
docs/
  specs/            # Design docs (incl. the provenance-remediation citation table)
  plans/            # Implementation plans
  reference/        # ARCHITECTURE (figure glossary), API_CONTRACT, CONFIG_SCHEMAS, DEV_NOTES
  research/         # Research records
  story/            # Living showcase: six-act PNGs + STORY.md + report.txt
  archive/notebooks/# Deprecated Jupyter notebooks
```

## Consumer layers

This repo serves TWO consumer layers, and every output surface is designed for both:

1. **Agents and other systems** — the `hde` CLI (`--json`) and the Python
   library. Typed inputs/outputs, deterministic, seeded. demoflow consumes the actuarial
   package through this layer's discipline.
2. **A person using Claude as the interface** — anyone deciding their own rent/buy/house
   question in conversation, with their own Claude and their own numbers. The CLI, the
   YAML scenario and the read-back block ARE that surface; the skill is how Claude drives
   them. With no shell (Claude or ChatGPT on the web or a phone), the connector serves
   the same run and read-back, and the document cut to fit a chat client (whole on
   request).

Binding design constraint: anything emitted by this engine must be **person-readable** —
a number that cannot be explained to the layer-2 consumer in one paragraph does not ship.
Both layers are built, and layer 2's reader is a stranger: the constraint is that every
emitted number explains itself to someone who has never read this file.

## Entry points

```bash
# CLI (the registered surface)
uv run hde --print-schema                                   # input contract
uv run hde --print-anchors                                  # provenance registry
uv run hde --refresh-plan                                   # what expires, what to re-read, where (exit 3 if lapsed)
uv run hde <config.yaml> [--no-monte-carlo] [--quiet] [--json] [--story DIR]

# The connector (remote MCP, settings from HDE_CONNECTOR_* environment variables)
uv run --extra connector hde-connector                      # 127.0.0.1:8000/mcp

# Tests
uv run --extra dev python -m pytest -q

# A user's session: launch Claude Code in the repo root and ask the housing question;
# the `hde` skill dispatches to the commands above (see CLAUDE.md).
```

## Development setup

```bash
uv sync --extra dev
./scripts/test-all.sh          # CANONICAL full-suite check (hde + demoflow) — run this before any PR
uv run python -m pytest        # hde suite ONLY: root testpaths excludes demoflow/tests/ (a separate uv project)
uv run hde examples/basic_config.yaml
```

`demoflow/` is a self-contained uv project (own env, own tests); the repo-root `pytest` never
runs it. `scripts/test-all.sh` runs BOTH suites and fails if either fails — it is the canonical
full-suite invocation.

## Key design decisions (stable)

- **ComparisonSpec** is the single input bundle for all engines — replaces the old `(condo, house, sim, econ)` 4-tuple. All options (condo, house, rent, income) are Optional; at least one of condo/house/rent must be present.
- **3-way comparison** — rent, condo, house are all first-class options. Rent PV books the renter's capital exactly like the buyer's, charged at year 0 and credited at the horizon; dropping the charge biases every verdict toward renting (formulas: `invested_capital_pv` and `invested_dp_benefit_pv` in `docs/reference/ARCHITECTURE.md`).
- **Affordability layer** — `IncomeParams` + `PayDropEvent` produce per-year housing-cost/income ratios returned as the `affordability` block of `--json`.
- **Deterministic + Monte Carlo** run as separate engines; deterministic is the sanity check, MC is the uncertainty surface.
- **The uncertainty machinery has a regression surface** — `tests/fixtures/uncertainty_surface.yaml` wires every stochastic channel and its Monte Carlo block is pinned. A fully stochastic config never goes in `examples/`. Why, and how to read a failure: the docstring of `tests/test_uncertainty_surface.py`.
- **YAML config** is the input contract — scenarios are files, not code. `load_config_dict` returns `ComparisonSpec`.
- **Pure functions** throughout — no global state, seeded RNG for reproducibility.
- **MC numpy arrays** never cross a surface boundary; only `MonteCarloSummary` scalars + `prob_X_cheapest` are serialized.
- **Breakdown keys** centralized as `CONDO_BREAKDOWN_KEYS`, `HOUSE_BREAKDOWN_KEYS`, `RENT_BREAKDOWN_KEYS` frozensets.
- **Anchors survive their author** — a dated figure is refreshed only through `hde --refresh-plan` and `anchors.REFRESH_PROCEDURE`, the one home of how. Never give a grouped anchor a date of its own. Spec: `docs/specs/2026-09-22-anchor-refresh-path.md`.
- **Anchors doctrine** — `src/hde/anchors.py` is the single source of truth for every bias-critical engine default (the rates, thresholds and shock hyperparameters that shape a verdict; structural knobs such as `num_sims` and the zero vols are not anchored, by design). An uncited entry is a defect (`AnchorError` at import); re-anchoring requires a `replaces` note; a live URL requires `retrieved_on`. `tests/test_anchors.py` is generative: every anchor is wired to a dataclass default or declared consumed elsewhere, and every key the assumptions echo can emit resolves to an anchor. Examples cite sources inline or mark values `illustrative`; the `defaults_applied` echo carries citation tags; `--print-anchors` and the `assumptions` JSON block expose the full records.
- **One verdict** — `models.compute_verdict` (MC probability floor 0.65, else 5% tie band; both anchored) is consumed by the story headline, the text report and `--json`. No surface computes its own margin.

## Design history

Design docs and their amendments are in `docs/specs/`. The connector renders from `hde.run` and never assembles a run of its own: `docs/specs/2026-12-05-connector.md`.

## Do not

- Add geographic tax rules beyond what the registry cites. Property tax stays a
  reference table the user's own bill is checked against, never applied; income tax
  is the anchored 2026 Québec and Ontario brackets, applied ONLY through the opt-in
  top-level `tax:` block (2026-09-05, `docs/specs/2026-09-05-tax-treatment.md`) —
  no other province's schedule is guessed (the user types `tax.marginal_rate`)
- Add mortgage *optimization* / refinancing / variable-rate modeling (out of scope). NOTE: mortgage amortization + terminal equity ARE modeled as of S4a (2026-06-08); the rent-vs-buy DCF is leveraged.
- Add dependencies on private or unpublished repos — this is standalone personal tooling
