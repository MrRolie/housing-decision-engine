# Rent N years, then buy; money left each month; the casual answer

Status: implemented on the `wait` option's branch. The first part states the problem and the decisions; the
appendix holds the mechanism. Module references name where a mechanism lives; claims the design did not check
against the code are marked *unverified*. "Changes after the first trials" at the end records what the first
cold trials of the answer changed.

# Design

## The problem

The question: buy now while the payments would be tight, or rent a few more years while saving and buy later?
The engine cannot answer it today:

- it has no delayed purchase: every owned option buys at year 0;
- it has no per-year figures to chart;
- it has no figure for "money left each month".

The answer is also written for a specialist. This design adds:

- a "rent N years, then buy" option;
- a money-left figure;
- two small chart series;
- a casual answer shape.

The honesty contract is unchanged. Nothing is invented, every number has a known source, and every warning
reaches the user.

## Two households

The design must serve both. The engine picks which figure the answer leads with, by the rule in A.4.

| | A, constrained | B, well funded |
|---|---|---|
| What binds | the monthly squeeze; cash near 20% of the price | neither; the trade-off is money tied up in the home against money invested |
| The answer leads with | money left each month, for buying now and for buying after the wait | the long-run cost gap, and what the cash tied up in the home would have grown to |
| Asked at intake | income and take-home pay; how long they'd wait and how much they'd save | how long they'd wait, if waiting is the question; nothing about take-home or saving |

An unstated monthly saving defaults to the amount owning would cost above renting, so the monthly budget is the
same either way. With the down payment at buy-now's share, the comparison measures timing.

## Money left each month (definition)

Money left each month = monthly take-home pay − housing cash costs.

- **Housing cash costs** are the mortgage payment, fees, maintenance, property tax and insurance, and one-off
  repairs in their year; for a renter, the rent and the renter's own costs.
- **The planned saving is part of that room, not subtracted from it.** The answer says "of which you'd put aside
  $Z".
- **Take-home pay is the user's own figure.** The engine cannot compute it honestly.
- **It is shown in today's dollars.**

## The answer shape

Superseded on 2026-12-09 by the friend's voice, `docs/specs/2026-12-09-friend-voice.md`, which holds the reply's order and the engine fields it quotes. The shape that stood here (rebuilt after judge round 7, 2026-12-08) is in this file's history.

## Behaviour changes

- **Minimum down payment** (a later slice, once it has a source). Canada's tiered minimum (5% of the first $500k,
  10% above, no insurance at $1.5M or more) replaces the engine's flat 5%. Some buy-now scenarios that run today
  will be refused.
- **Mode.** A financed "wait" runs in nominal mode only. The engine already measures real mode overstating a
  mortgage's cost.
- **Fine print.** The full read-back becomes on-request instead of always pasted.
- **Flip points.** With "wait" present, a break-even reports where the cheapest of every option changes: the
  crossings of every pair are solved, and each side of the run's own region names the nearest value where the
  cheapest changes, to which option, and by how much at a named value past it.

## Decisions

- **Savings short at year N:** the household keeps renting and saving, and buys in the first later year the savings
  allow. A future that never gets there before the end keeps renting, and the answer says how many did. If the
  best guess itself never gets there, the engine refuses the run and states the monthly saving that would.
- **Headline when buying now and waiting tie:** "Buying, now or later, beats renting by at least $X; now against
  later is too close to call." (X is the smaller of the two gaps, hence "at least".) It replaces the verdict
  sentence wherever that sits. Otherwise the verdict as is.
- **Down payment at purchase:** buy-now's down-payment share of the price, plus an optional buffer. The buffer
  (0 by default) must be saved too before buying, but it stays invested, so the loan matches buying now's.
- **Uncertainty:** the assistant may propose swings, labelled. The headline and its "decisive" call come from the
  best guess only; the swings show as "if prices swing".
- **Money left** counts the planned saving inside it.
---

# Appendix: design detail

## A.1 Shape: a fourth option, derived and never typed twice

**Decision.** A top-level block `wait:` adds a fourth option, `wait`. It buys the property of the owned block it
names, in the same run and the same world as the other options.

**Why not a flag on `house`.** A purchase-year flag would replace buy-now. The question needs buy-now, wait and
rent-forever priced on the same paths and ranked by the one verdict (`models.py`; AGENTS.md "One verdict").

**Why not a fourth simulator.** After year N the delayed buyer owns the same house, in the same calendar, as the
buy-now owner, so every non-financing flow is identical. The option is built from per-year flows the owned option
and the rent option already compute on that path, plus a loan opened at k. A new module `wait.py` holds one pure
function for the central line and every path:

`price_wait(owned_flows, rent_flows, portfolio_growth, plan, closing) -> (total_pv, WaitRecord)`

Owner costs in year N+j therefore escalate N+j years from today. Re-calling the owned functions with
`years = H − N` is rejected: the escalating loops are `deterministic.py` and and
`monte_carlo.py`.

**Input** (in `--print-schema`):

- `years` (N): 1 ≤ N ≤ `years` − 1.
- `option`: `house | condo`. It defaults to the one owned block, and is refused when two are present and it is
  unnamed.
- `monthly_saving`: dollars, or `cost_gap` (the default).
- `mortgage_rate`: optional; its `sources:` entry is `user` or `assistant`, never `anchor:`.
- `buffer`: dollars in today's money, default 0, carried at inflation; it raises the purchase target only (A.3).

**Requires:**

