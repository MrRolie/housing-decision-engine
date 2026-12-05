# Mortgage renewal risk — design

**Status:** slice 1 APPROVED and in build (2026-09-21). Slice 2 direction ruled, see §11.

## 1. Why

The engine prices a 25-year amortization at one rate for its whole life. A Canadian
five-year fixed renews four times, and the renewal rate is the biggest buy-side risk a
buyer carries; today it cannot reach the answer at all. Not the refinancing/variable-rate
*optimization* `AGENTS.md` excludes: a renewal is a contractual reset at term end.

## 2. Today's contract, cited

- `pv.mortgage_payment(principal, rate, term_years)` returns ONE level annual payment `M`
  over the whole `mortgage_term_years` `A` — the schema's *amortization* term
  (`input_schema._NOTES["condo"]["mortgage_term_years"]`), not the Canadian rate contract.
- `deterministic._financing_pv` prices `mortgage_pv = pv_annuity(M, dr, min(N, A))` and
  `balance_N = pv.outstanding_balance(loan, rate, A, N, M)`.
- `deterministic._annual_costs_for_option` holds that `M` while `year <= mort_term`: the
  affordability ratio never steps.
- `monte_carlo._simulate_condo_pv_once` and `_simulate_house_pv_once` import that same
  `_financing_pv`: the financing leg is identical on every path; only `terminal_value` varies.
- `deterministic._effective_growth_rate` composes `econ.inflation_rate` onto
  growth/escalation/return inputs ONLY; `mortgage_rate` and `discount_rate` are used as
  entered (`input_schema._NOTES["economic"]["mode"]`, echoed by
  `serialization.format_assumptions`).

## 3. Inputs

| Key | Section | Note |
|---|---|---|
| `mortgage_renewal_years` | condo, house | int: the RATE contract's length — the Canadian "term", not `mortgage_term_years` (the amortization). Absent ⇒ today's numbers plus a warning. |
| `mortgage_renewal_rates` | condo, house | float **or** list of effective-annual rates in order; a scalar applies to every renewal, a short list carries its last forward, and a list LONGER than the ladder's renewal count is refused (2026-09-21) — the surplus entries would be priced nowhere, and the natural off-by-one is one rate per five-year BLOCK when the first entry is the rate at the first RENEWAL. `required_if` `mortgage_renewal_years` is present. |
| `simulation.renewal_rate_vol` | simulation | float: rate-points σ per renewal (slice 2). |

No default, **no `ANCHORS` entry**: no defensible forward path exists, and inventing one
breaches the honesty markings of `docs/specs/2026-09-01-provenance-remediation-design.md` §2.
The scalar form matters: `sweep.with_value` sets one dict leaf.

Touch points: `config._CONDO_KEYS` / `_HOUSE_KEYS` / `_SIMULATION_KEYS`
(`_reject_unknown_keys` refuses unlisted keys); `input_schema._NOTES`;
`config.single_path_run`, which must count `renewal_rate_vol` or a renewal-only run is
stamped single-path, losing Act 3 and `mc_floor`.

## 4. Re-amortization

One pure helper: `pv.renewal_schedule(loan, rates, renewal_years, amortization_years)` →
segments `(start_year, rate, payment, opening_balance)`.

- Segment `k` spans years `kT+1 … min((k+1)T, A)` over remaining amortization `A − kT`.
- `M_k = mortgage_payment(B_k, r_k, A − kT)` — re-solved over the REMAINING amortization,
  Canadian convention.
- `B_{k+1} = outstanding_balance(B_k, r_k, A − kT, T, M_k)` — pass remaining amortization and
  years-into-segment, or the `year >= term_years → 0` branch zeroes the balance early.
- Segments exist only for `kT < A` strictly: `mortgage_payment` raises on `term_years <= 0`.

