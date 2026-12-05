# API contract

The contract is emitted by the engine itself; this page only says where.
(Rewritten 2026-09-01 — the previous version documented the retired
four-argument engine and result classes that no longer exist.)

## Input

```bash
uv run hde --print-schema
```

One block per YAML section. Every key carries `required` (required when the
block is present), `note` (units, default, source), and — for the capital-structure
keys and `tax.marginal_rate` — `required_if`, quoting the validator's own sentence:
an owned option declares `all_cash: true` OR the full mortgage block; a `tax:`
block types its marginal rate or states `income.annual_income` with a QC/ON
`province`. The
`top_level` block lists every accepted top-level key and the rule that at
least one of `condo` / `house` / `rent` must be present. A key the parser does
not know is refused with a did-you-mean.

The optional top-level `sources:` block records WHO stated each value: a
mapping from a dotted key the config sets (`rent.monthly_rent`,
`simulation.investment_return_vol`, `house.events` for a whole list) to `user`,
`assistant` (a value typed on the user's behalf) or `anchor:<name>` from
`--print-anchors` — and `anchor:<name>+<name>` when the value is the SUM of two
published figures (`anchor:property_tax.laval+school_tax.qc`: a Québec owner's
rate is the municipal rate plus the province's school rate), which echoes both.
It affects no computation — it splits the assumption echo by source class and
arms one warning. A key the config does not set, a value outside those forms, an
unknown anchor name, a `source: none` anchor (it holds no figure), and an anchor
whose figure is not the number the config states all refuse at load: the value
must equal the anchor's — or the sum, or a declared `restatement` of it — within
the same equality window the read-back matcher uses. One key takes no anchor at
any figure (2026-10-01): an `anchor:` declaration on
`<option>.mortgage_renewal_rates`, condo or house, scalar or list, refuses at
load naming the key, because a renewal rate is a stated scenario for a rate set
years from now and the engine anchors no forward rate; the ladder is `user` or
`assistant`. `<option>.mortgage_rate`, today's contract, may still cite a
`mortgage_rate.*` anchor at its figure.

An `other_recurring_costs` line is declared by NAME:
`<option>.other_recurring_costs.<line name>.annual_amount` (and
`.escalation_rate`) — `house.other_recurring_costs.home_insurance.annual_amount:
anchor:home_insurance.qc` on an $813 line, or `anchor:property_tax.laval` on a
dollar tax line, which is compared as amount ÷ `initial_value` (the read-back's
own probe, so a line the `<option> other costs:` line cites is a line `sources:`
accepts, and a line it does not cite is refused). The named form echoes under
the same dotted name; once a line of a list is named, that list is echoed per
leaf — the declared leaves with their class, the rest `unattributed` — and the
bare list key only when it too was declared. The bare key
`house.other_recurring_costs` stays `user` | `assistant` only (the anchor form
is refused with a pointer to the named form); an unknown line name is refused
naming the lines that exist, and a name two lines share cannot be declared.

## Output

```bash
uv run hde <config.yaml> --json
```

| Key | What it is |
|---|---|
| `engine_version` | installed package version — the defaults registry changes verdicts across versions |
| `warnings` | coherence warnings + time-anchor violations + affordability breaches + the decisiveness-provenance warning (`decisiveness rests on <lead>: …` — fires under the `mc_floor` verdict rule on every uncertainty input that is `assistant` or unattributed, and under `margin_band` (`--no-monte-carlo` among them) only on what the best-guess line reads: a positive crash hazard's `<option>.price_shock.annual_hazard`, `severity_mean` and `severity_vol`, and a positive reset hazard's `rent.reset_hazard` and `rent.reset_to_monthly_rent`; names each with its value, and leads with the class that fired: `uncertainty inputs the user did not state` for the assistant's own figures, `uncertainty inputs no sources: entry attributes — typed in the config with nobody's name on them, so the engine cannot say whose figures they are` when every named input is undeclared, and `uncertainty inputs the assistant typed or that no sources: entry attributes` for a mix — an undeclared figure is one nobody claimed, never one the user is known not to have typed, and closes with what the deterministic line alone says — `the best-guess line, which itself carries the expected loss from <option>.price_shock` or `the expected rent from rent.reset_hazard`, joined by `and` when both are positive, `, says …` when a positive hazard moves that line — and whether that margin clears the tie band), the same list the CLI prints to stderr; also (2026-09-04) the prior-without-Monte-Carlo warning — `market_scenario prior acts only in Monte Carlo — this run shows the deterministic line alone (the prior's drift is not in it)`, on `--no-monte-carlo` with a `market_scenario` block, with or without sweeps — and the one-sided sweep warning — `sweep of <key> covers only values ABOVE\|BELOW the placeholder <base>; the other direction is untested`, when a `--sweep` over a key declared `assistant` in `sources:` lies entirely on one side of the config's value — and (2026-09-08) the validity warning — `anchor <name> (<value>) is past its validity date <valid_until>: the source says the figure changes after that date — re-read <short_cite> before relying on the run`, once per anchor the run USED (an applied default, an `anchor:` declaration in `sources:`, a schedule the loader priced — the insured mortgage's band and premium tax, the transfer-tax brackets the price reached, the brackets a `tax:` block's income reached and the limits its legs read) whose `valid_until` falls before the run date; silent through the date itself, and a reference entry the run never touched never warns; and (2026-09-08) the nominal-zero growth warning — `<option>.value_growth_rate 0.0% as quoted is a 2.1%/yr REAL decline in the home's value; a "flat" view that tracks inflation is 2.1% quoted — or omit the key for the neutral 0% real default; say which reading the user meant` — once per owned option whose `value_growth_rate` is TYPED as exactly 0 in nominal mode under the as-quoted convention with a non-zero `inflation_rate` (never on the omitted default, which is the neutral 0% real; never in real mode or under `rates: real`) | — and (2026-09-21) the four renewal warnings, all from `config.coherence_warnings`: the NOT-MODELLED one, `<option>: renewal risk is not modelled — mortgage_rate <r> is held for the whole <A>-year amortization, …`, which fires on EVERY financed option that declares no `mortgage_renewal_years` (so every existing config with a mortgage gains one warning line), and reads differently at `mortgage_term_years <= 5`, where a 5-year term covers the amortization and the mortgage never renews; the INERT one, `<option>.mortgage_renewal_years=<T> is at or past the <A>-year amortization — the mortgage never renews inside its own life, …`; the OUT-OF-HORIZON one, `<option>: the stated renewal ladder prices nothing in this run — the first renewal falls at year <k>, past the <N>-year horizon, …`, when no renewal falls inside `simulation.years` (the run prices `mortgage_rate` throughout and renewal risk is still unmodelled); and the BIAS one, `<option>: the stated renewal path prices the mortgage $<d> below its contract rate mortgage_rate <r> held throughout …`, measured on the PV of the ladder the run PRICED against the same mortgage at its contract rate over the same horizon — not on the declared rate list, which carry-forward and the horizon both make a different path. Plus a fifth, the READING one: `<option>.mortgage_renewal_rates opens at <r>, the same figure as mortgage_rate: the engine reads this list as ONE RATE PER RENEWAL …`, fired when the first declared rate repeats `mortgage_rate` — the signature of the list being read as one rate per five-year BLOCK rather than one per renewal, which shifts the whole path a term later. It names both readings and refuses neither, because holding the contract rate through the first renewal is a real thing to model; it is the one renewal warning that reads the DECLARED list rather than the priced schedule, the gap between them being its subject. On a run with a `renewal_rates` path file none of the five fires: the NOT-MODELLED one speaks of a financed option with no `mortgage_renewal_years`, which beside the file is refused (R14 of `docs/specs/2026-10-01-renewal-rate-path-file.md`), and the other four of a stated `mortgage_renewal_rates`, which beside the file is refused too (R13). The one-sided sweep warning also fires for a LIST placeholder, comparing the grid against the stated path's whole span, and says so explicitly when the placeholder is not a number it can compare at all
| `assumptions` | `mode`, `years`, `discount_rate` (the rate in use: in nominal mode a real figure — the anchored default, or one declared `rates: real` — composed with `inflation_rate`, `(1 + real)(1 + π) − 1`, like every other rate, and a typed as-quoted figure used as typed; `discount_rate_note` says so in one line, `composed at parse: (1 + 3.5% real)(1 + 2.5% inflation_rate) − 1 = 6.09% nominal`, `null` when nothing was converted), the text `lines` of the Assumptions block (the `mode:` line names both figures in nominal mode — `discount_rate 3.5% real → 6.1% nominal (incl. 2.5% inflation)`, `default` inserted when the anchor was used; the `<option> financing:` line carries the down payment, its share of price, the distance to the 20% mortgage-insurance line and the loan-to-value; with `cash_available` it leads with the netting `cash − purchase_costs = down payment` and closes with the price at which that pile stops covering 20% down — `(cash − purchase_costs) ÷ 20%`, with the `purchase_costs` figure it holds fixed; with `mortgage_insurance` active it adds an `insured:` clause — the tier, the financed premium, the provincial tax paid in cash and the resulting loan and loan-to-value — and the loan-to-value it quotes is the tier basis, before the premium; an owned option that priced a transfer tax gets its own `<option> purchase costs:` line — the duty, the schedule or schedules that charged it, the first-time-buyer rebate applied (or the maximum NOT applied, or the fact that none is anchored), and the decomposition of the `purchase_costs` figure the financing line quotes, so the two lines reconcile; it is a separate line because an all-cash purchase has no financing line and pays the tax all the same), `defaults_applied` (one entry per key the YAML omitted: `key`, `value`, `formatted`, `cite`, `kind`, `note` — how `value` relates to `anchor.value` when nominal mode composed it, else `null` — and the full `anchor` record), `reference_matches` (one entry per owned-option `other_recurring_costs` line naming a property tax or home-insurance premium: `option`, `cost_name`, `annual_amount`, `family`, `implied_rate` — the amount as a fraction of `initial_value`, `null` for insurance — `matches`, the full anchor record of every anchor cited for the line, and `citations`, how they combine: one `{kind, anchors, total}` record per claim, `kind` either `single` (one published figure equals the line) or `sum` (a municipal rate plus its province's school rate — the bill a Québec owner actually pays), `anchors` the registry names in citation order and `total` the published figure the line was matched against. Both lists empty means no source agrees, which is reported rather than hidden), and `demographic_prior` (provenance block + `description` + cited `sources`) or `null`, and — only on a run with a `renewal_rates` path file, absent otherwise (docs/specs/2026-10-01-renewal-rate-path-file.md §7) — `renewal_rate_paths`: `path`, `file_sha256`, `schema_version`, `term_years`, `renewal_years`, `priced_years` (the renewals some reading option prices inside the horizon), `compounding`, `as_of` (`null` when the file has none), `rows`, `central_index` (the row the deterministic case prices: the first row nearest the per-renewal median over the priced years, in exact arithmetic), `central_rates_quoted` (that row's quoted rates at the priced years), `tied_rows` (how many other rows sit at the same distance), `band` (`{year: [p5, p95]}`, the linear 5th and 95th percentiles of every row's quoted rate at each priced year), `provenance` (the file's own block, verbatim) and `independent_of_channels` (the ids of every channel in `decomposition.CHANNELS` but the renewal rates' own), the figures of the `renewal rate paths:` line, and `sources` — the source-class echo: `declared` (false when the config carries no `sources:` block, and then the lines say so in one sentence), `user` / `assistant` / `unattributed` / `sweep` (each a list of `{key, value, formatted}`, `formatted` in the config's own units; `sweep` is non-empty only in the document of a grid point whose key a `--sweep` or `--break-even` moved, and its line reads `swept: <key>=<value>`) and `anchor` (a `{key: anchor name}` mapping) — and `read_back`, the block below (also `anchor-sourced:` lines, so a cited figure travels with its citation). On the CLI's surfaces — the text report, `--json` and the read-back — the financing line's 20%-down price is solved through the loader (2026-09-04), so a `purchase_costs_rate`, a `land_transfer_tax: auto` schedule and the premium tax are re-derived along the price and the clause reads `(purchase_costs $Y at that price; above it the mortgage is insured)`; a surface holding the spec alone keeps the seed figure and says `purchase_costs held at $Y`; the under-20%-down `[warning]` ends with the same clause (2026-09-08: `… carries interest for the whole amortization; this cash covers 20% down up to a price of $X (purchase_costs $Y at that price; above it the mortgage is insured)`), built once (`serialization.cover_clause`), so the warning and the financing line agree to the dollar on every surface; `rates` (2026-09-05) — `as_quoted` (the default: every typed growth, escalation, return and discount rate is the figure as quoted, converted once at load) or `real` (the config declared its figures real); `inflation_rate` — the deflator of the typed rates in real mode and the rate composed onto the real defaults in nominal mode (the FP Canada 2.1% planning figure when omitted in real mode under `as_quoted`, echoed under `defaults_applied` with the `economic.inflation_rate.nominal_planning` anchor); and `converted_rates` — one `{key, quoted, effective}` per typed rate the loader converted, in read-back order: `quoted` the figure as typed and `effective` the rate the run uses in the run's terms (the deflated real figure in real mode; the quoted figure itself in nominal mode, where the engine composes the stored real figure back to it), an `other_recurring_costs` line keyed `<option>.other_recurring_costs.<name>.escalation_rate`; empty under `rates: real`. `discount_rate_note` has two more forms for a typed rate — `deflated at parse: (1 + 5.0% as quoted)/(1 + 2.1% inflation_rate) − 1 = 2.84% real` (real mode) and `as quoted: 5.0% nominal, used as typed` (nominal mode) — and `lines` gain the `rates:` line: `rates: as quoted · rent.rent_escalation_rate 3.0% as quoted = 0.9% after 2.1% inflation · …` in real mode, `… = 3.0% nominal = 0.9% real` in nominal mode (2026-09-08: the quoted figure in use and its real equivalent, `(1 + quoted)/(1 + π) − 1` — the real-mode clause's own arithmetic, so a nominal `0.0%` for a home's value reads `= 0.0% nominal = -2.1% real`), `rates: real (declared) · typed rates are real figures, …` under `rates: real`, `rates: as quoted · no typed rate to convert` when nothing was typed — and (2026-09-08) closed by one clause per typed `mortgage_rate`, under `rates: real` too, since a mortgage rate is converted by its own compounding and never by inflation: `condo.mortgage_rate 4.95% as quoted (semi-annual) = 5.011% effective annual` under the default `mortgage_rate_compounding: semi_annual` (the Canadian fixed-rate convention the registry's `mortgage_rate.*` restatements encode; the loader converts once, `(1 + r/2)^2 − 1`, and the level payment uses the effective figure), `… 4.95% effective annual, as typed` under `effective_annual`; `mortgage_rates` carries the same — one `{option, quoted, compounding, effective}` per typed mortgage rate, empty otherwise; `mortgage_renewals` (2026-09-21) carries the renewal ladder an owned option declared — one `{option, renewal_years, rates_quoted, rates, compounding, segments}` per laddered option, `segments` a `{start_year, end_year, rate, payment, opening_balance, priced}` row per rate contract, from the engine's own schedule, `priced` False once `start_year` passes `simulation.years` — `_financing_pv` values nothing there — with `renewals_priced` counting the renewals inside the horizon; `rates`/`rates_quoted` are the CONFIG's own echo, the renewal rates as typed WITHOUT the in-force `mortgage_rate` that `segments[0]` runs at, so the two lists are offset by one and a consumer reads the priced path off `segments`; empty when no option declared one, and there is no anchor behind any of it, the rates being a stated scenario; on a run with a `renewal_rates` path file, the rates are each reading option's first n columns of the file's central row and `compounding` is the file's own, never the contract's; a `sources:` declaration on `mortgage_rate` validates against the anchor's published figure and its restatements alike, so it holds under either convention; the `mode:` line reads `discount_rate 5.0% as quoted → 2.8% real (after 2.1% inflation)` in real mode and `discount_rate 5.0% as quoted, used as typed` in nominal mode for a typed rate, and keeps its composed form for the anchored default and for a rate typed under `rates: real`. Beside `read_back` rides `read_back_short` (2026-09-05, the gist shape): the `[warning]` lines, the source lines and the `decisiveness:` line of `read_back` — a strict subsequence of it, in its order — closed by one engine line counting the lines the full block adds and naming their sections, `full read-back: <n> more lines (defaults applied, financing, year-1 cash, …) — rerun with --read-back full` (absent when nothing was left out; the `rates:` line is among the lines it counts, under the section name `rates`); `--read-back short` prints it alone. Since 2026-09-08 the short block also carries, between the source lines and `decisiveness:`, two lines of its own: `you said:` — the `user` entries of the source echo as `key=formatted`, in the config's own units (`you said: rent.monthly_rent=$1,600/mo, income.annual_income=$70,000, …`), only when `sources:` declares a `user` key; the full block never carries the user's own figures, by design — and, with a `tax:` block, a one-line `tax:` summary (`tax: marginal rate 36.12% (resolved from income in QC) · renter capital sheltered $61,000 / taxable $14,000 (+ FHSA refunds $2,889) · drag $2,340 at year 10 (PV $1,415) charged to rent · owner exempt (principal residence) · FHSA rollover haircut PV $5,744 charged to rent`; each clause only when the run has it — `(as typed)` for a typed rate, `drag none — all sheltered` when nothing sits in the taxable share, the refunds parenthetical only when FHSA refunds join it, no haircut clause without an FHSA share) while the full block keeps its full `tax:` line unchanged. So the short block's shared lines are a subsequence of the full block, its two own lines are not in it, and the closing count is the number of lines the full block has beyond the short body (the full `tax:` section is named among them) |
| `verdict` | `best`, `runner_up`, `margin_pv`, `margin_frac`, `monthly_equivalent`, `prob_best`, `decisive`, `state`, `rule`, `reason`, `mc_mean_best`, `mc_best`, `mc_prob_best` — see the figure glossary. `state` (2026-09-04) is one of `option` (`best` wins, decisive), `tie` (not decisive; the Monte Carlo majority, when there is one, is `best` itself) or `disagreement` (the deterministic central case and the Monte Carlo majority favour different options: `decisive` is false and `reason` carries both figures — `best guess says rent by $6,517 (1.9% of rent PV); most futures say house (60% cheapest) — the two disagree, not decisive [hde verdict rule]`). `best` is the deterministic winner in every state; `mc_best` / `mc_prob_best` are the majority's option and how often it is cheapest, `null` without Monte Carlo or on a single-path run. The text report's verdict line and the `-q` summary line print the same three states (`Cheapest: …` / `Too close to call: …` / `Best guess says Rent by $6,517 (1.9%) vs House; most futures say House (60% cheapest) — the two disagree, not decisive`) |
| `deterministic` | per option `total_pv` + `breakdown` (keys in the glossary) + `cash_year1` / `principal_year1` / `appreciation_year1` (undiscounted year-1 cash, principal repaid and expected appreciation — the cash view beside the PV view), `affordability`, `market_scenario` |
| `monte_carlo` | per option `mean`/`std`/`p5`/`p50`/`p95`, `prob_<option>_cheapest`, `affordability_mc`, `market_scenario`; `null` under `--no-monte-carlo` |
| `sweeps` | only with `--sweep`: one entry per flag — `key`, `values` (the DISTINCT points actually run), per-point `rows` (`value`, `totals` per option, the verdict fields `best` / `runner_up` / `margin_pv` / `margin_frac` / `decisive` / `state` / `prob_best` / `mc_mean_best` / `reason`, the Monte Carlo majority `mc_best` and its `mc_prob_best` (the verdict's own) — `best` is the DETERMINISTIC winner and `prob_best` that winner's probability, so a row can read `best: rent` / `prob_best: 0.34` while the majority favours the house: that row's `state` is `disagreement` and its `decisive` is false, `affordability` per option — `max_ratio` and `years_exceeding` — when an `income` block is present, or `error` when that point is refused), `flips` (consecutive points whose cheapest option differs) plus `mc_mean_flips` (the same for `mc_mean_best`) and `mc_majority_flips` (the same for `mc_best`; the text block prints a `majority flip:` line only where it differs from the deterministic `flip:`), and `note` (present when either applies, `; `-joined: duplicate grid points collapsed — an integer key rounds `7:8:5` to five points and two values; or the price-scan coherence note below). Each row also carries (2026-09-04) `sentence` — the read-back's one line for that point, `<key>=<v>: best <opt> by <margin$> (<pct>% of <opt> PV)[, P(best) <p>%[ (at the floor)]][, insured <opt> <tier>%][, affordability <opt> max <r>% breaches years […]][, central row <i>]`, only the clauses whose data the run has (`at the floor` marks a probability EQUAL to the 65% floor: decisive by ≥, with nothing to spare; the text table's decisive column prints `True (mc_floor, at the floor)` there; on a `disagreement` point the verdict clause reads `best guess <opt> by <margin$> (<pct>% of <opt> PV), most futures <other> (<p>%) — disagree` instead, the other clauses unchanged, and the table's decisive column prints `False (mc_floor, disagree: house 60%)`) — and `insured` (`{option: premium rate}` for every owned option whose derived mortgage insurance is required at that point) — and, only on a run with a `renewal_rates` path file, `central_row`: the file's row that point's own load priced as its deterministic case, which moves with the priced renewals and so with `years`; its `sentence` then ends `, central row <i>`, the base point's included; the sweep carries `base_value` (the key's value in the YAML, or `null`). A `sources:` declaration on the swept key is lifted at every grid point — its echo class there is `sweep` — rather than re-validated against an anchor's figure; the base run still validates it. The key may be a cost line by name, `<opt>.other_recurring_costs.<line name>.annual_amount` or `.escalation_rate` — the path `sources:` accepts (2026-09-08); the list is resolved by each line's `name`, a name no line carries is refused naming the lines that exist, and a `sources:` declaration on that line is echoed `swept:` like any other. When EVERY grid point is refused the block prints one line, `sweep <key>: every point refused — <reason>` (distinct reasons `; `-joined), and NO flip line — the flip lines describe points that ran. `real_equivalent_inflation` (2026-09-08) is the run's `inflation_rate` when the swept key is a rate the loader reads AS QUOTED and the run is nominal, else `null`: there the points are nominal figures — a typed 0 is a 2.1%/yr real decline while the omitted key is the neutral 0% real — so every row label and `sentence` carries the real equivalent, `house.value_growth_rate=0.00% (-2.06% real): best rent by …`, and the header adds one clause, `points are quoted rates; 0.0% quoted = -2.1% real, the neutral default is 2.1% quoted` (or `…, the anchored default 3.0% real is 5.2% quoted` for a key whose real default is not 0). Real mode, `rates: real` and every other key are unchanged |
| `break_evens` | only with `--break-even`: one entry per flag — `key`, the two `options`, the `bracket` asked for, `searched` (the accepted run(s) actually scanned), `refused` (only when the loader refused grid points: `count`, `values`, `reason`), `note` (`; `-joined, present when any applies: a `market_scenario` prior does not move a deterministic threshold; where that prior's own reference drift sits against the tie band on a `<owned>.value_growth_rate` threshold — INSIDE / BELOW / ABOVE, with the reminder that the drift is added to `value_growth_rate` in the Monte Carlo rather than substituted for it; a crossing OR EITHER BAND EDGE that is a mortgage-insurance cliff (the 20%-down line crossed or a premium tier changed between the two sides of that point — a step, whose "tie band" is the step's width; the clause names which point jumped, and a point that is both the crossing and an edge is said once) or that borders a refused value; or the price-scan coherence note below), `across` (only beside `--sweep`: per swept key, `rows` of `{value, break_evens, cheaper_throughout?, no_crossing?, refused?}` — the threshold re-solved at every sweep point; each row prints as ONE line carrying its sentence(s), what the config refused, and — with an `income` block — the `affordability` its `break_evens` hold, at the crossing and both band edges, or, on a row with no crossing, the `affordability` its `no_crossing` record holds at the two searched ends), `base_value`, `tie_band_fraction`, and `break_evens` (each: `sentence` — the threshold band-first in words, quote this shape; `value` where the deterministic totals cross, `cheaper_below` / `cheaper_above`, `tie_band` edges `[lo, hi]` — `null` when an edge lies outside the bracket; `affordability` — `threshold`, `value` and `tie_band` mirroring those keys, each holding per-option `{max_ratio, years_exceeding}` — or `null` without an `income` block); `cheaper_throughout` when there is no crossing, beside `no_crossing` (2026-09-04): `lo` / `hi` (the searched bounds; on an integer key, the whole numbers the solver priced them at, 2026-10-01), `cheaper`, `narrows_toward` (`low` or `high` — the end where the gap is smaller) and `widen` (the bracket to try next, one width further out on that side, or `null` when that end is one the config refuses beyond); the line reads `no crossing between <lo> and <hi>: <opt> is cheaper at both ends — widen with --break-even <key>=<lo'>:<hi'>`, on the base solve and on every `across` row; and `affordability` (2026-10-01) — `threshold`, `lo` and `hi` mirroring the record's own keys, each of `lo` / `hi` the per-option `{max_ratio, years_exceeding}` a single run at that end prints, both ends being points the solver priced — or `null` without an `income` block, when nothing new prints; with one, the text block prints `affordability at both searched ends (highest cost/income ratio; years above the N% threshold):` under the no-crossing line, then `at the low end <lo>: …` and `at the high end <hi>: …` (an option whose figures match at both ends is one `… at every quoted point` phrase), and the read-back line and each `across` row carry the same phrases on one line; `at_floor` (2026-09-08) is true when the gap narrows toward a low end already at 0 on an input whose domain stops there — a dollar figure, a tax, cost, mortgage or share-of-price rate, a volatility; a growth, escalation, return or discount rate may be negative and keeps the open floor — and then `widen` never goes below 0: the line reads `no crossing down to 0 on <key>: <opt> is cheaper throughout that range — widen upward with --break-even <key>=0:<hi'>`, or `… — the high end is one the config refuses beyond; no wider bracket reaches a crossing` when the high end was refused. The key may be a cost line by name, `<opt>.other_recurring_costs.<line name>.annual_amount` (2026-09-08; the money default bracket is taken from that line's value) or `.escalation_rate` (give `lo:hi`) (an `across` block also carries the sweep key's `base_value`). The `sentence` closes with `(crossing <v>)` alone: the band rule is stated once, in the block's header line, and `tie_band_fraction` carries the figure. `real_equivalent_inflation` (2026-09-08; the same marker the sweeps carry, on the solved key — and on each `across` block for its sweep key) is set when the key is a quoted rate in a nominal run: each band edge and the crossing then state their real equivalent once, `rent is cheaper below 1.16% (-0.92% real); too close to call between 1.16% and 1.88% (-0.22% real); condo is cheaper above 1.88% (crossing 1.53%, -0.55% real)`, and an `across` row over such a sweep key labels its point `condo.value_growth_rate=0.00% (-2.06% real): …`; real mode is unchanged. The `note` also names a mortgage-insurance step strictly INSIDE the tie band — neither the crossing nor an edge — as `… lies inside the tie band, at <v> — the gap steps there; the band is not one smooth range of near-ties` |
| `decomposition` | only with `--decompose`: which risk decides the verdict — the spread, level and reversal registers together, or a named refusal; keys, refusal codes and which figures move with the sample are in § The `decomposition` block below |
| `crash_panel` | only with `--crash-panel`: stated one-time drops in the home's value, each a conditional row with its central line and its futures, the solved break-even drop per year and recovery, or a named refusal; keys, codes and the text block are in § The `crash_panel` block below |

**The read-back block (`assumptions.read_back`, `--read-back`).** The lines an
answer must carry, assembled by the engine in one fixed order: every
`[warning]`; the source classes the user did not state (`assistant-typed:`,
`unattributed:`, or the one `sources: none declared …` line) — never
`user-stated:`, since the user knows their own numbers; the `defaults applied:`
line, so the numbers the ENGINE chose are named with their citations; the
`rates:` line — the convention the typed rates were read under (`as quoted`,
the default, or a declared `real`) and every converted rate in both forms, as
quoted and in use (2026-09-05); in nominal mode the `mode:` line — the
discount rate stated and the rate in use, a real figure (the default, or one
typed under `rates: real`) composed with `inflation_rate` or a quoted figure
used as typed; the `decisiveness:` line; the `best guess:` lines — for each
hazard-timed event the year the best guess charges it and, on its hazard
schedule, the chance it fires within the horizon and the year that chance
reaches one half (or that it never does); when `rent.reset_hazard` or a
`price_shock.annual_hazard` is above 0, that the best guess prices the expected
mix of your rent and the market rent, with the reset chance a year and by the
horizon and what it does not reach, or an expected crash loss a year, with the
crash chance it prices, the expected severity, what it does not reach, and, last,
what the futures draw when a prior's `drawdown_weight_tilt` makes that differ (a
range when it varies); at a chance of 1 the line says the event is certain instead of
an average (unless a prior's tilt lowers what the futures draw), and where the futures
draw the crash at 100% in every scenario of a year it drops `not a crash in any year`
and says every future has a crash every year, or in at least k of the N years; each
`<option> financing:` line, each `<option> renewals:` line and, on a run
with a `renewal_rates` path file, its one `renewal rate paths:` line (the
file, its sha256, the central row with its quoted rates, the 5–95% band at
each priced renewal, the file's method, data window and validation, and that
the rows are drawn independently of every other draw), and each `<option>
purchase costs:` line; the `Year-1 cash` block (both sides in $/yr and $/mo,
the principal repaid, the appreciation that is not cash) beside the PV view;
each `<option> other costs:` line with its citation or `no anchor match`; the
affordability summary when an `income` block is present; each break-even's
`sentence`, then — beside `--sweep` — the same threshold re-solved at every
sweep point, one line each as `break-even <key> at <sweep key>=<value>: …`
carrying the affordability at the crossing and the band edges where an `income`
block is present (at the two searched ends on a solve with no crossing), then
the block's `note`; each sweep's `flip:` / `mean flip:`
/ `majority flip:` lines; and, on a verdict Monte Carlo left undecided with a
`market_scenario` prior loaded, one `next:` line naming the run that resolves
it (`--break-even <cheapest owned option>.value_growth_rate`), omitted when
that break-even is already in the run. A line that also prints elsewhere is
built by the same function that prints it there, so the block repeats rather
than paraphrases; the `best guess:` lines print only here.

**One fact once (2026-09-04).** Within the block each derived fact is said
once; every `[warning]` and source line stays verbatim. The break-even lines
open with a header — `break-even <key> (bracket <lo>–<hi>; band = 5% of the
cheaper option's PV[; config refuses N point(s) (…)][; affordability =
highest cost/income ratio; years above the <t>% threshold[; <opt> <r>% (<k>
yr(s) over) at every quoted point]])` — so the band rule, a refused clause
every solve shares and an option whose ratio is the same at every quoted
point of every solve are stated there and nowhere else; the base line carries
its own affordability clause (`; affordability <opt> <r>% (<k> yr(s) over) at
every quoted point · at the crossing <v>: … · at the band's low edge …`), and
the `across` row that re-solves the base config prints `break-even <key> at
<sweep key>=<v>: (= base)`. Each sweep prints `sweep <key> (<n> points[;
affordability <opt> max <r>% breaches … at every point][; insured <opt>
<tier>% at every point])`, then one line per grid point (the row's
`sentence`; the point equal to the base value is marked `(= base)` and keeps
its verdict clauses alone), then the flip lines, each naming its key (`flip
<key>: …`, `no flip along <key>: …`, `mean flip <key>: …`, `majority flip
<key>: …`); a sweep's price-scan note prints as `sweep <key> note: …` unless a
break-even already carried the same note. Where an option's affordability
breach is already a `[warning]` line, the Affordability section keeps its
header and the max-ratio line of every option no warning names.

```bash
uv run hde <config.yaml> --read-back         # the block alone on stdout, exit code as the run
uv run hde <config.yaml> --read-back full    # the same, byte for byte
uv run hde <config.yaml> --read-back short   # the gist shape: [warning] lines, source lines, you said:,
                                             #   the tax: summary, decisiveness:, and one closing line counting the rest
```

In text output the block prints LAST under `READ-BACK — carry these lines into
any answer, verbatim:`; under `--json` it rides `assumptions.read_back` and the
text block is suppressed, so stdout stays one document. `--quiet` prints its one
line unless `--read-back` is passed too. The flag takes an optional value —
bare or `full` for the whole block, `short` for the gist shape's block
(`assumptions.read_back_short` under `--json`); the config goes before the
flag, since a path after it would be read as the value. A run that prints
the block LAST (no flag) always prints the full one.

**Jurisdiction lines (2026-09-04).** Where an owned option sits is read once —
its `province`, else the province its `municipality` belongs to (`montreal` →
QC, `toronto` → ON) — and three lines follow from it. A Québec option with a
line named for property tax (or a `property_tax_rate`) and no line named for
the school tax gets the `[warning]` `<option>: no school-tax line — Québec levies
school_tax.qc (0.07899% of assessed value) on top of the municipal rate; add it
or list it as not modelled (toward buying)`, the rate read from the registry;
it stays silent when the property-tax figure already carries the school tax (a
cited or declared municipal + school sum). An Ontario property-tax line no
anchor matches has its `<option> other costs:` line end `[no anchor match — hde
--print-anchors; a rate on the purchase price overstates an Ontario bill:
assessments are on a 2016 base]`, and each `reference_matches` entry carries
`province` (`"QC"`, `"ON"`, or `null`). Independently of jurisdiction, a
`mortgage_rate` equal to `mortgage_rate.posted_5y` — in either stated
convention, within the matcher's window — gets the `[warning]`
`<option>.mortgage_rate <x>% is the POSTED 5-year rate (mortgage_rate.posted_5y);
its source says contracted rates run lower — see
mortgage_rate.contracted_5y_uninsured / mortgage_rate.contracted_5y_insured in
--print-anchors; the verdict's margin moves with the rate`. At load, a
`province` or `municipality` YAML parsed as a boolean (an unquoted `ON`, `NO`,
`YES`, `OFF`) is refused before any schedule lookup: `province: True is not a
province code — YAML reads an unquoted ON as a boolean; quote it: province:
"ON"` (an option-level key is prefixed `<option>.`; `municipality` gets the
same shape with `"montreal" | "toronto"` as the example).

**The price-scan coherence note.** A `--break-even` or `--sweep` that moves an
owned option's `initial_value` re-derives everything the loader derives from
the price and nothing that is typed in dollars. When a price-proportional
input is stated in dollars (`purchase_costs`, `financed_purchase_costs`, an
`other_recurring_costs` line named for tax or insurance) the block's `note`
names each one with its value, the seed price it was sized for, and the
direction of the bias — the band moves once they scale. `property_tax_rate`
and `purchase_costs_rate` are the rate alternatives that scale
(`--print-schema`).

Every figure's formula: `docs/reference/ARCHITECTURE.md` § Figure glossary.

## The `decomposition` block (`--decompose`)

This section is the one prose home for the block: what every key means, when a
figure is `null`, when a refusal fires, how many futures each register prices
and which figures move with the sample.
`tests/test_decomposition_contract_doc.py` checks each sentence here against a
run. Design record: `docs/specs/2026-09-22-which-risk-decides-it.md`.

**Presence.** The key is present only when `--decompose` is passed, and absent
from the document otherwise, not `null`. The flag goes before or after the
config. `--decompose` with `--read-back` refuses before anything is priced
(exit 1).

**How many futures each register prices.** `--decompose N` (or
`--decompose=N`) sets `N`; bare, `N` is `simulation.num_sims`.

- The spread register, its `structural_zeros` included, `mean_margin`,
  `sd_margin`, which streams draw and which channels are live are taken on `N`
  futures the block draws for itself (`paths`).
- The level register prices the first `min(N, 2000)` of those futures
  (`level.paths`).
- The reversal register prices none of them. It reads the run's own Monte
  Carlo sample and re-simulates the config, both at the config's
  `simulation.num_sims` and `simulation.random_seed` whatever `N` is
  (`curve_paths`, `seed`), and its exactness test probes
  `min(200, simulation.num_sims)` paths (`probe_paths`).

**Numbers.** Every number in the block is finite, so a strict JSON parser
reads it: a figure that is not a finite number is emitted as `null`, never as
`NaN` or `Infinity`. A measured zero stays `0.0`.

**A whole-block refusal** is one key, `refusal`, holding `code` and `reason`,
with no register keys beside it; `one_channel` also carries `channel_id`,
`channel` and `label`. `reason` is the measured fact that fired the refusal,
and the text block prints `which risk decides it — not split (<code>):
<reason>`. Nothing else the run prints or returns changes: in the text, a
blank line and the refusal line print where the block would, and every other
line prints exactly as it does without `--decompose`; the exit code is the
one the run returns without it, 0 on a run that completes; under `--json`,
the document is the one the run prints without it, with `decomposition`
added. `code` is one of:

| `code` | Fires when | `reason` states |
|---|---|---|
| `no_futures` | the run has no futures: `--no-monte-carlo`, or a single-path run (every uncertainty input off) | that the run has no futures |
| `single_option` | fewer than two options are priced | that the run prices one option |
| `too_few_futures` | the run has futures, but fewer than 40 were asked for | the count asked for and the minimum |
| `budget` | `N` exceeds 250,000, before anything is priced; or, once the block's futures are priced, `N × (k + 2) + m × (k + 1)` path evaluations exceed 250,000, where `k` is the number of streams that drew on them and `m = min(N, 2000)` | the first: `N` and the ceiling; the second: `N`, `k`, that figure, the ceiling, and the largest `N` within the ceiling at `k` |
| `income_moved` | re-drawing the income stream, which is not a channel, moves a priced option's present value on the block's futures by more than `decomposition_run.identity_budget` | the count of futures, the largest move, and the allowance |
| `no_spread` | `f` is identical on every one of the block's futures, or no channel is live on them | which of the two, with the count of futures; the first with that figure |
| `one_channel` | exactly one channel is live on the block's futures | the count of futures and that channel |
| `untagged_width` | a width's key has no tag in the read-back (`serialization.read_back_tag`) | the key and the channel whose row it is on |
| `degenerate_resample` | one of the 300 resamples the spread register's bootstrap draws from the block's futures holds one value of `f` | the count of the resample's draws, which resample of how many, and that value |
| `freeze_leak` | with every channel frozen, the paths price different margins | the path count and how far apart they are |
| `identity_failed` | with every channel frozen, the paths price one margin, and it is further from `verdict.margin_pv` than `decomposition_run.identity_budget` allows | the path count, both margins, how far apart they are, and the allowance |

They are checked in this order, and the first that fires is the one returned:
`no_futures`, `single_option`, `too_few_futures` and `budget` on `N` alone,
before anything is priced; `no_spread` for an identical `f`, once the block's
futures are priced; `budget` on `k`; `income_moved`, then `no_spread` for no
live channel and `one_channel`, once each drawing stream is re-drawn;
`untagged_width` as the widths are read; `degenerate_resample` once the
spread register's bootstrap runs; `freeze_leak` and `identity_failed`, once the
level register is priced.

**Draws and live channels, measured on the block's own futures.** The streams
are the channels — ids 0 economy, 1 market, 2 population, 3 condo, 4
house, 5 shelter, 6 portfolio, 8 rates (`decomposition.CHANNELS`) — and the
income stream, id 7, which is not a channel. Where the block names a stream,
`channel_id` is its id, `label` the name the text block prints for it (the
channel's `label` in `decomposition.CHANNELS`, or `your pay drops` for the
income stream), and `channel`, where it is carried, the channel's key: the
word after its id above. A stream draws when its generator
advances while the block's `N` futures are priced. Every stream that draws is
re-drawn alone on the same futures, and a channel is live when some priced
option's present value, on some future, differs between the two by more than
`decomposition_run.identity_budget`, the allowance `identity_failed` holds the
all-frozen margin to. `live_channel_ids` are the live channels, in id order.
Both facts are measured on these futures and on no others, and neither is read
off the config. A channel can be live while every option it moves stays out of
the margin, so `f` can be identical on every future while channels move present
values.

**The block** carries `paths`, `max_paths`, `live_channel_ids`, `mean_margin`,
`sd_margin`, `spread`, `level` and `reversal`, always together. The verdict is
not copied in; the document's top-level `verdict` is its one home.

- `paths` is `N`. `max_paths` is the largest `N` the budget admits at the number
  of streams that drew on the block's futures — the live channels and the
  streams of the `dead_draw` rows — so `paths` never exceeds it.
- `f` is the decision margin on each future: the cheapest other option's
  present value minus that of `verdict.best`
  (`decomposition_run.margin_per_path`). `f > 0` on a future is `verdict.best`
  cheapest there.
- `mean_margin` and `sd_margin` are the mean and population standard deviation
  of `f` over the block's own futures. Those futures are drawn from the run's
  seed but are not the run's Monte Carlo sample, so they need not reproduce
  the `monte_carlo` block's means.

`spread` — how the variance of `f` splits across the live channels. It carries
`rows`, `interaction`, `leading_channel_id`, `unresolved_top_channel_id`,
`interaction_channel_ids` and `structural_zeros`. When `f > 0` on every one of
the block's futures, or on none of them, it instead carries `refusal`, whose
`code` is `no_sign_variation` and whose `reason` states which, and
`structural_zeros`, and no `rows`; `level` and `reversal` are still present.

- `rows` holds one row per live channel, and each carries `channel_id`,
  `channel`, `label`, `resolved`, `flip`, `flip_ci`, `widths`,
  `interaction_gap`, `interaction_gap_ci`, and EITHER `alone`, `alone_ci`,
  `with_interaction`, `with_interaction_ci` (`resolved: true`) OR the same
  four figures as `provisional_alone`, `provisional_alone_ci`,
  `provisional_with_interaction`, `provisional_with_interaction_ci`
  (`resolved: false`), never both.
- `alone` is the channel's first-order Sobol index
  (`decomposition_math.first_order_indices`): the fraction of the variance of
  `f` that would go if that channel's draws were known and nothing else.
  `with_interaction` is its total index
  (`decomposition_math.total_order_indices`). Neither is how often the channel
  changes the answer.
- `flip` is a fraction of futures, not a share: the fraction in which re-drawing
  that channel alone changes the sign of `f`, that is whether `verdict.best` is
  cheapest (`decomposition_math.sign_flip_fraction_of_futures`).
- `interaction_gap` is `with_interaction − alone` on that row, before rounding.
  `interaction_channel_ids` are the rows whose `interaction_gap_ci` lies
  entirely above 0.
- A key ending in `_ci` is the interval on the figure its name begins with.
  Every interval is an object with `low` and `high`: a 95% percentile interval
  from one 300-resample bootstrap over path indices, never clamped into
  [0, 1].
- A row is `resolved: false` when either share's point estimate lies outside
  [0, 1]; its interval does not decide it, so a resolved share's interval may
  reach below 0.
- The TOP ROW is the row with the largest `alone` point estimate, resolved or
  not. It is `leading_channel_id` when it resolved and
  `unresolved_top_channel_id` when it did not; the other is `null`.
- `widths[]`: `key`, `formatted`, `source`, `anchor`, `note` and `tag`. A
  width is a sizing input of the row's channel's draws (its `sizing_keys` in
  `decomposition.CHANNELS`) that the config states or that the run defaulted
  (`assumptions.defaults_applied`, the read-back's `defaults applied:` line),
  for an option this run prices (`decomposition_run.width_keys`). `key` names
  that input, and `formatted` is the input's value formatted by the function
  the report's source lines use: `sources.format_source_value` for a key the
  config states, and `serialization.echo_value`, the `defaults applied:`
  line's, for one the run defaulted.
  Whether its draw fires on the run is not asked: a hazard of 0 prints as its
  figure. On the economy row the row's own widths come first, then the widths
  of the option shocks its correlations pull, by the same rule, in the order
  of the correlations that pull them. One the config states carries its
  read-back class as `source` (`user`, `assistant`, `anchor` or
  `unattributed`); one the engine filled in carries `default`; `anchor` names
  the registry entry the figure came from, the one an `anchor` source names or
  the one a default was read from, and is `null` where there is none. `tag` is
  the read-back's tag for the key
  (`serialization.read_back_tag`): for a key the config states, the anchor it
  names where `assumptions.sources` files it under `anchor`, and otherwise the
  class `assumptions.sources` files it under (`user`, `assistant` or
  `unattributed`; with no `sources:` block, every stated key is filed under
  `unattributed`); for a key the run defaulted, the cite the `defaults
  applied:` line brackets beside it, character for character. On the economy
  row a `note` names the correlation key that pulls an option's shock onto
  that row, its value `rho`, and `rho` squared: the fraction of that shock's
  variance that comes from the economy's draw. A width no correlation pulls
  carries `note` `null`.
- `interaction`, the alone shares' sum and what it leaves that no single
  channel owns: `resolved`, `first_order_sum` (the sum of every row's `alone`
  point estimate, resolved or not, before rounding) and `first_order_sum_ci`.
  `resolved` is true when that interval lies entirely below 1, and then it adds
  `residual` (`1 − first_order_sum`) and `residual_ci`.
- `structural_zeros[]`: `kind`, `label`, `keys`, `channel_id`,
  `measured_paths` and `move_threshold`, one row per stream (`channel_id`: a
  channel, or 7 for the income stream) that drew on the block's
  `measured_paths` futures and whose re-draw moved no priced option's present
  value on them by more than `move_threshold`
  (`decomposition_run.identity_budget`); `kind` is `dead_draw` on every row.
  Both facts are measured, on those futures, and both are facts about the
  stream. `keys` are the keys of the stream's widths (the income stream's,
  its pay-drop keys that the config states or the run defaulted), and the row says nothing
  of their cash flows: a key there can carry a cash flow of its own, as a
  stated event's deterministic cost does.

`level` — what the futures price that the central case does not. It carries
`rows`, `paths`, `prob_best_base`, `futures_margin`, `all_frozen_margin`,
`all_frozen_path_spread`, `all_frozen_deviation`, `accounted_for`,
`leading_channel_id` and `unresolved_top_channel_id`.

- `prob_best_base` and `futures_margin` are the fraction of the level's futures
  with `f > 0` and the mean of `f` over them.
- `rows` holds one row per live channel, and each carries `channel_id`,
  `channel`, `label`, `resolved`, `se`, `prob_best_frozen`, and the shift, as
  `delta` (`resolved: true`) or `provisional_delta` (`resolved: false`). The
  shift is the mean over those futures of `f` with that
  channel frozen, priced the central case's way, minus `f` as drawn; `se` is the
  paired standard error of that difference, and `prob_best_frozen` the fraction
  with `f > 0` once frozen.
- A row resolves when the size of its shift exceeds twice its `se`.
- `all_frozen_margin` is the margin every path prices with every channel
  frozen. `all_frozen_path_spread` is how far those paths differ from each
  other, and is `0.0` on every block emitted. `all_frozen_deviation` is
  `all_frozen_margin` against `verdict.margin_pv`.
- `accounted_for` is the sum of every row's shift, resolved or not. The gap is
  not stored: it is `all_frozen_margin − futures_margin`.
- The TOP ROW is the row with the largest shift in size, resolved or not,
  named as in `spread`.

`reversal` — what would have to change for the verdict to change, on inputs
the config states that carry no distribution. It carries `exact`, `estimated`,
`refused`, `structural_zeros`, `no_distance_code` and `no_distance_reason`; the
row lists are never ranked against each other.

- The keys searched are a financed option's `mortgage_rate` and
  `mortgage_renewal_rates`, where the config states them, and each is the key
  of exactly one row of `exact`, `estimated` or `refused`. A key is in
  `refused` when moving it to the far end of its bracket moves no option's
  present value or the loader refuses it there, and otherwise in `exact` when
  it passes the exactness test below and in `estimated` when it does not. The
  far end is `bracket_high`, or `bracket_low` where every figure the config
  states for the key is `bracket_high`.
- `refused[]` rows: `key` and `option`, as an `exact[]` row's, `code` and
  `reason`. `code` is `not_admitted`, and `reason` is the measured fact.
- `no_distance_code` and `no_distance_reason` are set exactly when `exact`,
  `estimated` and `refused` are all empty, and are `null` otherwise.
  `no_distance_reason` is the measured fact, and `no_distance_code` is
  `no_candidate` when the config states none of the searched keys, `no_mapping`
  when the block was handed no config mapping, and `single_option` when fewer
  than two options are priced; on the last two no key is searched.
- `exact[]` rows: `key`, `option`, `bracket_low`, `bracket_high`,
  `bracket_source`, `probe_paths`, `max_path_deviation_over_sd`,
  `boundaries`, `refused_boundaries` and `path_note`. `key` is the key
  searched and `option` the option it belongs to.
- A key is exact when moving it to the far end of its bracket leaves every
  other option's present value bit-identical and shifts the one it names by the
  same amount on every path, to within `break_even.REVERSAL_GATE_TOLERANCE` of
  that option's standard deviation, over `probe_paths` paths;
  `max_path_deviation_over_sd` is the largest departure measured.
- On a run with a renewal-rate path file, each path's shift is first taken net
  of the named option's financing leg at the row that path drew less that leg
  at the central row, both priced at a terminal value of 0, and moved from the
  stated value to the probe (`break_even.row_financing_gaps`); a probe that
  draws a different row on any path is refused.
- `bracket_low` and `bracket_high` bound the search, on the key's own quoting
  axis, and `bracket_source` is whose range that is: `set in the engine`, for a
  range written into the engine (`break_even.RATE_BRACKETS`).
- `path_note` is set when the config states the key as a path of two or more
  different rates, and says how the axis was built: each crossing on the key is
  priced with the stated path replaced by one rate at every renewal
  (`break_even.reversal_path_note`). It is `null` otherwise, a path of one
  repeated rate included.
- `estimated[]` rows carry the same keys without `probe_paths`. A key there
  failed that test, and this engine locates no boundary on it: `boundaries` is
  empty and `refused_boundaries` carries the reason on every field. The
  boundary such a row is typed for, `verdict_field`, `value`, `value_ci`,
  `was`, `becomes`, `further_changes` and `resimulation_paths`, is never
  emitted.
- `boundaries[]`: `verdict_field`, `value`, `upper_end`, `formatted`, `was`,
  `becomes`, `further_changes` and `confirming_probabilities`. `verdict_field`
  is the field of the verdict that changes: `best` and `runner_up` are SOLVED
  on the central case; `mc_best` and `decisive` are BISECTED on the run's own
  futures and also carry `curve_probabilities`, `curve_paths` and `seed`.
- `value` and `upper_end` are the lower and upper ends of the bracket the
  boundary converged in: no float lies between them for a solved boundary, and
  they are less than `1e-12` apart for a bisected one. `was` is what the field
  says at `value`, and `becomes` what it says at `upper_end`. For `decisive`
  they read `decisive for <option>` or `not decisive`. `formatted` is the
  boundary's figure as the text block prints it.
- `confirming_probabilities` is each option's probability of being cheapest in
  one full re-simulation of the config with the key at `value`;
  `curve_probabilities` is the same read off the run's own futures shifted to
  `value`. A boundary is reported only where the two are equal. Each is a list
  of `[option, probability]` pairs.
- Boundaries are the edges of every stretch of the bracket in which the field
  says what this run says. `best` and `runner_up` are found by scanning each
  pair of options at 9 points of the bracket and bisecting every sign change of
  their gap; `mc_best` and `decisive` by scanning 65 points and bisecting each
  edge of such a stretch. A change and its reversal inside one scan step are
  not seen.
- `further_changes` is `"above"` when, read upward from `upper_end` and before
  the field says what this run says again or the bracket ends, it changes once
  more, so `becomes` does not hold up to there; `"below"` is the same read
  downward from `value`, so `was` does not hold down to there; `null` is
  neither.
- `refused_boundaries[]`: `verdict_field`, `code` and `reason`: one for a field
  on which no boundary is printed, or one for a boundary of a field that is not
  printed while another of that field's may be, the codes `not_identified`,
  `unconfirmed`, `not_printable` and `not_bracketed`
  (`decomposition.EDGE_REFUSAL_CODES`). `reason` is the measured fact, and
  `code` is `unchanged` when the field says what this run says at every point
  its scan read, `not_on_axis` when it says that at none of them,
  `scan_mismatch` when no solved crossing moves `best` or `runner_up` and the 9
  points the pairs were scanned at read otherwise than the stretches between
  the crossings, `not_identified` when a probability a futures boundary's two
  sides are computed from moves across the bracket by no more than two of its
  standard errors at the boundary, unless it is a `decisive` boundary whose two
  sides are computed from different options or at which every such standard
  error is 0, or when none is attached to it,
  `unconfirmed` when the re-simulation at the boundary disagrees with the
  curve, `not_printable` when no precision prints the boundary's figure
  (below), `not_bracketed` when the boundary's field does not say its `was` at
  `value` or its `becomes` at `upper_end`, `not_exact` on every field of an
  `estimated[]` row, and `no_futures` for a futures field on a run without
  futures. The sides of an `mc_best` boundary are computed from P(cheapest) of
  the options it names, and the sides of a `decisive` one from P(cheapest) of
  the central case's winner at each end of the bracket it converged in.
- `structural_zeros[]`: `kind`, `label`, `keys` and `reversal_key`, one row per
  `exact` or `estimated` row: `kind` is `stated_path` on every row, `keys` holds that row's
  key, which the config states and no draw touches, `reversal_key` names that
  row, and `label` is `the renewal rate` or `the contract rate`.

**The text block** prints these figures and no sentence about them. Every line
is one of six kinds: a heading; a figure row; a crossing; a path note; a
refusal with its code and `reason`; or a row of `structural_zeros`.
The lines it prints are these, in this order, and no others; `<…>` stands for
a figure or a label, and a table's cells are padded with spaces to line up:

- `which risk decides it — <paths> futures, <k> channels live on them`, `<k>`
  the count of `live_channel_ids`; a whole-block refusal prints its one line
  in its place and nothing after it.
- `margin, the cheapest other option's present value minus <best>'s: central
  case <margin>; over this block's own <paths> futures, mean <mean_margin>
  and s.d. <sd_margin>`, where `<margin>` is `verdict.margin_pv`.
- A blank line, and `THE SPREAD`.
- For a refused spread, `not split (<code>): <reason>`; otherwise its table:
  `channel alone with interaction flips whether <best> is cheapest`; for each
  row, `<label> <alone> [<low>, <high>] <with_interaction> [<low>, <high>]
  <flip>% [<low>, <high>]` and under it `sized by <widths>`, one `<key>=<formatted>
  [<tag>]` per width, `; `-joined, a width with no `formatted` printing its key
  alone and one with a `note` followed by it in parentheses; `alone shares summed
  before rounding: <first_order_sum> [<low>, <high>]`, followed by `; 1 minus
  that sum: <residual> [<low>, <high>]` when `interaction.resolved` is true, by
  `; 1 minus that sum: not resolved` when the sum's interval includes 1, and by
  nothing when it lies entirely above 1; `with interaction minus alone, before
  rounding: <label> <interaction_gap> [<low>, <high>]`, one part per row in the
  table's order, `; `-joined; and `largest alone share: <label>`.
- Each row of `structural_zeros`, refused spread or not: `<label>: drawn on
  these <measured_paths> futures, and re-drawing it moved no option's present
  value by more than $<move_threshold>`, followed by `; sized by <keys>`,
  comma-separated, when `keys` is not empty.
- A blank line, and `THE LEVEL — the first <level.paths> of these futures`.
- `as drawn: mean margin <futures_margin>, P(<best> cheapest)
  <prob_best_base>; the central case's margin minus that mean: <gap>`.
- `channel margin shift, channel frozen (± 1 s.e.) P(<best> cheapest), channel
  frozen`; for each row, `<label> <shift> (± $<se>) <prob_best_frozen>`; `the
  <n> shifts above, summed: <sum>`; and `largest shift in size: <label>`.
- When `reversal.structural_zeros` has rows, a blank line, `NO ROW IN THE
  SPREAD OR THE LEVEL`, and for each row `<label> — <keys>: no draw touches
  it`.
- When `exact` has rows, a blank line and `WHAT WOULD HAVE TO CHANGE — keys the
  engine re-prices exactly`, and for each row: `<key>`; `bracket searched:
  <bracket_low>–<bracket_high> [<bracket_source>]`; its `path_note` when it is
  set; each solved boundary as
  `solved on the central case: as it rises past <formatted>, <field> changes
  from <was> to <becomes>`, then each bisected one as `sampled on
  <curve_paths> paths at seed <seed>: as it rises past <formatted>, <field>
  changes from <was> to <becomes>`, each kind in the order `best`,
  `runner_up`, `mc_best`, `decisive`, and one with `further_changes` set
  followed by ` (and changes again <further_changes> it, inside the
  bracket)`; for each code and reason among `refused_boundaries`, `no boundary
  printed for <fields> (<code>): <reason>`, or `a boundary not printed for
  <fields> (<code>): <reason>` for a code in `decomposition.EDGE_REFUSAL_CODES`.
  A `<field>` is `the central case's winner` (`best`), `the runner-up`
  (`runner_up`), `the option most futures call cheapest` (`mc_best`) or `the
  decisiveness verdict` (`decisive`), and `<fields>` names each field the
  refusal refuses.
- When `estimated` has rows, the same under a blank line and `WHAT WOULD HAVE
  TO CHANGE — keys the engine cannot re-price exactly`.
- When `refused` has rows, a blank line and, for each row, `WHAT WOULD HAVE
  TO CHANGE — not solved (<code>): <reason>`.
- When none of the three has rows, a blank line and that line, its `<code>`
  and `<reason>` the register's `no_distance_code` and `no_distance_reason`.

A table's rows print resolved rows first, each group largest first: by `alone`
in the spread, by the shift's size in the level. A level row prints its shift
and `se` in whole dollars, or at cents and then one more decimal at a time, the
first at which the printed pair shows the row's judgment: the shift's size
above twice `se` on a resolved row, and not above it on an unresolved one. The
sum of the shifts prints at the most decimals a row prints.

A crossing's rate is `formatted`: `value` floored, at four decimals of a
percent for a solved crossing and two for a sampled one, and at one more
decimal at a time where the field, evaluated at the printed figure (on the
central case for a solved crossing, on the run's own seeded curve for a
sampled one), does not say `was`, or where the floored figure lies below
`bracket_low`. It never widens past twelve decimals, nor past the precision at
which one printed step would be narrower than `upper_end − value`. Where no
precision passes, the boundary refuses with `not_printable`, and its reason
names each figure tried and what the field read there, or that it lies below
the bracket searched.
A figure that did not resolve prints behind `not resolved:`, each row's
interaction gap included. `largest
alone share:` and `largest shift in size:` name a register's top row when it
is `leading_channel_id`; when a register's top row did not resolve, that
register's line does not print. `move_threshold`, the largest move an
`income_moved` reason states and how far apart an `identity_failed` reason
says the margins are print at three significant figures, and how far apart a
`freeze_leak` reason says the paths are at six, each taken upward; the
allowance an `income_moved` or `identity_failed` reason states prints at
three, taken downward; so each sentence holds at the printed figures. Each printed
figure is rounded on its own from the unrounded field, except the level
register's difference (`<gap>`) and sum, which are taken over the printed
dollars. A dollar figure prints its sign before the dollar sign, and a shift
its sign either way; a dollar figure whose printed digits are all zero carries no
sign.

**Which figures move with the sample.** A figure that changes with
`simulation.random_seed` or with `N` is a property of this run's sample and
must never be quoted as a property of the user's config. Every number in the
block, and in a whole-block refusal, is in exactly one of these four lists:

- The same at any seed and any `N`, properties of the config: `bracket_low`,
  `bracket_high`, `probe_paths`, `curve_paths`, a solved boundary's `value`
  and `upper_end`, `all_frozen_margin`, `all_frozen_deviation` and
  `move_threshold`.
- The same on every block emitted: `all_frozen_path_spread`, which is `0.0`.
- Figures that change with the seed or with `N`: `paths`, `level.paths` and
  `measured_paths`, which are `N` or read off it; `seed`, which is the seed;
  `mean_margin` and `sd_margin`; every share, flip, gap, sum and residual in
  `spread`, with their intervals; `futures_margin`, `prob_best_base` and
  `accounted_for`, and every level row's shift, `se` and `prob_best_frozen`; a
  sampled boundary's `value` and `upper_end`; every probability in a
  `*_probabilities` pair; and `max_path_deviation_over_sd`.
- Ids and counts measured on these futures, which two samples can share:
  `live_channel_ids`, `max_paths`, every row's and every `structural_zeros`
  row's `channel_id`, `leading_channel_id`, `unresolved_top_channel_id`,
  `interaction_channel_ids`, and a whole-block refusal's `channel_id`.

Of the fields that are words, the widths with their sources and tags,
`bracket_source`, `no_distance_code`, `no_distance_reason`, `path_note`, and
a solved boundary's `was`, `becomes`, `further_changes` and `formatted` are
the config's; a sampled boundary's are the sample's; a refused boundary's
`code` and `reason` are the config's where its field is `best` or `runner_up`
and its code `unchanged`, `not_on_axis`, `scan_mismatch` or `not_bracketed`,
and the sample's otherwise; whether `spread` refuses with
`no_sign_variation` is the sample's, and so is a whole-block refusal that
fires once the block's futures are priced
(`no_spread`, `budget` on `k`, `income_moved`, `one_channel`,
`untagged_width`, `degenerate_resample`, `freeze_leak` and `identity_failed`),
with its `code`, `reason`, `channel` and `label`.

## The `crash_panel` block (`--crash-panel`)

This section is the one home of what each figure of the panel means. Design
record: `docs/specs/2026-10-03-crash-stress-panel.md`.

**What a row is.** A row is CONDITIONAL: if the home's value drops by `drop`
in year `year`, measured against the run's own no-crash value path, and comes
back as `recovery` says, these are the figures. Nothing in the block is a
probability of a drop, and nothing in it is a forecast; every drop, year and
recovery was typed on the command line for this run (`source`), and the engine
has no default grid and no historical anchor. A drop multiplies every owned
option's value in that year and after, in the central line and on every
future; it reaches the sale value and, for a house, the maintenance (a rate on
the value). It reaches no payment, no renewal, no rent, no fee and no tax.

**The flag.** `--crash-panel 'drop=d1,...;year=y1,...;recovery=r1,...[;jump=j]'`.
`drop` is a fraction in (0, 0.99]; `year` a whole year in 1..`years` (`years`
is the sale year); `recovery` one or more of `permanent`, `full:K` and
`share:R:K`, where `share:R:K` returns the share R in (0, 1] of the log drop in
equal log steps over the K ≥ 1 years after the drop year and `full:K` is
`share:1:K`. Drops and years are sorted and de-duplicated, recoveries
de-duplicated in the order typed. Every field but `jump` is required. The rows
are the product of the three, at most 48. A flag without this shape is a usage
error (exit 1).

**`jump`.** A decimal added to the quoted rate of the FIRST renewal of every
financed option that states a renewal ladder, after the ladder is written out
in full (one entry per renewal of the amortization, the last stated entry
carried forward), each entry then converted as the loader converts it. Every
row, the `none` row included, prices the jumped ladder, so `level` is the
drop's move with the jump in place. `grid.jump.options` names the options whose
first renewal the horizon prices.

**Presence.** The key is present only with `--crash-panel`, absent otherwise.

| Key | What it is |
|---|---|
| `grid` | `drop`, `year`, `recovery` (each `{form, share, years}`: `form` is `permanent` with `share` 0 and `years` null, or `share`, which `full:K` also serialises as, with `share` 1), `jump` (`null`, or `{value, options}`); `null` when the grid itself was refused |
| `source` | always `command line` |
| `no_drop` | the row with no drop: `drop`, `year` and `recovery` are `null`, `sale_multiple` is 1 |
| `rows` | one row per (drop, year, recovery), grouped by year, then recovery, then drop |
| `break_evens` | one entry per (year, recovery), in the rows' order |
| `refused` | `null`, or `{code, fact}` when the whole panel is refused; `no_drop` is then `null` and `rows` and `break_evens` are empty |

**A row.**

| Key | What it is |
|---|---|
| `sale_multiple` | `m(years)`: the sale value as a multiple of the no-crash path's. A recovery that completes before the sale gives exactly 1, and a condo's total is then unchanged |
| `central` | the central line with the stated drop: `totals` per priced option, `best`, `runner_up`, `margin_pv`, `margin_frac`, and `state` and `rule` under the margin rule `--break-even` applies (`option` when the margin is at least the tie band of the cheaper option's PV, `tie` otherwise) |
| `level_pv` | with two priced options, the row's `B − A` central gap minus the `no_drop` row's (options in the order condo, house, rent): how far the stated drop moved the central line; 0 on `no_drop`; `null` with other than two options |
| `futures` | the config's own Monte Carlo with the stated drop on every path, the same random numbers as the plain run and no extra draw, judged by the verdict's own rule: `best`, `prob_best`, `mc_best`, `mc_prob_best`, `state`, `rule`, and `gap_sd`, the standard deviation over the futures of the same `B − A` difference (`null` with other than two options). `prob_best` is the probability over the futures GIVEN the stated drop, never a probability of the drop. In the `disagreement` state the central case and the majority of the futures favour different options and `prob_best` is below 0.5; `mc_best` and `mc_prob_best` name the majority. `futures` is `null` under `--no-monte-carlo` and on a single-path run |
| `underwater_years` | per owned option, the years whose value net of selling cost, `value_t × m(t) × (1 − selling_cost_rate)`, is below the balance owed at the end of that year, on the same balance the present value prices (the jumped ladder under a jump). The engine prices no consequence of it: no forced sale, no loan-to-value test at renewal |
| `affordability` | with an `income` block, per option `max_ratio` and `years_exceeding` on the row's central line, as `--sweep` rows carry them; `null` without one |

**A break-even entry.** The drop at which the central case's cheapest option
changes, solved on the central line over the whole range the flag accepts:
`key` (`crash.drop`), `options`, `bracket` (`[0, 0.99]`) and
`break_evens`, each crossing `{value, cheaper_below, cheaper_above, tie_band}`
with the tie-band edges `[lo, hi]`; an edge is `null` where the band reaches
the bracket's end (no drop, or a 99% drop) or where the next crossing ends it.
`no_crossing` is `null` when a crossing exists, else `{cheaper, lo, hi,
tie_bands}`: the option cheaper throughout the bracket `[lo, hi]`, and the
stretches of it on which the central line is too close to call under the
margin rule each row's central `state` uses, each `[lo, hi]` with `null` at the
bracket's own end. `[]` is decisive throughout and `[[null, null]]` too close
to call throughout. The rule is read at 34 evenly spaced drops and at every
drop of the grid, so the stretches agree with every row's central `state`;
each change of state between those drops is bisected. With other than two
priced options the entry is `{year, recovery, refused}` instead.

**Refusals.** Each is a code and one measured fact.

| code | fires when |
|---|---|
| `drop_out_of_range` | a drop ≤ 0 or > 0.99 |
| `year_out_of_range` | a year < 1 or > `years` |
| `recovery_malformed` | a share outside (0, 1], K < 1 or not whole, or an unknown form |
| `hazard_wired` | any owned `price_shock.annual_hazard` > 0: a row is "given this crash", and random crashes on top would make it "given this crash and maybe more" |
| `no_owned_option` | neither condo nor house is priced |
| `jump_without_ladder` | `jump`, and no financed option prices a renewal inside the horizon |
| `jump_beside_path_file` | `jump` beside a `renewal_rates.path` file |
| `not_two_options` | other than two priced options: the break-even entries, `level_pv` and `gap_sd` only; the rows still print |
| `too_many_rows` | more than 48 rows |
| `jump_floor` | `jump` takes the first quoted renewal rate of a financed option that states a ladder below 0, the floor the loader holds every renewal rate to |

Every code but `not_two_options` refuses the whole panel; the run's other
output is unchanged and the exit code is the run's.

**The text block.** A header tagged `[drop, year, recovery: command line]`; with
`jump`, the line `jump +<pp> pp at the first renewal: <options>`; the column
header, the central line's columns then, with futures, the futures' columns;
the `none` row; then, per (year, recovery), the line `year <c> · <recovery>`,
its rows, and its break-even line(s) tagged `[solved, central case]`.
`<recovery>` reads `permanent`, `full over K years` or `share R over K years`.
The gap column is `B − A` with two options, computed as the difference of the
two PRINTED totals; with three it is runner-up − best with both names. `level`
is the row's printed gap minus the `none` row's. A `disagreement` row's
futures cell reads `<best> <prob_best> disagreement · <mc_best> <mc_prob_best>
of the futures`. `underwater` lists each owned option's years, or `none`.
`affordability` prints each option's `max <ratio> breaches years [...]` or
`breaches none`. The break-even lines come from these templates and no
others, with `lo`, `hi` and `x` the band's edges and the crossing, and "the
next crossing" for an edge another crossing ends:

- `break-even: A is cheaper below lo; too close to call from lo to hi; B is cheaper above hi (crossing x)`
- `break-even: too close to call from no drop to hi; B is cheaper above hi (crossing x)`
- `break-even: A is cheaper below lo; too close to call from lo to a 99% drop (crossing x)`
- `break-even: too close to call from no drop to a 99% drop (crossing x)`
- `break-even: no crossing from no drop to a 99% drop: A is cheaper throughout`
- `break-even: no crossing from no drop to a 99% drop: too close to call throughout`
- `break-even: no crossing from no drop to a 99% drop: too close to call from no drop to hi; A is cheaper above hi`
- `break-even: no crossing from no drop to a 99% drop: A is cheaper below lo; too close to call from lo to a 99% drop`
- for a margin that enters the band more than once, the no-crossing clauses in
  order, joined by `; `, with `A is cheaper from lo to hi` for a decisive
  stretch between two ties
- `break-even: refused (not_two_options): <n> options are priced`

A whole-panel refusal prints `crash panel — refused (<code>): <fact>` in place
of the block.

**The read-back line.** After the `renewals:` lines, in `--read-back` and in
`assumptions.read_back`: `crash panel: drops ...; years ...; recovery ...[;
jump ...]; stated on the command line, not a forecast and not a probability`.
`--read-back short` counts it in its closing line. A refused panel carries no
line.

## Provenance

```bash
uv run hde --print-anchors
```

The registry (`src/hde/anchors.py`): for every engine default its `value`,
`as_of`, `source`, `url`, `rationale`, `band`, `short_cite`, `quoted`, `unit`,
`province`, `retrieved_on`, `kind` (`cited` / `reference` / `neutral` /
`derivation` / `unsourced`), `restatements`, `replaces`, `refresh_group` (which
publishing release prints the figure — see `--refresh-plan` below; empty on
anything undated) and `valid_until` —
the ISO date through which the source says this is the figure, set only where
the source states when it changes (the Québec tax on insurance premiums steps
to 9.975% for premiums paid after 2026-12-31; the 2026 bracket ceilings, basic
personal amounts, Ontario surtax thresholds and TFSA limits are annually
indexed 2026 figures; the Home Buyers' Plan grace window ends 2028-12-31),
empty everywhere else. `retrieved_on` is the date to review by; `valid_until`
is the date the figure stops being the figure, and a run that uses the anchor
past it gets the validity `[warning]` above.

## The refresh work order

```bash
uv run hde --refresh-plan [--refresh-plan-as-of YYYY-MM-DD]
```

The other half of `valid_until` (2026-09-22): the warning says a
figure went stale, this says how to replace it. One JSON document, no config
needed.

Top level: `as_of` (the date it measures against — today unless
`--refresh-plan-as-of` says otherwise, and the only clock this surface reads),
`procedure` (`anchors.REFRESH_PROCEDURE`, the steps of a correct refresh — its
one home, because a refresher in 2027 has the CLI and may not have
`docs/specs/`), `dated_anchors`, `lapsed_anchors`, and `groups`.

One `groups` entry per publishing RELEASE that has a dated anchor, ranked by
earliest `valid_until` then key:

| field | meaning |
|---|---|
| `group` | the release key, matching each member's `refresh_group` |
| `publisher` | who publishes the next edition |
| `edition` | what the next edition is called, in the publisher's own words |
| `url` | where it appears; `""` means the page its anchors already cite |
| `where_to_look` | `url` resolved — the derived list actually to open |
| `checked_on` / `found` | when someone last opened the source and what it showed that day. This is how "nobody has published it yet" is stated: dated and evidenced, so it cannot read as neglect |
| `successor_published` | the source already states the figure that takes effect after the validity date — go apply it on the date rather than going to fetch. The figure itself stays in the anchor's own `source`, `band` and `rationale`; it is not copied here |
| `valid_until` / `days_remaining` / `lapsed` | derived from the members' own dates against `as_of`; stored nowhere |
| `dated` | full `anchor_to_dict` records of the members that carry a validity date |
| `undated_siblings` | full records of the members that do not — a rate whose source names no change to it, which a refresher nonetheless re-reads off the same page |

**Exit code: 3 once any figure has lapsed**, 0 otherwise, 1 on a malformed
`--refresh-plan-as-of`. A registry stating figures their own sources say have
changed is a surface that cannot verify, so it refuses; a figure still in force
is information, not a failure.

A refresh moves `value`, `as_of`, `quoted`, `retrieved_on` and `valid_until`
together across EVERY member of the release and records `replaces` — where a new
edition of an indexed figure is a *scheduled* replacement, not a correction.
`restatements` is the same figure in another convention and is never where a new
year's figure goes. `tests/test_anchor_refresh.py` turns red on a value moved
without its quote, a vintage moved without its validity date, or one sibling
moved without the rest.

The registry also carries **reference tables** — keys
`property_tax.<municipality>`, `school_tax.<province>`,
`home_insurance.<province>` and `mortgage_rate.posted_5y` — which are *not*
engine defaults: nothing falls back to them and the engine never applies one.
They are published figures a user picks from, cited when the user's own number
IS one. Each carries fields the defaults do not need:

| field | meaning |
|---|---|
| `quoted` | the figure exactly as the source prints it, in the source's own notation |
| `unit` | the base the figure is stated on — for a municipal rate, always **assessed** value, which is not market value; for `mortgage_rate.posted_5y`, a POSTED rate (a list price: contracted rates run lower, so it is a ceiling) quoted semi-annually compounded |
| `province` | which province the entry is in — required for `property_tax.*` and `school_tax.*`, because a municipal rate is summed only with its OWN province's school rate |
| `restatements` | the same published figure in another convention, each `{value, why}` — 6.09% posted and 6.1827% effective annual are one figure, so a config stating either may cite the anchor |

`kind: "unsourced"` is the `source: none` state: `value` is `null`, `url`
records what was tried, and `short_cite` reads `source: none`. It is the only
kind permitted to carry no figure, and no other kind may serialize a null
`value`.

The `land_transfer_tax.*` entries are the transfer-tax schedules the engine
applies: one entry per bracket, whose NAME carries the threshold
(`land_transfer_tax.montreal.to_552300` = 1.5%, `…over_3113000` = 4% for the
uncapped top band), plus the first-time-buyer maximums
(`ontario.first_time_buyer_refund_max` $4,000, `toronto.first_time_buyer_rebate_max`
$4,475). Neither Québec schedule refunds anything at closing: `qc.first_time_buyer_rebate`
stays `source: none` (the duty has no rebate) and `montreal.first_time_buyer_rebate`
is a sourced $0 — the city's acquisition program closed to new applications on
2026-07-07. Québec's refundable tax credit for a first home (up to $5,875 of the
duty, on the return) is `qc.first_time_buyer_credit_max`, a reference the
purchase-costs line names for a Québec first-time buyer and the engine never
applies. `quoted` holds each bracket
exactly as the source prints it and `unit` names the base it is levied on.

The `mortgage_insurance.*` entries are the premium schedule the engine applies:
one entry per CMHC loan-to-value band (`premium_rate.ltv_80_85` = 2.80% and so
on), `max_ltv` (95%), `amortization_surcharge` (0.20% beyond 25 years) and the
provincial taxes on the premium (`premium_tax_rate.qc` 9%, `premium_tax_rate.on`
8%). Saskatchewan taxes the premium too but its rate is NOT anchored, so a
`province: SK` config is refused with a pointer to an explicit schedule rather
than charged 0%.

## Library

Everything the CLI uses is exported from `hde`
(`src/hde/__init__.py`): `load_config` / `load_config_dict` → `ComparisonSpec`;
`compute_deterministic`, `run_monte_carlo`; `compute_verdict`;
`load_scenario_prior`; the serializers `det_to_dict`, `mc_to_dict`,
`verdict_to_dict`, `assumptions_to_dict`, `anchors_to_dict`, `read_back_lines`
(`short=True` for the gist shape's block);
`all_warnings`.
(The MCP server that once wrapped these was removed 2026-09-01. The connector,
`hde.connector`, is a second door onto the same run: its comparison renders from
`hde.run`, and its source lookup serves `anchors_to_dict`, the function
`--print-anchors` prints.)

## The `tax:` block (2026-09-05)

The tax treatment of the two sides' money (`docs/specs/2026-09-05-tax-treatment.md`,
`docs/reference/CONFIG_SCHEMAS.md` § The `tax:` block) reaches every surface:

- `warnings`: without the block, when the renter holds capital — `rent: invested
  capital $D earns r untaxed — no tax: block, so tax on the taxable share is not
  modelled (toward renting); state where the savings sit (tax.renter_capital)`;
  with it, the capital-spread warning quotes the blended after-tax rate and
  attributes the term to the cause that carries it — a rate spread alone, the
  tax alone (in which case it says so and that setting the two rates equal
  changes nothing), or both with their dollar split, each cause naming the
  input that moves IT (`tax.renter_capital` for the taxable share's drag,
  `tax.retirement_marginal_rate` for the FHSA rollover haircut) — and
  three more can fire: the real-mode inert deflator (`tax: real mode with
  inflation_rate=0 …`), a TFSA share above the cumulative room
  (`tfsa.cumulative_room_since_2009`), and like-for-like (`tax: like-for-like —
  <option> cash_available $X + HBP $H = $Z while rent.invested_down_payment is
  $D …`).
- `assumptions.tax`: `null` without the block; otherwise `marginal_rate`,
  `marginal_rate_source` (`typed` | `resolved`), `marginal_rate_detail` (the
  bracket derivation), `province`, `income`, `taxable_return_treatment`,
  `inclusion_rate`, `inclusion_applied`, `retirement_marginal_rate`,
  `retirement_rate_source`, `renter_capital` (`tfsa`, `rrsp`, `fhsa`,
  `fhsa_derived`, `taxable`, `total`, `total_derived` — true when
  `rent.invested_down_payment` was omitted and IS the sum of the shares,
  2026-09-08 — `refunds_added`), `after_tax_factor`,
  `blended_rate`, `drag_at_horizon` / `drag_pv`, `haircut_at_horizon` /
  `haircut_pv`, `fhsa` (`balance`, `years_until_purchase`, `contributions`,
  `refunds`, `share_at_year0`, `lifetime_remaining`) or `null`, `hbp`
  (`withdrawal`, `limit`, `tranche`, `repayment_years`, `first_repayment_year`,
  `legs` per owned option: `outlays_pv`, `rebuilt_at_horizon`, `rebuilt_pv`,
  `hbp_repayment_pv`) or `null`, and `principal_residence_exempt_fraction`.
- `assumptions.lines` and the read-back gain a `tax` section after `purchase
  costs`: the `tax:` line (the rate and its source, the sheltered/taxable split,
  the drag applied, the FHSA rollover haircut, the owner's exemption) and one
  `<option> hbp:` line per financed first-time purchase; the `<option>
  financing:` head shows `+ FHSA refunds $R + HBP $H` and closes with an `fhsa:`
  clause. Exact shapes in CONFIG_SCHEMAS.md.
- `deterministic.<owned>.breakdown.hbp_repayment_pv`: always present (0.0
  without an HBP); the text report prints it only when non-zero. The rent
  breakdown's `invested_capital_pv` is `D + refunds` and
  `invested_dp_benefit_pv` the after-tax terminal value (glossary).
- The renter's capital is DERIVED when `rent.invested_down_payment` is omitted
  beside a `renter_capital` block (2026-09-08): the sum of the shares plus the
  derived FHSA share. It is then neither in `defaults_applied` nor a stated
  value: the `rent:` assumptions line reads `invested capital $X (derived from
  tax.renter_capital) at …`, and `assumptions.sources` carries
  `rent.invested_down_payment` with `formatted` `$X (derived from
  tax.renter_capital)` under the class its leaves carry — `assistant` if any
  `tax.renter_capital.*` (or `tax.fhsa.*`) leaf is declared so, else
  `unattributed` if any is undeclared, else `user`; the key itself is not
  declarable, since the config does not set it. Stated beside the block, the
  shares must still add up to it, and a mismatch is refused naming both
  figures; the like-for-like warning reads the derived figure like a typed one.
- Library: `tax_treatment.resolve`, `after_tax_factor`, `renter_terminal`,
  `fhsa_plan`, `hbp_repayment_leg`; `deterministic.renter_terminal_for`,
  `hbp_leg_for`, `hbp_repayment_pv_for`.

## Reference entries added 2026-09-04

`mortgage_rate.contracted_5y_uninsured` (4.35%) and
`mortgage_rate.contracted_5y_insured` (4.01%) — Bank of Canada Valet series
V122667786 / V122667780, the average rate on funds advanced in the 2026-06
reference month, each with the effective-annual `restatement` — sit beside
`mortgage_rate.posted_5y`, whose rationale now points at them by name.
`maintenance.nahb_routine` (0.6% of home value a year — NAHB, *Operating Costs
of Owning a Home*, 2019 AHS, Table 2) is the reference sibling of the uncited
`house.annual_maintenance_rate` default; `maintenance.` is a reference family:
never applied, cited when a `sources:` line declares it. `--print-anchors`
carries every record.

## Near-miss hint on an unmatched cost line (2026-09-04)

Each `reference_matches` entry carries one more key, `nearest`: `null` when the
line matched (`citations` non-empty), when nothing published in the option's
own province lies within 2% of the user's figure, or when the option states no
`province` (its own or the top-level one) — a hint is never offered across
provinces. Otherwise `{name, value, delta, short_cite, unit}`: the registry
name, its published figure, the signed gap `user − published` in the family's
own unit (a rate fraction for property tax, dollars for insurance), and the
anchor's tag and unit. The text line appends it to the `no anchor match`
clause, the gap in percentage points for a rate:

```
property tax $3,340/yr = 0.557% of price [no anchor match — hde --print-anchors;
nearest: property_tax.montreal 0.5556% (Δ +0.0011 pt) — not a match]
home insurance $825/yr [no anchor match — hde --print-anchors;
nearest: home_insurance.qc $813 (Δ +$12) — not a match]
```

It is a hint, not a citation: the match rule is unchanged and a `sources:`
declaration on the near-miss figure is still refused.