- a `rent:` block;
- the named owned block;
- `all_cash` or a premium schedule, so both buy paths share one minimum-down rule. An unset schedule on a financed
  option defaults to `mortgage_insurance: auto` when a province is set (it charges nothing at 20% down or more),
  named in the read-back as a default; an explicit `none` is refused;
- for a financed wait, `economic.mode: nominal`. Real mode is refused, citing the measured bias at
  `config.py`: $63,848 against $159,580 on a $650k house.

## A.2 Saving while renting

- **The year-0 pile, D0,** is `rent.invested_down_payment` (`deterministic.py`). Beside a wait it must be typed
  or derived from `tax.renter_capital`: left unset it would default to 0, so `load_wait` refuses, naming buy-now's
  total year-0 cash (down payment plus closing costs, the schema's like-for-like) as the figure; a typed 0 (saving from nothing) stays legal.
- **`cost_gap`** sets year t's saving (t ≤ k, the purchase year of A.3) to max(0, buy-now cash outlay − renter cash outlay), both from
  `_annual_costs_for_option` (`deterministic.py`).
  - **One convention:** the saving is derived and charged in the run's dollars of year t (nominal for any
    financed wait), undeflated, and discounted at the run's rate like every other flow.
  - **It is the central line's schedule,** fixed in advance and defined for every year to H. A path saves it
    until its own k, so a path buying later than the central k keeps saving on that same schedule.
  - **Under `cost_gap`, money left after the saving equals buy-now's money left** in years where owning costs more
    than renting (the saving is max(0, …)); the read-back says so only for those years.
- **Savings are outlays,** charged in their year's present value. The pile compounds at the renter's return
  (`deterministic.py`) and is not charged again at purchase. Dropping the charge would repeat the
  missing-outlay defect AGENTS.md records.
- **The saving counts the same for every option** (item 3, ruled 2026-12-08). The wait is charged what its
  own saving of years 1..k (k the path's purchase year, H when it never buys) would earn a renter,
  compounded at the gross return to H, sheltered and untaxed, with the FHSA contributions actually made and
  their refunds, the FHSA haircut at the retirement rate at H. `savings_pv` is that renter's pile at H,
  discounted; a wait that never buys equals keep renting; the saving's size moves the wait only through
  when it buys. Under `cost_gap` too: both are monthly money, valued alike in all three options.

## A.3 The purchase at year N

**Price.** The value at the end of year N, on the track whose year-H figure is the sale:

- Monte Carlo: `terminal_value` (`monte_carlo.py`, house and condo), never the lagged
  `house_value`.
- Central line: `V0·(1+g)^N`, times M(N) under a crash hazard (`deterministic.py`).

**The purchase year k.** The target at year t is buy-now's down-payment share of the price at t,
plus the buffer, plus the cash closing costs at t (`closing_at`). k is the first year t ≥ N, t ≤ H − 1, in which the
pile covers the target. k = N wherever the pile covers the target at N.

**N against k, everywhere in this spec.** N is the plan: the `wait.years` key and its range, the first year a
purchase may happen, "short at N", `prob_late`, the rate warning's N+1 (A.5 and test 7's warning clause),
test 16's "N to N + 1", and tests 1, 2 and 6. Every other N that names the purchase or what
follows it (the price, closing, the loan and its rate, the end of rent and the start of owner flows, saving and
compounding up to the purchase, owner events, the stretch, the table, the Total, tests 3, 4 and 8, and test 7's
rate clause) means k on
that path. Saving continues each year until k; a path that never buys saves and rents through H.

**Down payment.** Buy-now's down-payment share of the price at k. The buffer raises only the target: it stays in
the pile with the rest, invested and credited at H. The wait's loan-to-value therefore equals buy-now's.

An all-cash buy-now makes the wait all-cash.

**Closing at the then-price.** Today the loader derives closing costs once, from the raw dict
(`config.py`, `land_transfer_tax.py`, `mortgage_insurance.py`). Instead, the loader resolves the
schedules once into a `ClosingTerms` record: the transfer-tax schedules, the premium schedule, `first_time_buyer`,
the user's own closing costs, and the province. One pure call,
`closing_at(terms, price, *, pile=None, down=None, additions=0.0) -> (down, cash_costs,
financed_premium, records)` serves them all (both given is refused). An all-cash config passes neither `pile` nor
`down`; a config with `cash_available` passes `pile` (down = pile − cash costs, the premium tax lowering
the down payment, `mortgage_insurance.py`); a config with `down_payment` passes it as `down`, and its cash costs
include the premium tax (`config.py` relies on the asymmetry). `additions` (FHSA refunds, HBP) join after
the costs are netted (`config.py`). The wait passes `down` = buy-now's share of the price at k, so
the buffer never enters the down payment and the premium tax is paid in cash from the pile. Dollar closing costs
carried at inflation go in through a copy of `terms`.

- **Transfer tax:** today's brackets on the then-price. Under nominal mode that means frozen brackets, and the
  read-back says so.
- **Premium:** its tier is read on the then-LTV, with the tax paid in cash (`mortgage_insurance.py`).
- **The user's dollar closing costs** are carried at inflation. `purchase_costs_rate` applies to the then-price.
- **The first-time-buyer rebate** applies at N.

**Mortgage.** The amortization runs from N+1, with an annual level payment (`pv.py`). Equity at H is the
sale × (1 − selling cost) − the N-loan's balance (`deterministic.py`).

**Total.**