Four consumers, re-deriving nothing: `_financing_pv`
(`mortgage_pv = Σ_k pv_single(pv_annuity(M_k, dr, len_k), dr, kT)` over segments starting
before `N`, `len_k` truncated at `N` — today's `min(N, A)` cap; `balance_N` from the segment
holding `N`); `_annual_costs_for_option` (per-year `M_k`, so the affordability ratio steps at
renewal); `story_plots._cumulative_cost_curves`, whose docstring forbids re-deriving the
math; `OptionResult.principal_year1` unchanged.

## 5. Real vs nominal

Renewal rates are quoted, contractual, nominal — `mortgage_rate`'s class — so they are used
as entered in both modes and `_effective_growth_rate` never touches them; real mode prices
the schedule at nominal rates against a real discount rate, as today's single rate is. The
real-mode warning must name the payment it quotes (now "the year-1 payment") (until 2026-12-05).

## 6. Assumptions, provenance, warnings

- **Assumptions** (`serialization.format_assumptions`): a `{name} renewals:` line — term
  length, a row per segment (start year, rate, payment), and the first renewal's payment
  change in dollars and percent.
- **Provenance:** `--print-anchors` unchanged. Every renewal rate is a STATED figure — a
  scenario, not a forecast — and the `renewals:` line names whose from the source echo
  (2026-09-21): the user's own only where `sources:` declares the key `user`, the
  assistant's where it declares `assistant`, and otherwise the line says the read-back
  cannot tell whose it is, rather than overriding the echo's own sentence.
  2026-10-01: the loader refuses an `anchor:` declaration on `<option>.mortgage_renewal_rates`
  at any figure, naming the key — today's contracted rate is no forecast of a renewal rate,
  so an assistant's flat path at it is declared `assistant`.
- **Warnings** (`config.coherence_warnings`): no `mortgage_renewal_years` on a mortgage block
  — renewal risk not modelled, the rate held for the whole amortization though a Canadian
  fixed term is at most five years; renewal rates below `mortgage_rate` — biases the verdict
  toward buying; a renewal term at or past the amortization — inert. A FOURTH condition
  (2026-09-21): a ladder whose first renewal falls past `simulation.years` prices nothing,
  so declaring the keys must NOT silence the not-modelled warning — it is replaced by one
  naming the first renewal's year and the horizon. The bias warning is measured on the PV
  of the ladder the run PRICED against the same mortgage held at `mortgage_rate`, not on
  the declared rate list: carry-forward and the horizon both make the declared list a
  different path from the priced one, and reading it let a rate the run never reached
  silence a true warning. Every surface that prints the ladder — the `renewals:` line,
  `assumptions.mortgage_renewals`, the `conventions:` clause, the real-mode affordability
  clause (until 2026-12-05) and the Act 2 sentence — marks or drops what the horizon did not reach.
  A FIFTH (2026-09-21) names the LIST's own ambiguity: one rate per renewal is what the
  engine reads, one rate per five-year block is the other natural reading, and where the
  two give the same count (a horizon that is a whole number of terms, shorter than the
  amortization) nothing refuses. The tell is a first entry repeating `mortgage_rate`,
  which makes the first renewal step by nothing. Warned, never refused: holding the
  contract rate through the first renewal is a real thing to model.
  `config.affordability_warnings` already reports post-renewal breaches.

## 7. `--sweep` and `--break-even`

`--sweep house.mortgage_renewal_rates=0.03:0.08:6` gives the flip point on the renewal rate,
through the same loader and verdict rule; add `mortgage_renewal_years` to `sweep.INT_KEYS`.
`--break-even house.mortgage_renewal_rates=0.02:0.12` solves the rate at which the buy side
stops winning; a rate key is not in `break_even._MONEY_KEYS`, so the `lo:hi` bracket is
required; `solve_break_even_across` re-solves it at every sweep point.

## 8. Story