wait = D0 + Σ_{t≤k} PV(rent, renter's lines and events, savings_t) + Σ_{t>k} PV(owner's non-financing flows) +
PV(k-loan payments) − PV(equity_H) − PV(invested excess at H)

k per path; on a path that never buys, the rent terms run to H and the pile is credited at H. That case is priced
by `price_wait`; the central-line refusal (A.4) sits outside it, in the loader.

The horizon, discount rate and mode are the other options'.

**Events.**

- Owner events in years ≤ N are the seller's and are dropped.
- Later owner events keep buy-now's year and cost on that path.
- Renter events in years ≤ N are kept.
- The condo reserve's offsets after N carry over.

## A.4 The minimum down payment, shortfall, stretch

**The tiered rule (shipped 2026-12-09).** Canada's minimum down payment is anchored as `down_payment.minimum`
(FCAC, "How much you need for a down payment", Table 1, page dated 2025-10-15): 5% of the first $500,000, 10% of
the portion above it, 20% of a price of $1.5 million or more. The table lists $1.5 million in two rows; its "or
more" is read as deciding it. It applies as two rulings:

- **Buying now** below the minimum is refused, naming the minimum, its share of the price, and the cash (or
  `down_payment`) that reaches it, beside the 95% loan-to-value cap.
- **Buying later** puts down `max(buy-now's share, the minimum at the year-k price)`; a financed wait runs in
  nominal mode only, so the year-k price is that year's dollars. When the minimum binds, the `wait purchase:`
  read-back line and `ranking.wait_down_line` say so. The wait is never refused for it: the larger down payment
  joins its target.

Price sweeps and break-evens past a minimum the down payment misses gain refused grid points. Those are recorded
under "refused". A break-even searches outward from the run's own value to each refusal edge, bisected and printed
whole (rev-r11 B1, B2: the search stopped at the last accepted grid point, and once short of the run's own price);
the reason names the refusal just past each end (L2), and a plain line whose last stretch reaches an end names it
("…, up to $797,526, where buying now needs more cash."). Between two reads of one call the steps re-read the
middle wherever the totals bend at a step (S2: buying now clearly cheapest on $684k–$697k went unseen).

**Shortfall.**

- **Short at N:** the purchase moves to k > N (A.3), on the central line and on each path alike. The read-back
  names the central k and, when it is later than N, the pile at N, the target and the gap.
- **Never reached by H − 1:** on the central line the run is refused, quoting the pile at H − 1, the target, the
  gap, and the solved monthly saving that reaches it at N. A Monte Carlo path that never reaches it keeps renting to
  H; `prob_never` is reported and warned when above 0. (The wait's loan-to-value is at most buy-now's, which already
  loaded, so `_rate_for` cannot raise here.)
- **The target is buy-now's share, not the legal minimum.** Buying earlier with less down would change leverage
  as well as timing.

**Stretch** (engine figures; they choose the lead). For buy-now at year 1 **and** wait at the central k + 1, each
block carries:

`{year, housing_share, threshold, insured, premium, money_left}`

- `housing_share` is the gross housing cost share; null without a gross income.
- `binds` is true when either path's share is above `income.affordability_threshold` (0.32) or either path is
  insured.
- **The lead is money left** (household A, both paths' stretch named) when `binds` is true or the opening question
  named the monthly budget, and money left exists.
- **Otherwise the lead is B's two figures:**
  - the verdict's margin (`verdict.margin_pv`) in today's money;
  - `tied_up`, which is buy-now's year-0 cash and the renter's terminal value of that same capital at H
    (`deterministic.py`, `renter_terminal`), in today's dollars.

## A.5 The mortgage rate at N

The engine forecasts no rate. The wait loan reads the calendar rate path stated for buy-now: `mortgage_rate` for
the first term, then each `mortgage_renewal_rates` entry in force, the last carrying forward. It opens at the rate
in force in year k+1 (k per path) and renews every `mortgage_renewal_years`. `wait.mortgage_rate` overrides the opening rate.

A warning fires **whenever** the rate in force at N+1, the earliest any path can open its loan, is today's quote:
with no ladder, or with N+1 inside the first term. When the central k is later than N, the read-back also prints
the rate in force at the central k + 1. The read-back prints the rate used and whose figure it is.

## A.6 Tax

- **The year-0 pile's shares** compound k years under the renter's treatment (`tax_treatment.py`), with no
  FHSA rollover haircut, since that money is spent on the purchase. *Unverified* whether this needs a new argument.
- **Savings** compound untaxed (TFSA/FHSA assumed), and keep renting is counted with the same saving the
  same way, so this favours no option (item 3); the read-back says so.
- **Refused with `wait:`:**
  - `tax.fhsa.years_until_purchase > 0`;
  - `tax.hbp_withdrawal` (`tax_treatment.py`);
  - `tax.renter_capital.rrsp > 0`.
- **FHSA contributions during the wait** (judge round 6, item 6b, option ii: stated only). The stated
  `tax.fhsa.annual_contribution` goes in each wait year, moved out of the TFSA the saving joins, so it never
  exceeds it; the taxable account is not drawn on. The room (`FhsaRoom`, `tax_treatment.py`: the annual
  limit plus the carry-forward, within the lifetime limit, from today's balance) runs on what actually goes
  in (rev-r8 S1a). Each year's refund, at the marginal rate on what went in, joins the pile that year. Keep
  renting is counted with the same contributions and refunds, its FHSA haircut at the retirement rate at the
  horizon (item 3). With none stated, the wait prices none and the read-back says how to state one.

## A.7 Monte Carlo: one path, one market

The wait option takes no new draw. On each path it reads:

- the world (`monte_carlo.py`);
- the owned option's flows and value track, so the price at N and the growth after N are one path;
- the renter's escalation shock, reset year and events;
- the renter's per-year portfolio shocks (`monte_carlo.py`).

The trace is opt-in, switched on only by `wait:`. With `wait:`, the portfolio shocks are drawn whenever
`investment_return_vol > 0`, even when D0 = 0. Configs without `wait:` keep their draw order
(`monte_carlo.py`), and the goldens prove it. `prob_wait_cheapest` joins the argmin
(`monte_carlo.py`) and the verdict (`models.py`).

**Single-path runs** are the casual default when no uncertainty is set. In them, `prob_never`, the spread of k
and the price spread at k do not exist. A price runaway during the wait shows only through flip
points. The verdict uses the best-guess margin against the 5% band (`models.py`), which is
why the tie headline (A.11) exists.

## A.8 Hard-coded option sets

**Extended:**

- `ComparisonSpec` and the results and `compute_verdict` (`models.py`);
- the Monte Carlo ranking;
- `serialization.py`;
- `config.py` and `sources.py`;
- sweeps (`sweep.py`), where `wait.years` and `wait.monthly_saving` become sweepable.

**Break-even.** `_priced_options` (`break_even.py`) lists only condo, house and rent. It is extended to
name `wait`. With `wait:` present, break-even does not hit the two-option refusal: it solves every pair's
crossings with the one solver (`deterministic_boundaries`, which learns integer crossings for `wait.years`) and
reports where the cheapest of every option changes (`cheapest_changes`); the buy-now/wait pair's own crossing is
not carried. With an `income` block, each point that threshold quotes (a flip, or the end the cheapest holds to)
carries its affordability, the wait's included, as the pair's crossing and band edges did.
The purchase year k is an integer, so the gap jumps where k moves. `cliff_note` decides whether a crossing is a
jump by comparing `_financing_regime` (`break_even.py`), which reads only the owned options' insurance
tier; with `wait:` the compared regime adds the central k and the wait's premium tier at k. k comes from the run
at each probed point (the regime reads the run record, not only `load_at`, `break_even.py`), and
`_step_clauses` and `_band_interior_steps` compare `k` beside `tier`, with a note that names a purchase-year move;
beside a wait the probe runs at each flip, and says nothing about a tie band, since none is printed.

**Refused with `wait:`:** `--crash-panel` (`crash_panel.py`), `--decompose` (`decomposition_run.py`),
`--story`, `market_scenario`, `renewal_rates.path`.

*Unverified:* `unpriced.py`, `story_plots.py`.

**Refusals,** each quoting its figures:

- N outside [1, `years` − 1];
- no `rent:` block;
- no owned block, or an ambiguous `option`;
- an explicit `none` premium schedule on a financed option (an unset one defaults to `auto` when a province
  is set, A.1);
- a financed wait in real mode;
- a negative saving;
- a central line that never reaches the target by H − 1;
- the combinations in A.6 and above.

## A.9 Money left: the mechanism

- **Take-home** is a new key, `income.monthly_take_home`. `progressive_tax` (`tax_rates.py`) is bracket tax
  before credits, with no payroll deductions, so the engine cannot compute it.
- **It follows the income trajectory,** pay drops included (`deterministic.py`).
- **`annual_income` becomes optional** when take-home is given. Without gross, the share is null and
  `tax.marginal_rate` must be stated (`tax_treatment.py`).
- **Housing cash costs** are `_annual_costs_for_option` exactly. Closing costs at N come out of the pile.
- **The saving** is emitted as its own series, inside the room.
- **Display units are today's dollars:** year t is deflated by (1+inflation)^(t−1), matching the unescalated year
  1 (`deterministic.py`). This deflation is for display only; pricing stays in the run's dollars.

## A.10 The series (`--json`)

```
"series": {
  "money_left":  {"units": "$ a month, today's dollars", "years": [1..H],
                  "buy_now": [..], "wait": [..], "rent": [..], "of_which_saving": [..]},
  "wait_build":  {"units": "$, today's dollars", "years": [0..k],
                  "pile": [..], "price": [..], "target": [..], "twenty_target": [..],
                  "purchase": {"year": .., "down_share": .., "stays_invested": ..}},
  "wait_at_purchase": {"price_p5": .., "price_p50": .., "price_p95": .., "pile_p50": ..,
                       "year_p5": .., "year_p50": .., "year_p95": .., "prob_late": .., "prob_never": ..},
  "stretch": {"binds": .., "buy_now": {..}, "renting": {"saving": .., "left_to_live_on": .., "housing_share": .., "threshold": ..},
              "wait": {.., "buy_now_money_left": ..}},
  "tied_up": {"cash_year0": .., "grown_at_H": ..}
}
```

`wait_build` runs to the central k, so the chart's crossing of `pile` over `target` is the purchase; when
`twenty_down` buys later it runs on to k' (`target` still stops at k), and `twenty_target` is what a 20%-down
purchase needs each year (20% of the price, the buffer and the closing costs at that down payment), so the
pile crosses the dashed line in the variant's year (judge round 5). In
`wait_at_purchase`, `prob_late` is the share of paths with k > N and `prob_never` the share that never buy; the
price, pile and year percentiles are over the paths that buy.

**When each block appears:**

- `money_left`: only with take-home.
- `wait_build` and the `stretch.wait` block: only with `wait:`.
- `wait_at_purchase`: only when Monte Carlo ran with real uncertainty.
- Sweep and break-even rows carry no series.

**Keys and rounding.** No key collides with `DROP` (`connector_work.py`). Values are built rounded in
`run.document` (`run.py`), so every surface reads the same figures.

**Size.** The doors print with `indent=2` (`connector_work.py`), estimated at 6–7 KB for these series. Printing
numeric arrays on one line gives a measured 3,425 B at N = 39 with Monte Carlo, 3,689 B once renting's share and
the purchase block joined after the second trials, 3,862 B with `twenty_down` (A.16; pinned ≤ 3.8 KB), and 3,879 B once it named its year again (A.16's
second ruling), 3,909 B with its gap to buying now (judge round 5; pinned ≤ 3.9 KB), and 3,912 B once `twenty_pct` was renamed
`twenty_target`. The
connector spec measured 40.9–43.6 KB at every cap, already over its 30 KB target; the series may add only its
≤ 3.9 KB.

## A.11 The flow (`src/hde/answer_flow.md`)

**Intake: one message, at most four questions.**

1. The price and the city; how long they'd stay.
2. Rent now; cash toward a down payment, and the account it sits in (TFSA, RRSP or taxable).
3. *Only if waiting is in the question:* how many years. Also how much they'd save each month, asked only when
   question 4 is asked too; otherwise `cost_gap`.
4. *Only if the opening question names the monthly budget or stretch, or does not show cash clearly above 20% of
   the price:* income before tax, and take-home each month.

The same message names at most three assumed defaults, the ones that move the verdict: price growth, how long
they stay, and the mortgage rate people actually pay (the contracted rate, insured below 20% down, else uninsured;
the posted rate only as a ceiling), each by its anchor. The rest wait for the fine print. Each value the assistant types
is declared `assistant` in `sources:`, so "what I guessed" comes from the engine's echo.

**Wording.** Banned in the answer: anchor key names, "PV", "P(·)", "GDS", "Monte Carlo", "floor", "tie band".
A figure the assistant computes itself is labelled "my arithmetic", and no engine figure is; "at least" goes
only on a figure rounded down. The charts are drawn from `series`: the
skill's runner renders each to PNG in the folder the chat shows files from (`run.py chart --out`), every money-left
line drawn as steps (so buying later drops at its purchase), a line lying under buying now's labelled "same as
buying now", the legend under the plot, and the savings chart titled with the purchase ("buys at year k with X%
down; $Y stays invested", the share as the document carries it, two decimals, rounded once: the figure the financing warnings print); the connector writes no
files, so there, or when drawing fails, a four-row table (years 1, N, N+1, H) replaces them. Fenced lists of numbers are not charts.

**Warnings.** The document carries `warning_notes`, one per warning in its order: the answer section that
already states its figure (`stretch`, `flip`, `guessed` or `none`), decided from that run's own figures. The answer
gives the count in its heading ("N flags in all; the rest are above") and restates each warning it did not state above in everyday words from its own
text, keeping its figure and direction. The warning is the one home of its wording: a plain-line rewording carried
in the document was cut after its first review found four false or misleading lines. `read_back="full"` stays the default response, because the assistant
needs it; the verbatim paste is on request.

**Uncertainty.**

- Assistant-set uncertainty runs, labelled.
- The headline and decisiveness are the best-guess verdict. The engine already computes it
  (`config.py`), and it becomes the doors' headline whenever any uncertainty input is
  assistant-declared or unattributed. Otherwise the Monte Carlo verdict leads. The set is the one
  `sources.py` already uses (everything but assistant and unattributed, so `sweep` counts with user and
  anchor at a swept grid point). One predicate, `best_guess_leads`, decides it
  and is read by the doors and the tie headline alike.
- The Monte Carlo figures are reported as "if prices swing".
- **The uncertainty set has one home.** The key list is `sources.uncertainty_inputs`
  (`sources.py`), and `single_path_run` (`config.py`) reads it instead of keeping its own list.

**The tie headline.** Evaluated on the best-guess PVs only, every gap as a fraction of
|best PV| as `compute_verdict` does (`models.py`). It is considered only when `best_guess_leads`; when the
Monte Carlo verdict leads, that verdict leads as it is. It fires when all of these hold: the named owned option
and wait are the two cheapest; they sit within the 5% band of each other; renting is dearer than both, by more than
the band from each. Then the sentence "Buying, now or later, beats renting by at least $X; now against later is
too close to call" replaces the verdict sentence wherever it sits (after money left when that leads). X is
`verdict.rent_gap_pv`, a new engine figure: renting's PV minus the higher of the two buy PVs, in today's money.
It is emitted only when the headline fires (null otherwise), so it is positive whenever present. Since the
shape rebuild (2026-12-08) the answer no longer quotes the sentence: `ranking.lead` says the same from the bands. When renting is within the band of one buy option, the verdict leads as it is and the
answer names that renting is within 5% of it. In every other case the verdict leads as it is.

**The lead paragraph** (≤ 512 characters, `tests/test_connector_work.py`):

- it keeps "ONE message", "never invent" and "never a recommendation";
- it says warnings reach the user in everyday words and the read-back comes on request;
- the section "Before calling housing_compare" keeps its title (`connector.py`);
- the flow stays within 665 words (raised from 600 on 2026-12-07 for the round-3 items, then to 680 for the
  20%-down line's year and sign and renting's own money left in the lead, then to 700 on 2026-12-08 for the
  living-with-family intake clause only, `docs/specs/2026-12-08-living-with-family.md`, then to 735 for judge
  round 7's flow items; the shape rebuild brought it down to 665, the table rule and the engine's plain lines
  standing in for the lead's and the verdict's clauses; then to 700 for judge round 8's items 1 and 2, the
  rate with no quote named as a guess and an FHSA amount never given left out).

## A.12 The doors

**What changes:**

- the contract gains `wait` and `income.monthly_take_home`;
- `series` rides the default document;
- numeric arrays print on one line;
- the uncertainty rule (A.11);
- the flow text.

**What stays:**

- the three tools and their annotations;
- the caps (`connector_work.py`: num_sims, years, sweep points 3, break-even keys 5, keys × (sweep points + 1) 15, crash cells 1). Each
  `wait.years` grid point counts toward the sweep cap;
- the 30 s run limit. The wait's per-path cost is *unmeasured*, and a test at the caps decides it;
- `document="full"` equals `run_document`, compared through the one dump function;
- the skill's output equals the connector's (`tests/test_claude_skill.py`);
- no file reads or writes on the connector; the skill's `chart` command writes two PNGs beside the request.

## A.13 Tests, written first (each can fail)

1. **N = 0 identity** (`price_wait`, below the key's range): with zero saving, buy-now's financing and D0 equal to
   the year-0 target exactly, the wait total equals buy-now's to the cent, on the central line and every path.
2. **N = H identity** (`price_wait`, the never-buy branch, below the loader's refusal): the wait total equals
   rent-forever. With return = discount rate, any saving leaves it
   unchanged; removing the outlay charge turns this red. This does not hold for N < H.
3. **One market:** the price at N equals buy-now's value track at N on every path; a crash in a year ≤ N lowers it.
4. **Clock:** a tax line in year N+1 equals buy-now's year-N+1 amount.
5. **`closing_at`:** a knee or premium band crossed at N moves the figures exactly; the loader's year-0 figures
   equal `closing_at` for every example, through the `pile` mode for `cash_available` configs and the `down` mode
   for `down_payment` configs.
6. **Purchase year:** a pile one dollar short of the target at N buys at N + 1 (or the first year it covers it),
   and at the target buys at N; the target uses buy-now's share, so a pile above the legal minimum but below the
   share still waits. A central line short through H − 1 is refused with four figures. A path buying late reads the
   price at its own k and the rate in force at k + 1; paths that never buy report `prob_never`.
7. **Rate at purchase:** the loan opens at the ladder's rate for year k + 1 on each path; the warning fires
   whenever the rate for year N + 1 is today's quote. Its "the rate in force in year k + 1" clause needs a
   central purchase after N, which a real run reaches: the tight example with a 4-year first term, a ladder of
   [0.05], a saving of $900 a month and a $30,000 TFSA pile buys in year 4 with N = 3, so year 5 is past the
   first renewal (`tests/test_warning_notes.py`, `test_a_late_purchase_naming_the_users_rate_is_no_guess`). The
   constructed `_opening_doc` table pins the same rule across first-term lengths.
8. **Money left:** hand-computed for years 1 and N+1. The saving sits inside the room. In display units, a fixed
   payment falls. Absent without take-home.
9. **Stretch:** `binds` flips at the threshold ± ε on either path and on insurance. The share is null without
   gross.
10. **Series:** ≤ 3.9 KB at N = 39 (3,912 bytes measured with `twenty_down`, its `pv_vs_buy_now` and `twenty_target`, ruled 3.9 KB in
    judge round 5; 3.8 KB at 3,862 bytes before, ruled 2026-12-07); no `DROP` names; deleting `series` from the default document turns a test
    red.
11. **No new draws:** a config without `wait:` draws the same paths. Two deliberate changes moved
    captures, and nothing else did: an insured pile's premium tax is now charged at year 0 (4e81678; only
    `first_time_buyer_montreal` moves, its condo +$957 and the margin 3.3% → 2.8%, in its opted-out golden and
    its CLI captures), and every `--json` capture of the CLI pin prints each array of numbers on one line
    (5a33600; each parses to the same document). The uncertainty-surface golden is unchanged.
12. **Refusals both ways:** each fires, and widening it to an allowed neighbour turns a test red. That includes
    real mode on an all-cash wait, which stays allowed.
13. **Break-even with `wait:`:** `_priced_options` names `wait`, and the buy-now/wait pair is solved and named.
14. **The flow:** the lead is ≤ 512 characters, at most 665 words (735 until the shape rebuild, 2026-12-08), no "recommend". Outside pytest, one cold trial
    each for fixtures A and B, checked against the answer shape.
15. **Tie headline:** `rent_gap_pv` equals renting's PV minus the higher buy PV; the headline fires only when the
    buy pair ties, is the cheapest two, and renting is dearer by more than the band from both. A config with renting
    cheapest and the buy pair tied does not fire it. Widening any condition turns a test red.
16. **Break-even with a k jump:** `--break-even house.appreciation` across a value where the central k moves from
    N to N + 1 is reported as a jump, not a smooth crossing; so is a k move at the tie-band edge and inside the band.
18. **Buffer:** with a buffer, the pile at k covers share + buffer + closing, the down payment is the share only,
    and the wait's loan-to-value is buy-now's unless the minimum down payment binds (A.4), when it is lower;
    passing the pile instead turns it red.
19. **`best_guess_leads`:** one assistant-declared input makes the best guess lead; all user or anchor makes Monte
    Carlo lead; a swept declared key (class `sweep`) makes Monte Carlo lead at that point; the tie headline is not
    considered when Monte Carlo leads. Narrowing "any" to "every" turns it red.
17. **Run limit:** the cap test uses a config where most paths buy late.

## A.14 Order of work

Every new output key stays absent unless `wait:` (or take-home, for money left and the
stretch) is present, so goldens do not move; tests 13, 16 and 17 run with the loader in step 5; the take-home field
and money-left math are step 4, its loader key and schema step 5.

1. `closing_at` in both modes, with the loader moved onto its `pile` mode; no output changes.
2. Traces and `price_wait` on the central line, the purchase year k included.
3. Monte Carlo, with k per path.
4. Take-home, money left, stretch, `series`, `rent_gap_pv`.
5. The flow and the doors.

The tiered minimum follows once it has a sourced anchor.

## A.15 Out of scope (v0)

- Two delayed options in one run.
- The path file, the prior, the crash panel, `--decompose` and `--story` with `wait:`.
- The lender's qualifying stress test, named as not modelled.
- Non-housing living costs.
- FHSA deductions during the wait; HBP or RRSP money with `wait:`.
- A computed take-home.

## A.16 Buying later at 20% down (rulings 2026-12-07: show both; first year it's reachable)

Buying later keeps buy-now's down-payment share (A.3): that option is priced, and it alone is the verdict's. Beside
it the engine prices one variant: the same central line and the same saving rule, buying at 20% down in the first
year k' ≥ k (k the priced wait's purchase year) whose pile covers 20% of that year's price, the closing costs and
the buffer, before the horizon. For k' > k the variant keeps renting and saving through k'. Its loan is
uninsured, so it pays no premium and no provincial premium tax, and less of the pile stays invested.

The first ruling priced the variant only in year k, where a pile a little short of 20% + closing at that year's
price never showed the line; the second ruling ("First year it's reachable") names the year it gets there.

- **Mechanism.** `central_wait` runs `price_wait` a second time with the plan's share set to 0.20 (closing rebuilt
  by `at_levels` at that share, the buffer unchanged): `price_wait`'s own purchase rule, first covered year from k
  on, gives k'. The search starts at k because a year before k CAN meet the 20% target (rev-r5 D1: near 20% down,
  buying now's cash premium tax exceeds the extra down payment, so that target is the lower), and the ruling is
  k' ≥ k. Nothing else is re-run.
- **Present** only when all of these hold: a `wait:` block; a financed purchase (not all cash); buy-now's share
  below 20%; the wait's own down payment at k below 20% of that price (rev-r11 S1: past $1.5 million Canada's
  minimum is 20%, and the line repeated the wait); and some year k' before the horizon. Otherwise the key is
  absent, never null.
- **Where.** `series.wait_build.twenty_down`, beside `purchase`, rounded with the series:
  `{year, pv_vs_wait, pv_vs_buy_now, money_left, premium_avoided, premium_tax_avoided, cheapest?}` (no `total_pv`, which is the wait's plus
  `pv_vs_wait`; `year` was dropped under the first ruling, when it was `purchase.year`, and is back as k', a figure
  with no other home).
  - `pv_vs_wait` is the variant's PV less the priced wait's: positive when the variant costs more, negative when
    it costs less, so no answer subtracts.
  - `pv_vs_buy_now` is the variant's PV less buying now's, the same sign rule (judge round 5: in two trials the
    variant cost less than all three ranked options, and the answer had no figure to say so against buying now).
  - `cheapest: true` is present only when the variant's PV is below every option the run prices (the owner's
    direction, judge round 5): the answer then says plainly that it is the cheapest plan priced, while the verdict
    and its decisiveness stay three-way. Both differences below 0 do not imply it: renting may still be cheaper.
    It adds 18 B where present, inside the 3.9 KB pin.
  - `money_left` is its money left a month in year k' + 1, null without a take-home.
  - `premium_avoided` and `premium_tax_avoided` are the priced wait's premium and premium tax at its own year k,
    in today's dollars.