Act 2 — `story_plots.plot_act2_the_race`: the paid curve kinks at each renewal, and the
sentence in `story_page._act_sentences` gains the year and size of the first step. Act 3
widens when the channel lands; no new act.

## 9. Test plan

- `tests/test_financing_oracle.py`: a pinned schedule against an external calculator;
  invariants — segment principal sums to the loan, balance monotone non-increasing and zero
  at `A`, one segment reproducing `mortgage_payment` to the cent.
- Equal-rate identity: every renewal at `mortgage_rate` reproduces today's `mortgage_pv` and
  `balance_N` exactly.
- Absence invariant: with no renewal key, totals, breakdowns and plot bytes are unchanged
  (`tests/test_deterministic.py`, `tests/test_story_plots.py`; byte-stability, `CLAUDE.md`).
- Refusals: renewal keys without a mortgage block, `mortgage_renewal_years <= 0`, a negative
  rate, an empty rate list, either renewal key alone, and (2026-09-21) MORE RATES THAN THE
  LADDER RENEWS — the refusal names the count typed, the count the ladder has and the
  entries that would be dropped.
- Horizon (2026-09-21): a run whose horizon ends before the first renewal, asserting the
  warning that says the ladder priced nothing; a horizon landing INSIDE a segment rather
  than on a boundary, asserting the equal-rate identity and the year-by-year oracle there —
  every laddered case at `years: 20` with a 5-year term lands on a boundary, so the
  truncation arm went unexercised.
- Two invariants that a wrong payment must not slip past (2026-09-21): the zero-at-`A`
  check steps the LAST year by hand, because `outstanding_balance` returns 0 for any year
  at or past its term; the principal sum accumulates from an independent loop, because
  re-calling `outstanding_balance` telescopes by construction. The absence invariant is
  pinned to totals captured from the PRE-CHANGE engine, not to a second run of this one.

## 10. Smallest shippable slice

Deterministic only: the two option-level keys, `pv.renewal_schedule`, its four consumers, the
assumptions line, the warnings, Act 2. `--sweep` and `--break-even` arrive free, re-entering
through `load_config_dict`.

Deliberately left out: the Monte Carlo channel (`simulation.renewal_rate_vol`: one draw per
renewal, cumulative, clamped at zero since `_financing_pv` refuses a negative rate); any
renewal-rate anchor or forward curve; mean reversion and `_correlated_z`-style coupling to
the inflation shock; variable- and trigger-rate products; prepayment penalties and break
costs; the qualifying-rate stress test; the Fisher split in real mode.

## 11. Ruling 2026-09-21 — two surfaces, one engine

The renewal rate reaches the answer two ways, and the choice between them was settled rather
than left open:

- **The product gets a ladder.** A user states the renewal path, or a short list of them, and
  sees what each does. That is §3's `mortgage_renewal_rates` exactly as designed: the user's
  own figure, no forecast, no anchor, and the honesty contract's "no source for" line carries
  any rate an assistant supplied. A household can reason about "what if I renew 200 basis
  points higher"; it cannot reason about a calibrated diffusion, and a number nobody chose is
  not a number anyone should act on.
- **The study gets a fitted process.** Renewal rates drawn from a mean-reverting short-rate
  model calibrated to published Canadian series, so the question "how large is renewal risk
  next to price risk" has a distribution behind it rather than a scenario. This supersedes
  §10's "deliberately left out" line for mean reversion: it is now planned work, not excluded
  work. The ladder stays the default surface; the process is opt-in.

Sequencing: slice 1 (the ladder, §10) ships first and alone. The process arrives with the
price-diffusion channel, because a rate distribution is only worth having
beside a price distribution — comparing one risk against a constant is comparing it against
zero.

What does NOT change: no renewal-rate anchor ships with the ladder, because no defensible
forward path exists for a user's own scenario. The fitted process is a MODEL with stated
calibration and a stated window, which is a different claim from an anchored figure and must
be labelled as one wherever it prints.