- **Central only.** No Monte Carlo path prices it. It never enters `verdict`, `rent_gap_pv` or the tie headline,
  `stretch.binds`, a sweep or break-even (`cheapest_changes` only flags it, as `named`, so its superlative names
  the options it ranks), `warning_notes`, the read-back or `--decompose`; the savings chart only runs on to k'
  (judge round 5). A config without `wait:` is byte-identical.
- **The flow** (rule 6): "with series.wait_build.twenty_down, "cheapest" says "of the three"; one line: 20% down in
  its year, pv_vs_buy_now, pv_vs_wait (below 0: costs less), money left the year after, premium avoided; with
  cheapest: true, part 3 opens "the cheapest plan here: …"", the sign said because no door serves the contract to
  the assistant; "the year after" because `money_left` is year k' + 1 (rev-r5 H1); the plain line is the owner's
  direction (judge round 5). "Of the three" (judge round 5): the variant can cost less than every ranked option,
  so no superlative beside it says "of every option"; the engine's break-even sentence names the three. When
  the key is absent the answer says nothing of it: no refusal, no warning. The words came from the intake's caps
  clause, which the engine enforces by refusal (the compare description still states the caps).
- **Tests, first.**
  - The variant's PV and money left equal those of the priced wait in a second run whose buy-now puts exactly 20%
    down (the same pile and stated saving), and that run's wait is uninsured (`tests/test_wait_twenty_down.py`);
    for k' > k, the second run also waits k' years.
  - The tight example states it in year 3 (k' = k); the same household budgeting 0.6% maintenance buys at k = 3
    and states k' = 4, and with a four-year horizon the key is absent (year 4 is not before it).
  - Both sides of the year-N edge: a saving a cent above the one whose pile just covers the 20% target at N
    states year N; a few cents below, year N + 1.
  - It is absent at share ≥ 20%, all cash, and with no wait.
  - `pv_vs_wait` is the difference of the two PVs, its sign as the contract states it (positive: dearer);
    `pv_vs_buy_now` likewise, against the base run's buying now.
  - `premium_avoided` is the stretch's wait premium, and the tax that premium times the province's rate.
  - The verdict, the Monte Carlo, the warnings and a break-even are equal with the variant switched off, and only
    the tight example's two wait captures move.

## A.17 The ranking (`src/hde/ranking.py`; judge round 7)

- **Rows.** Every priced option among condo, house, rent and wait, sorted by present value. `gap` is the
  dollars over the cheapest; `gap_frac` is `models.gap_fraction`, the one formula the verdict's margin and the
  20%-down sentence use (the gap over the cheaper side's magnitude); `within_band` is `gap_frac` below the tie
  band, so a gap exactly at the band is decisive, as the verdict's fallback rule says.
- **Labels and names.** `plan_label` builds the table's label from the inputs, in the words
  `docs/specs/2026-12-09-friend-voice.md` gives them ("Buy now", "Save for k years, then buy", "Keep renting");
  with a condo and a house both priced, each owned plan by its kind. `plan_name` is the one way a sentence names a plan ("buying now", "buying after year k",
  "renting", by kind likewise), shared by the table, the 20%-down line, the plain flips and the lender sentence
  (rev-r9 L2); a 20%-down plan buying in the wait's own year is set against "buying after year k with less
  down". A wait whose pile never reaches a
  purchase has no year: "Save, never buying in this horizon" and "saving without ever buying", with no settled
  year.
- **The plain flips** (`break_even.plain_flips`, `cheapest_changes.plain`): one line per side, a clause per
  step of `cheapest_changes.steps` (rev-r10 B1, judge round 8 J3: every change of the cheapest AND of the call,
  a tie turning clear both ways; the call was read at one point and said of the whole half-line, wrong both
  ways), each clause claiming only its own stretch: "X is clearly cheapest", "X beats Y, too close to call" (Y
  the runner-up throughout), else "X is cheapest, too close to call"; each plan named by `plan_name` in the run
  inside its stretch; the run's own figure "you said" (source `user`),
  "assumed" (any other source), "now" (no source entry); an omitted key the value it inherits and whence (rev-r9 L5: "4.50% quoted, the
  house's rate", "2.10%, the engine's default, just inflation"), "the engine's default" alone only when nothing
  names one; a typed ladder said rate by rate. A sweep's flip takes the same form between two grid points
  ("If condo prices grow 5.00% quoted a year rather than 3.00% quoted (…), buying now beats renting, still too
  close to call."), its call the two plans' own gap at the far point. Every rate says its form (rev-r10 L2):
  a convertible rate "quoted" ("real" under `rates: real`), a mortgage rate as typed.
- **Money.** With a take-home figure: year 1's money left (`series.money_left`), less the wait's saving for the
  wait and for keep renting (counted with the same deposits, A.2), the saving beside it; and the settled year's,
  year k + 1 (the stretch's year; J6's three figures), the same year for every row. Without a take-home figure,
  the gap column alone.
- **Lead.** One home for each case, read off the rows' `within_band` (its words since 2026-12-09 in
  `docs/specs/2026-12-09-friend-voice.md`): one plan inside the band, that plan clearly the cheapest; two or more
  inside it, about even, preceded, when plans lie outside it, by the expensive plan only when the one plan
  outside is outside the band of every other plan, else those costing clearly more. The lead prints only when the verdict's best is the table's
  cheapest and its decisiveness matches (one plan inside the band); else it is null.
- **Where.** A top-level document key on every run pricing two or more plans (beside `series` until the friend's
  voice, 2026-12-09), so the series' byte pin does not carry it; the connector's short document keeps it.

## Changes after the first trials

Three cold trials of the answer, on a constrained household, a well-funded one and a third with near-20% cash,
changed the following; the sections above already read as built.

- **Flip points are where the cheapest of every option changes.** A crossing between buying now and waiting can
  sit where renting is cheapest of all, and a flip in the pair can be no change of the cheapest at all; the
  threshold is now the edge of the run's own cheapest region, with the margin read past it and marked when it
  is too close to call.
- **Left to live on.** `series.stretch.renting` carries year 1's saving and what is left to live on after it, and
  `series.stretch.wait.buy_now_money_left` puts buying now's room beside the wait's in the year after the purchase,
  and `rent_money_left` renting's (judge round 7: year 1's room with the saving inside it holds only while the wait
  saves).
- **Warnings by section.** `warning_notes`, as in A.11.
- **Charts drawn, not listed.** The skill's runner draws them (A.11).
- **A shorter intake** naming three defaults, and the paid rate as the rate default (A.11).
- **The premium schedule defaults to `auto` beside a wait** (A.1).
