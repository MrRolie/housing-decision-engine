# The best guess prices a stated crash hazard — design (2026-11-04)

**Status:** decided, including the rent reset of §4. Measured against main at 08a017b.
**Lineage:** `docs/specs/2026-10-03-crash-stress-panel.md` (the multiplier, the worked households);
`docs/BOARD.md`, the finding that `compute_deterministic` ignores `price_shock`.

"Prototype" below means an exploratory script that wrapped `_compute_condo_option`,
`_compute_house_option` and the two per-path simulators in-process and left the engine unedited. Its
frozen path went through the existing `_drop_step`, which §1.3 forbids for the build; its one failure
on that account is reported there.

**The configs.** The households are the crash panel spec's: `examples/first_time_buyer_montreal.yaml`
plus `condo.mortgage_renewal_years: 5`, `condo.mortgage_renewal_rates: 0.0455`,
`economic.inflation_vol: 0.01`, `simulation.investment_return_vol: 0.10`,
`simulation.other_cost_vol: 0.01`, `simulation.rent_escalation_vol: 0.23`, each declared `assistant`,
5,000 paths, `random_seed` 42.

| household | `years` | `value_growth_vol` |
|---|---|---|
| P1 | 10 | 0.04 |
| P1b | 10 | 0.068 |
| P2 | 25 | 0.04 |
| P2b | 25 | 0.068 |

A cell adds `condo.price_shock` with the stated hazard and severity and `severity_vol` 0.10. The
volatilities and hazards are illustrative sizes, not estimates this spec defends. **Gap** is the condo's
total less the rent's, so a positive gap is rent cheaper.

---

## 0. The problem

`compute_deterministic` never reads `price_shock`. A config that states a crash hazard gets a central
line priced with no crash at any hazard, so the verdict prints `disagreement` however large the hazard
is, and a disagreement is never decisive. On P1 at hazard 0.20, severity 0.2, the mean future has rent
cheaper by $99,448 and rent is cheapest in 91.3% of futures, while the central line has the condo cheaper
by $6,526.

## 1. The rule

The central line's home value is the no-crash value times the expected crash multiplier, for an owned
option whose `price_shock.annual_hazard > 0`. For year t, dimensionless:

```
x    = 1 − h · S
M(t) = x^t
h    = crash_hazard(shock, 1.0)
S    = E[min(m · exp(σz − σ²/2), 1)] = m·Φ(d − σ) + 1 − Φ(d),   d = (σ²/2 − ln m) / σ
```

with m = `severity_mean`, σ = `severity_vol`, z standard normal. S is the expected severity of one crash
as `_apply_price_shock` draws it. The split at `m·X = 1`: below it the draw is `m·X` and the truncated mean
of the lognormal X is `Φ(d − σ)`; above it the draw is 1, with probability `1 − Φ(d)`.

Measured against 4,000,000 draws of the same expression:

| m | σ | S closed form | S sampled |
|---|---|---|---|
| 0.2 | 0.1 | 0.20000 | 0.20002 |
| 0.4 | 0.1 | 0.40000 | 0.40000 |
| 0.6 | 0.6 | 0.55038 | 0.55050 |
| 0.95 | 0.8 | 0.67134 | 0.67118 |
| 1.0 | 0.5 | 0.80259 | 0.80254 |

Below a hazard of 1 this is an expected loss, not a crash in any year, and every sentence the engine prints stays true of that; at 1, §1.7 says what is printed.

### 1.1 Why the product is the mean

Each year's crash is independent of the others and of that year's dispersion, and the dispersion is
mean-preserving under the default lognormal model, so the expected value multiplies year by year. Under
a prior the tilt varies by band and scenario; the central line reads the prior only for provenance, so it
ignores the tilt too and h is fixed at tilt 1.

### 1.2 Legal edges

The loader refuses a hazard or severity outside [0, 1] and a negative `severity_vol` (measured: each
refused with `should be in [0, 1]` or `should be >= 0`), so these are the edges a config can reach:

- σ = 0: S = min(m, 1). The closed form divides by σ.
- m = 0: S = 0. The closed form takes ln 0.
- h·S = 1 (h 1, m 1, σ 0, which loads and runs): x = 0, M(t) = 0 for every t.

A directly built `PriceShockParams` bypasses the loader. σ < 0 follows `_shock_multiplier`, which returns
1, so S = min(m, 1); m < 0 gives S = m, the mean of what the draw does. Φ is `statistics.NormalDist`:
scipy is not a dependency of this package.

### 1.3 One home

One function beside `crash_hazard` in `monte_carlo.py` returns x for a shock. M is x's powers, and nothing
else computes either. The central line reads M; the frozen market channel multiplies by x each year.

**Nothing divides by M.** `_drop_step` computes m(t)/m(t−1). Run through it at h·S = 1, the prototype's
all-frozen path raises `ZeroDivisionError: float division by zero`. So the frozen path takes x directly.

`crash_panel.py:8` says `drop_path` is the one home of the multiplier m(t). That stays true of the panel's
stated drop, and the sentence must stop reading as true of every multiplier on the value.

### 1.4 What M reaches, per option

**M is per option.** A hazard on the house alone is legal, and on it the condo's total does not move. M
goes to `_compute_condo_option` and `_compute_house_option` through their existing `drop_path` keyword,
which is the path that already reaches the sale value and a house's maintenance; it does not go through the
public `compute_deterministic(drop_path=)`.

**The public argument raises beside a hazard.** `compute_deterministic(spec, drop_path=p)` with any owned
`annual_hazard > 0` raises `ValueError` rather than define the combination. The panel's own refusal,
`hazard_wired`, stays and fires first. `run_monte_carlo(drop_path=)` is untouched.

**M reaches present-value lines only:** the sale value (with selling costs) and a house's maintenance.
Cash lines stay crash-free: affordability (`years_*_exceeds`), the ratios, and year-1 cash. The futures'
affordability never reads a crash, so this keeps both sides in one world, and a payment test is not eased
by an expected loss. The kept sentence at `monte_carlo.py:1478` already says the affordability channel
prices maintenance on the central value path. The panel's explicit `drop_path` behaves as it does today.

**Zero is the old call.** With `annual_hazard` 0 or no block, the option-level functions receive `None` and
the central line is unchanged, byte for byte.

### 1.5 `appreciation_year1`

`expected appreciation` is an expected figure, so it carries M(1), and it is the expected CHANGE in value:

```
appreciation_year1 = initial_value × ((1 + g_eff) · M(1) − 1)     (annual_hazard > 0)
appreciation_year1 = initial_value × g_eff                        (otherwise, the same expression as today)
```

`initial_value × g_eff × M(1)` is not that figure. On P1 at hazard 0.20, severity 0.2, the expected change
is −$8,928 and that product says +$9,072. The other branch stays because `(1 + g) − 1` is not `g` in
floating point, and hazard 0 must stay byte-identical.

The figure can now be negative, so three things change: the `if r.appreciation_year1:` gate stays truthy for
it, `serialization.py:1484`'s `${…:,.0f}` must print a negative figure as −$8,928 rather than $-8,928, and
its parenthesis (`value × nominal growth …`) must add that the figure is net of the expected crash loss.

### 1.6 The frozen market channel

`--decompose` freezes channel 1 to "what the central case does". Today that is `shock = None`, which would
stop being the central case. Frozen channel 1 now takes x per owned option with a positive hazard, tilt
ignored, so the all-frozen run equals the central line and the identity holds. `--decompose` does not refuse
a positive-hazard config because of this change.

### 1.7 The read-back

`serialization.py:1544`'s line becomes, for a condo with no prior:

> best guess: the condo's value carries an expected crash loss of 0.40% a year, from a crash chance of 2.0% a year (condo.price_shock.annual_hazard) at an expected severity of 20.0%; that is an average, not a crash in any year; it reaches the sale value, not affordability or year-1 cash

A house says `the sale value and maintenance`. With a prior whose tilt makes the drawn chance differ, the
line prints the chance M prices and ends, separately, `the futures draw the crash at {low} to {high} a year (…×
the prior's drawdown_weight_tilt)`. One figure is never stated as both. Shipped tilts are all 1.0.

At a chance of 1, with no tilt lowering what the futures draw, every path has a crash, so `an average, not a crash
in any year` would be false. With σ = 0 or m = 0 the line says `takes a crash of {S} every year, since a crash is
certain`. With σ > 0 and m > 0 the size still varies, so it says the crash is certain and only its size is an
average. A reset at a chance of 1 is `priced at the market rent … from year 1, since a reset is certain`.

The same holds of the futures: each draws one scenario, so a year a prior's tilt draws at 100% in every scenario has
a crash in every future. Then the line says `that is an average` alone and ends the futures clause with `so every
future has a crash every year`, or `in at least k of the N years`.

## 2. The measured table

Each cell's new central line was measured by passing M as `drop_path` to `compute_deterministic`, which is
the same reach for a condo-only config.

**Headline, over the 48 cells:** today 33 print `disagreement`, 8 `tie` and 7 `option`. With M, 1 prints
`disagreement`, 24 `tie` and 23 `option`. The central line's distance from the mean futures gap falls from
$4,920–$179,038 to at most $2,500. The new central line's sign matches the mean's in all 48; the winner
changes in 32.

**The control, hazard 0** (the same run with no `price_shock`, gap and state unchanged by this rule):

| household | central gap | state | mean futures (SE) | median | P(rent) |
|---|---|---|---|---|---|
| P1 | −$6,526 | tie | −$7,406 (680) | −$5,824 | 0.455 |
| P1b | −$6,526 | tie | −$7,441 (1,048) | −$989 | 0.494 |
| P2 | −$65,652 | option | −$67,129 (959) | −$64,142 | 0.142 |
| P2b | −$65,652 | option | −$66,690 (1,254) | −$58,679 | 0.223 |

### P1 (10 years, vol 0.04)

| h | m | M(H) | no crash in H | today | mean futures (SE) | median | new central | P(rent) |
|---|---|---|---|---|---|---|---|---|
| 0 | - | 1.000 | 100% | −$6,526 tie | −$7,406 (680) | −$5,824 | −$6,526 condo tie | 0.455 |
| 0.01 | 0.2 | 0.980 | 90% | −$6,526 tie | −$1,002 (722) | −$891 | −$221 condo tie | 0.494 |
| 0.02 | 0.2 | 0.961 | 82% | −$6,526 disagreement | +$5,113 (764) | +$4,286 | +$5,972 rent tie | 0.534 |
| 0.03 | 0.2 | 0.942 | 74% | −$6,526 disagreement | +$11,207 (793) | +$10,457 | +$12,053 rent tie | 0.577 |
| 0.05 | 0.2 | 0.904 | 60% | −$6,526 disagreement | +$22,298 (846) | +$20,385 | +$23,890 rent tie | 0.643 |
| 0.1 | 0.2 | 0.817 | 35% | −$6,526 disagreement | +$50,513 (932) | +$51,015 | +$51,663 rent option | 0.778 |
| 0.2 | 0.2 | 0.665 | 11% | −$6,526 disagreement | +$99,448 (981) | +$103,577 | +$100,091 rent option | 0.913 |
| 0.01 | 0.4 | 0.961 | 90% | −$6,526 disagreement | +$5,483 (860) | +$636 | +$5,972 rent tie | 0.504 |
| 0.02 | 0.4 | 0.923 | 82% | −$6,526 disagreement | +$17,332 (992) | +$7,417 | +$18,025 rent tie | 0.550 |
| 0.03 | 0.4 | 0.886 | 74% | −$6,526 disagreement | +$28,968 (1,080) | +$15,628 | +$29,650 rent tie | 0.599 |
| 0.05 | 0.4 | 0.817 | 60% | −$6,526 disagreement | +$49,495 (1,209) | +$35,345 | +$51,663 rent option | 0.668 |
| 0.1 | 0.4 | 0.665 | 35% | −$6,526 disagreement | +$98,791 (1,348) | +$109,617 | +$100,091 rent option | 0.809 |
| 0.2 | 0.4 | 0.434 | 11% | −$6,526 disagreement | +$172,512 (1,273) | +$190,727 | +$173,395 rent option | 0.937 |

### P1b (10 years, vol 0.068)

| h | m | M(H) | no crash in H | today | mean futures (SE) | median | new central | P(rent) |
|---|---|---|---|---|---|---|---|---|
| 0 | - | 1.000 | 100% | −$6,526 tie | −$7,441 (1,048) | −$989 | −$6,526 condo tie | 0.494 |
| 0.01 | 0.2 | 0.980 | 90% | −$6,526 disagreement | −$1,606 (1,065) | +$4,680 | −$221 condo disagreement | 0.524 |
| 0.02 | 0.2 | 0.961 | 82% | −$6,526 disagreement | +$4,525 (1,082) | +$9,880 | +$5,972 rent tie | 0.554 |
| 0.03 | 0.2 | 0.942 | 74% | −$6,526 disagreement | +$10,661 (1,092) | +$15,701 | +$12,053 rent tie | 0.586 |
| 0.05 | 0.2 | 0.904 | 60% | −$6,526 disagreement | +$21,818 (1,113) | +$26,693 | +$23,890 rent tie | 0.639 |
| 0.1 | 0.2 | 0.817 | 35% | −$6,526 disagreement | +$50,133 (1,141) | +$55,850 | +$51,663 rent option | 0.757 |
| 0.2 | 0.2 | 0.665 | 11% | −$6,526 disagreement | +$99,054 (1,124) | +$107,554 | +$100,091 rent option | 0.890 |
| 0.01 | 0.4 | 0.961 | 90% | −$6,526 disagreement | +$4,921 (1,154) | +$7,878 | +$5,972 rent tie | 0.539 |
| 0.02 | 0.4 | 0.923 | 82% | −$6,526 disagreement | +$16,800 (1,240) | +$16,583 | +$18,025 rent tie | 0.580 |
| 0.03 | 0.4 | 0.886 | 74% | −$6,526 disagreement | +$28,526 (1,295) | +$27,523 | +$29,650 rent tie | 0.626 |
| 0.05 | 0.4 | 0.817 | 60% | −$6,526 disagreement | +$49,163 (1,383) | +$50,748 | +$51,663 rent option | 0.690 |
| 0.1 | 0.4 | 0.665 | 35% | −$6,526 disagreement | +$98,601 (1,463) | +$110,573 | +$100,091 rent option | 0.817 |
| 0.2 | 0.4 | 0.434 | 11% | −$6,526 disagreement | +$172,321 (1,334) | +$192,121 | +$173,395 rent option | 0.939 |

### P2 (25 years, vol 0.04)

| h | m | M(H) | no crash in H | today | mean futures (SE) | median | new central | P(rent) |
|---|---|---|---|---|---|---|---|---|
| 0 | - | 1.000 | 100% | −$65,652 option | −$67,129 (959) | −$64,142 | −$65,652 condo option | 0.142 |
| 0.01 | 0.2 | 0.951 | 78% | −$65,652 option | −$57,560 (993) | −$55,522 | −$55,685 condo option | 0.200 |
| 0.02 | 0.2 | 0.905 | 60% | −$65,652 option | −$47,873 (1,004) | −$46,017 | −$46,185 condo option | 0.252 |
| 0.03 | 0.2 | 0.860 | 47% | −$65,652 option | −$38,811 (1,013) | −$36,571 | −$37,133 condo option | 0.297 |
| 0.05 | 0.2 | 0.778 | 28% | −$65,652 tie | −$22,250 (1,025) | −$19,684 | −$20,289 condo tie | 0.388 |
| 0.1 | 0.2 | 0.603 | 7% | −$65,652 disagreement | +$13,499 (1,014) | +$16,692 | +$15,311 rent tie | 0.594 |
| 0.2 | 0.2 | 0.360 | 0% | −$65,652 disagreement | +$63,055 (913) | +$67,429 | +$64,939 rent option | 0.851 |
| 0.01 | 0.4 | 0.905 | 78% | −$65,652 option | −$48,199 (1,083) | −$48,475 | −$46,185 condo option | 0.260 |
| 0.02 | 0.4 | 0.818 | 60% | −$65,652 tie | −$30,318 (1,139) | −$31,437 | −$28,507 condo tie | 0.358 |
| 0.03 | 0.4 | 0.739 | 47% | −$65,652 tie | −$14,160 (1,171) | −$12,375 | −$12,459 condo tie | 0.448 |
| 0.05 | 0.4 | 0.603 | 28% | −$65,652 disagreement | +$13,285 (1,183) | +$19,494 | +$15,311 rent tie | 0.591 |
| 0.1 | 0.4 | 0.360 | 7% | −$65,652 disagreement | +$63,039 (1,085) | +$70,674 | +$64,939 rent option | 0.820 |
| 0.2 | 0.4 | 0.124 | 0% | −$65,652 disagreement | +$111,111 (853) | +$115,178 | +$113,132 rent option | 0.960 |

### P2b (25 years, vol 0.068)

| h | m | M(H) | no crash in H | today | mean futures (SE) | median | new central | P(rent) |
|---|---|---|---|---|---|---|---|---|
| 0 | - | 1.000 | 100% | −$65,652 option | −$66,690 (1,254) | −$58,679 | −$65,652 condo option | 0.223 |
| 0.01 | 0.2 | 0.951 | 78% | −$65,652 option | −$57,665 (1,273) | −$50,521 | −$55,685 condo option | 0.267 |
| 0.02 | 0.2 | 0.905 | 60% | −$65,652 option | −$47,961 (1,259) | −$40,448 | −$46,185 condo option | 0.309 |
| 0.03 | 0.2 | 0.860 | 47% | −$65,652 tie | −$38,909 (1,248) | −$31,978 | −$37,133 condo tie | 0.350 |
| 0.05 | 0.2 | 0.778 | 28% | −$65,652 tie | −$22,370 (1,224) | −$14,498 | −$20,289 condo tie | 0.431 |
| 0.1 | 0.2 | 0.603 | 7% | −$65,652 disagreement | +$13,364 (1,145) | +$20,111 | +$15,311 rent tie | 0.606 |
| 0.2 | 0.2 | 0.360 | 0% | −$65,652 disagreement | +$63,066 (967) | +$68,975 | +$64,939 rent option | 0.839 |
| 0.01 | 0.4 | 0.905 | 78% | −$65,652 option | −$48,336 (1,331) | −$41,184 | −$46,185 condo option | 0.314 |
| 0.02 | 0.4 | 0.818 | 60% | −$65,652 tie | −$30,428 (1,342) | −$23,895 | −$28,507 condo tie | 0.396 |
| 0.03 | 0.4 | 0.739 | 47% | −$65,652 tie | −$14,293 (1,344) | −$5,518 | −$12,459 condo tie | 0.474 |
| 0.05 | 0.4 | 0.603 | 28% | −$65,652 disagreement | +$13,115 (1,312) | +$24,752 | +$15,311 rent tie | 0.603 |
| 0.1 | 0.4 | 0.360 | 7% | −$65,652 disagreement | +$62,902 (1,148) | +$72,319 | +$64,939 rent option | 0.817 |
| 0.2 | 0.4 | 0.124 | 0% | −$65,652 disagreement | +$111,138 (865) | +$115,591 | +$113,132 rent option | 0.959 |

## 3. Where the new central line still disagrees or misses, and why

**A disagreement becomes a tie before it becomes a verdict.** The fix moves the central line; the 65% floor
still gates decisiveness. In the 33 cells that disagree today, 16 become `tie` and 16 become `option`.
P1 at severity 0.2 prints `tie` through hazard 0.05 (P(rent) 0.643) and `option` from 0.10. P2 at severity 0.2
prints `tie` at 0.10 and `option` at 0.20. A `tie` here is a true statement: rent is the best guess and the
majority, and neither clears the floor.

**A jump process's mean is not its median.** When (1 − h)^N is above one half, most futures have no crash
(at P1's 10 years, a hazard of 6.6% or less), so the expected loss moves the mean more than the typical path. One cell of the 48 stays `disagreement`: P1b at hazard 0.01,
severity 0.2, where the central line has the condo by $221, the mean agrees at −$1,606, and the median is
+$4,680 with rent cheapest in 52.4%. It is the one cell whose mean and median have opposite signs, and the
printed disagreement is true of it.

The same thing can happen between two owned options. `examples/rent_vs_condo_vs_house.yaml` with
`simulation.value_growth_vol: 0.04`, 2,000 paths, and `house.price_shock` at hazard 0.05, severity 0.2, today
prints house as best at 51%, with the mean favouring the condo ($364,044 against $369,046). With M the best
guess becomes the condo by $7,057 while most futures say house (51%). The central line now sits with the
mean. The option cheapest most often is not the one with the lowest median: the condo's median ($368,068) is below
the house's ($370,343) too. **This change creates a `disagreement` there, and it is the
true reading of a skewed distribution.**

The mean and median are far apart in the tails of the grid too: P1 at hazard 0.05, severity 0.4 has a mean
of +$49,495 and a median of +$35,345, and P1 at hazard 0.20, severity 0.4 has +$172,512 and +$190,727.

**The remaining miss is not the crash's.** The new central line sits above the mean futures gap in all 48
cells, by 0.57 to 2.37 standard errors, and the hazard-0 control has the same sign and size ($880, $915,
$1,476, $1,038), so it predates this rule and does not grow with the hazard. Its source is not identified
here. The likely candidates are the renter's convexities: the path-level multiplier on rent escalation and
the shock on the invested capital. Out of scope.

**With every channel but the market frozen** the crash is isolated, and the central line and the futures mean
agree within noise. Central less mean, in standard errors:

| config | h | m | σ | paths | condo z | house z |
|---|---|---|---|---|---|---|
| `rent_vs_condo_vs_house` + vol 0.04, both options | 0.15 | 0.6 | 0.6 | 60,000 | −1.06 | −1.15 |
| same | 0.05 | 0.2 | 0.1 | 20,000 | −0.11 | −0.14 |
| same | 0.10 | 0.9 | 1.0 | 20,000 | +0.13 | +0.01 |
| P1's base at vol 0.04 | 0.05 | 0.2 | 0.1 | 40,000 | −1.90 | |
| same | 0.20 | 0.2 | 0.1 | 40,000 | −0.47 | |
| same | 0.10 | 0.4 | 0.1 | 40,000 | −0.68 | |
| P2's base at vol 0.04 | 0.05 | 0.2 | 0.1 | 40,000 | +0.21 | |
| same | 0.20 | 0.2 | 0.1 | 40,000 | +1.08 | |
| same | 0.10 | 0.4 | 0.1 | 40,000 | −0.07 | |

At h 1, m 1, σ 0 every path prices the same total and the central line equals it to the dollar ($658,612
condo, $630,577 house). Using S = m instead of S at the first row's parameters is $10,168 off on the house
and $9,324 on the condo.

**Under a prior** the remaining central-to-mean gap is the prior's drift. It exists today and stays out of
scope.

**The public showcase's central winner flips, and this is the intended output.**
`examples/showcase_demographic_prior.yaml` goes from house by $4,135 (`disagreement`, rent 44%) to rent by
$4,740 (`tie`, rent 44%). Its rent crossing moves from $2,298/mo to $2,421/mo.

**The uncertainty-surface fixture's winner moves too, and only with both rules.** It states a crash hazard and a
reset. Today it prints rent by $31,349, `disagreement`, with the condo at 57%. With the crash alone its rent stays
priced at the sitting tenancy and the best guess is rent by $68,621. With both it prints the condo by $47,392, `tie`,
at 57%, and rent's total goes from $399,507 to $525,284. The reversal register then reads differently: the winner
flips from house to condo at 2.8652% on the renewal rate, and at 1.7975% on the contract rate, which no longer reverses
nothing in its bracket.

## 4. The sibling: `rent.reset_hazard`

The read-back says the central line prices a tenancy that never resets, while the futures draw the reset.
This is the same shape of defect on the renter's side, measured on the same households with a sitting tenant
at $1,850.

An **expected-rent central** would price year t's rent at the probability-weighted mix of the two tracks:

```
q(t)    = 1 − (1 − h)^t                                 chance the tenancy has reset by year t
rent(t) = (1 − q(t)) · own(t) + q(t) · market(t)
```

where `own` and `market` are the two tracks `_pv_reset_series` already escalates, each at its own rate. The
measurement replaced `rent_pv` with this series and kept every other line.

| household | market | h | no reset in H | today | mean futures (SE) | median | expected-rent central | P(rent) |
|---|---|---|---|---|---|---|---|---|
| P1 | $2,300 | 0.05 | 59.9% | −$6,526 tie | −$19,419 (716) | −$17,751 | −$17,820 condo tie | 0.358 |
| P1 | $2,300 | 0.1 | 34.9% | −$6,526 option | −$27,131 (711) | −$26,122 | −$26,249 condo option | 0.302 |
| P1 | $2,300 | 0.2 | 10.7% | −$6,526 option | −$37,554 (710) | −$35,635 | −$37,324 condo option | 0.228 |
| P1 | $2,300 | 0.3 | 2.8% | −$6,526 option | −$44,982 (697) | −$42,847 | −$43,725 condo option | 0.179 |
| P1 | $2,700 | 0.05 | 59.9% | −$6,526 option | −$29,633 (807) | −$26,186 | −$27,803 condo option | 0.317 |
| P1 | $2,700 | 0.1 | 34.9% | −$6,526 option | −$44,585 (821) | −$43,930 | −$43,685 condo option | 0.235 |
| P1 | $2,700 | 0.2 | 10.7% | −$6,526 option | −$64,636 (801) | −$64,326 | −$64,557 condo option | 0.127 |
| P1 | $2,700 | 0.3 | 2.8% | −$6,526 option | −$78,093 (751) | −$76,906 | −$76,624 condo option | 0.068 |
| P2 | $2,300 | 0.05 | 27.7% | −$65,652 option | −$112,338 (998) | −$114,159 | −$110,892 condo option | 0.058 |
| P2 | $2,300 | 0.1 | 7.2% | −$65,652 option | −$133,686 (934) | −$136,452 | −$133,361 condo option | 0.029 |
| P2 | $2,300 | 0.2 | 0.4% | −$65,652 option | −$152,843 (851) | −$154,372 | −$152,699 condo option | 0.010 |
| P2 | $2,300 | 0.3 | 0.0% | −$65,652 option | −$160,575 (805) | −$160,219 | −$160,533 condo option | 0.004 |
| P2 | $2,700 | 0.05 | 27.7% | −$65,652 option | −$152,063 (1,306) | −$154,990 | −$150,594 condo option | 0.048 |
| P2 | $2,700 | 0.1 | 7.2% | −$65,652 option | −$192,206 (1,200) | −$200,232 | −$192,818 condo option | 0.019 |
| P2 | $2,700 | 0.2 | 0.4% | −$65,652 option | −$229,168 (976) | −$233,785 | −$229,200 condo option | 0.003 |
| P2 | $2,700 | 0.3 | 0.0% | −$65,652 option | −$244,049 (869) | −$244,755 | −$243,958 condo option | 0.000 |

Today's central line misses the mean by $12,894 to $178,396 across those 16 cells. An expected-rent central
misses by $32 to $1,830, within 2.3 standard errors in every cell. No cell here changes state, because the
central line already names the condo and a reset only moves further that way.

The disagreement appears when the tenant is far enough below market that the central line names rent. Same
households at vol 0.04, market $2,300:

| H | own rent | h | today | mean futures (SE) | median | expected-rent central | P(rent) |
|---|---|---|---|---|---|---|---|
| 10 | $1,500 | 0.05 | +$31,199 rent tie | +$9,375 (789) | +$12,791 | +$11,182 rent tie | 0.590 |
| 10 | $1,500 | 0.1 | +$31,199 rent disagreement | −$4,665 (802) | −$4,049 | −$3,760 condo tie | 0.475 |
| 10 | $1,500 | 0.2 | +$31,199 rent disagreement | −$23,498 (785) | −$23,042 | −$23,397 condo option | 0.340 |
| 10 | $1,500 | 0.3 | +$31,199 rent disagreement | −$36,207 (740) | −$35,009 | −$34,751 condo option | 0.243 |
| 25 | $1,200 | 0.05 | +$86,613 rent disagreement | −$24,174 (1,515) | −$22,962 | −$22,941 condo tie | 0.430 |
| 25 | $1,200 | 0.1 | +$86,613 rent disagreement | −$76,184 (1,384) | −$88,287 | −$77,425 condo option | 0.220 |
| 25 | $1,200 | 0.2 | +$86,613 rent disagreement | −$124,214 (1,062) | −$131,237 | −$124,402 condo option | 0.061 |
| 25 | $1,200 | 0.3 | +$86,613 rent disagreement | −$143,710 (907) | −$145,574 | −$143,472 condo option | 0.015 |

Seven of those eight cells print `disagreement` today, with the mean on the other side of the central line by
up to $230,323. With an expected-rent central none does: they print `tie` or `option`, and the first cell stays
`rent` `tie`.

### 4.1 The rule

The central line prices that expected rent, by the same rule as M, with `q(t)` at `h = rent.reset_hazard`:

- **It reaches present-value lines only.** `rent_pv` moves. The cash lines, `years_rent_exceeds`, the ratios
  and `cash_year1`, stay on the sitting tenancy. The futures' affordability does read each path's reset, so on
  this line the two sides differ as they do today; a payment test is not moved by an average.
- **One home.** One series function beside `_pv_reset_series` takes the two tracks' rate sequences and yields
  the mix. The central line passes constant rates, the frozen shelter channel passes its path's rates, and the
  story curve reads the same series.
- **Frozen channel 5 prices the same mix**, so the all-frozen run equals the central line and the identity holds.
  The shelter row then measures futures against the expected rent. `--decompose` does not refuse a reset.
- **Hazard 0 is the old call**, byte for byte: the function is not reached.
- **A hazard with no market figure raises.** The loader already refuses it. Built directly, `compute_deterministic`
  raises as `run_monte_carlo` does, rather than pricing no reset for a user who stated one.

### 4.2 The read-back

`serialization.py`'s reset line becomes:

> best guess: the rent is priced at the expected mix of your rent and the market rent of $2,300/mo (rent.reset_to_monthly_rent), from a reset chance of 5.0% a year (rent.reset_hazard), 40.1% by year 10; that is an average, not a reset in any year; it reaches the rent's present value, not affordability or year-1 cash

### 4.3 What it reaches

| caller | with the expected rent |
|---|---|
| `_compute_rent_option`, `rent_pv` | the mix, gated on `reset_hazard > 0` |
| `_simulate_rent_pv_once`, frozen shelter | the mix on the path's own rates; no draw |
| `_cumulative_cost_curves`, the rent flows (`story_plots.py:315`) | the same series, so with no `tax:` block the curve ends at the central line |
| `--sweep`, `--break-even`, the rent crossing, `sweep_rent_totals` | re-solved through `compute_deterministic`. `rent.reset_hazard` and `rent.reset_to_monthly_rent` now move the central line |
| `--crash-panel` | it does not refuse a reset, so a row's central rent carries the mix on both sides of its comparison, and its futures draw the reset as before |
| `config.py`'s decisiveness warning | names `rent.reset_hazard` beside any `price_shock`: `which itself carries the expected loss from {keys} and the expected rent from rent.reset_hazard` |
| `_annual_costs_for_option`, `years_rent_exceeds`, `cash_year1` | unchanged |
| `reversal_gate` | unchanged: moving `rent.reset_hazard` moves the other options' arrays (clause (a)), measured `condo, house` on the uncertainty-surface fixture |

Sentences: `serialization.py`'s reset line and `best_guess_lines` docstring; `docs/reference/API_CONTRACT.md`'s
best-guess paragraph and its pin at `tests/test_events_one_world.py:866`; `docs/reference/ARCHITECTURE.md`, the
deterministic rent row and the lease-reset channel; `models.py`'s `RentParams` note; `input_schema.py`'s
`reset_hazard` note; `.claude/skills/hde/references/gates.md`'s reset paragraph; `monte_carlo.py`'s frozen-shelter
comment.

## 5. Everything this reaches

### 5.1 Callers, each run through the prototype

The hazard config is P2 plus `condo.price_shock` at hazard 0.05, severity 0.2 (call it P2-5), or the showcase.

| caller | today → with M (measured) |
|---|---|
| central totals, P2-5 | condo $377,856 → $423,220; `terminal_equity_pv` −$204,176 → −$158,813; gap condo by $65,652 → by $20,289 |
| `--sweep condo.price_shock.annual_hazard=0.01,0.05,0.2` (`sweep.py:415`) | flat at condo by $65,652, `no flip` → condo by $55,685, condo by $20,289, rent by $64,939, and a flip line |
| `--break-even rent.monthly_rent`, `--break-even condo.value_growth_rate` | re-solved on the new line through the same call |
| `--break-even condo.price_shock.annual_hazard=0:0.5` | `cheaper_throughout: condo` → a crossing at 7.70%, tie band 4.90%–11.12%. Without a bracket it still refuses (`only money and rate inputs get a default bracket`), today and after |
| `--decompose`, showcase | identity holds: `all_frozen_deviation` 0.0, not refused. The market row goes from resolved +$11,747 to unresolved −$745 (SE 708); the leading channel from portfolio to population. This is the intended result: the market row now measures futures against the expected loss |
| `--decompose`, P2-5 | identity holds (5.8e-11), market row resolved +$45,847 → unresolved +$545 (SE 1,085). The reversal register's exact crossing on `condo.mortgage_renewal_rates` moves from 7.3861% to 5.4598% |
| affordability, `years_*_exceeds`, `cash_year1`, `principal_year1` | unchanged, as §1.4 requires |
| `unpriced.py:186` (qualifying-rate stress) | unchanged: it reads ratios |
| `--crash-panel` | refuses a positive hazard as today (`hazard_wired`) |
| `appreciation_year1`, P2-5 | $9,450 → $4,855 |
| `_cumulative_cost_curves` (`story_plots.py:246-247`, `:302`) | a second home for the value path: under the prototype the showcase's curve ends at condo $518,779 against central $549,363, and house $514,644 against $542,237. M passes through it, so `tests/test_story_plots.py:173-181` holds as written. The plot's end equals the central line only with no `tax:` block: the curves omit the tax drag and the HBP charge, on main too (`docs/BOARD.md`). Its `paid` curves are present values, so a house's maintenance carries M there as well |
| `story_plots.py:393, :415, :473`, `story_page.py` | read `compute_deterministic`; the showcase's story headline and rent crossing change as §3 says |
| `story_plots.py:866`, act 4's `your assumption` line | no-crash value path with no prior. Its label must say it is before the expected loss when the option has a hazard. Checked in the rendered plot. The prior branch's `after one typical crash` is conditional and stays true |
| `break_even.py:1509`, `monte_carlo` per-path `_financing_pv` | not reached: `_financing_at_zero_value` is bit-identical with and without the hazard on P2-5, and the paths price their own value |

### 5.2 Sentences

Each must be true after the change, and each is read in rendered output:

| where | today | becomes |
|---|---|---|
| `serialization.py:1544` | `priced with no price crash` | §1.7 |
| `serialization.py:1484` | `value × … growth` | §1.5 |
| `config.py:1186`, rendered in `docs/story/STORY.md:8` | `the deterministic line alone says …`, inside a warning that names the hazard as an unstated input | That input now moves that line, so with a positive hazard: `the best-guess line, which itself carries the expected loss from {keys}, says …`. Without one, the same bytes as today |
| `config.py:736` | `no appreciation modelled (neutral)` | with a positive hazard on that option, adds that the best guess still carries the expected crash loss. Without one, the same bytes |
| `models.py:680`, `docs/reference/ARCHITECTURE.md:388` | `a jump process such as price_shock moves the mean without moving the deterministic line` | The central line prices the mean's loss, so a crash alone does not split them (`examples/rent_vs_condo_vs_house.yaml` with `value_growth_vol` 0.04, 200,000 paths and hazard 0.15, severity 0.6, `severity_vol` 0.6 on both owned options: each mean within 0.4 s.e. of its central line). The sentence names what was measured: rent-escalation convexity (the same example with `rent_escalation_vol` 0.23 and 200,000 paths: rent's mean $1,404 above its central line, 18.5 s.e.), a prior's drift, and noise near a tie. `reason` stays as it is |
| `docs/reference/API_CONTRACT.md:88-93` and its test pins, `tests/test_events_one_world.py:639, :866` | `no price crash` | §1.7, for the crash; the reset's half stays |
| `docs/reference/ARCHITECTURE.md:391`, `models.py:562`, `.claude/skills/hde/references/gates.md:184`, `SKILL.md:157` | `initial_value × g_eff` | §1.5. `SKILL.md` has one word of room against its 2,600 cap, so any addition there comes with a cut |
| `docs/reference/ARCHITECTURE.md:460` | the channel's futures | Adds one sentence on what the central line prices |
| `break_even.py:1381` | `compute_deterministic` reads no dispersion input, so a curve over a hazard is a flat line | False of a hazard, a severity and `severity_vol` now, which reaches the line through S's clip (`examples/rent_vs_condo_vs_house.yaml` with `condo.price_shock` at h 0.15, m 0.6, `--no-monte-carlo --sweep condo.price_shock.severity_vol=0,1.0`: the condo $586,874 at 0, $557,267 at 1.0). True of the other `*_vol` keys and correlations. `REVERSAL_LEAVES` stays exactly these two keys. Measured through `reversal_gate` on the uncertainty-surface fixture at 200 paths: from its stated hazard, moving `condo.price_shock.annual_hazard` to 0.20 is 3.24 s.d. off one constant, `house`'s 3.68, and `condo.price_shock.severity_mean` to 0.5 is 1.22, against a tolerance of 1e-9, the other options bit-identical. From a hazard of 0 it also moves the other options, because the crash channel starts drawing. So the comment names hazard and severity as moving the central line and being left out by the licence's own test |
| `docs/reference/ARCHITECTURE.md:359` | `A price-shock block likewise affects only the Monte Carlo` | The expected loss reaches the deterministic engine |
| `config.py:1143` | the tie band `reads no uncertainty input` | it reads a hazard and a severity, and of the dispersion inputs only `severity_vol`, through S's clip |
| `crash_panel.py:8` | `drop_path` is the one home of the multiplier | §1.3 |
| `input_schema.py:298, :492` | `{annual_hazard, severity_mean, severity_vol}` | Adds what the central line does with them |
| `.claude/skills/hde/references/gates.md:125-126, :135-138, :157` | hazard advice | Says the best guess moves with the hazard, so a verdict that rests on an assistant-typed hazard now rests on it twice. §11's `never answer from the hazard channel` is gone: one rule routes a stated drop of a stated size to the panel and a stated annual chance to `price_shock` |
| `monte_carlo.py:902-903, :1461` | channel 1's freeze | Says it applies x |

**Old winner and figures.** `$4,135` appears in `docs/story/STORY.md`, `docs/story/report.txt` and
`tests/fixtures/opted_out/showcase_demographic_prior.json`, and in no hand-written doc: `README.md`,
`PROMPTS.md` and `examples/README.md` name no winner for the showcase (grep, by figure and by `house`). The
story is regenerated. `README.md`'s, `PROMPTS.md`'s and `examples/README.md`'s crash sentences stay true
(`PROMPTS.md:155`: it prices a crash if you describe one).

### 5.3 Also in this change, docs and schema only

`simulation.value_growth_vol` is labelled the ANNUAL volatility. The schema note and
`.claude/skills/hde/references/gates.md:153` gain the label's consequence: under the default lognormal
model, for this channel's own spread, a run's H-year spread of log value is the figure × √H, so size it from
history as sd(H-year change)/√H rather than from a one-year sd. Under `shock_model: normal` the multiplier is
1 + vol·z, so the √H does not hold as stated. That board finding is then deleted, and the central-line finding
at `docs/BOARD.md:459` becomes a landed line.

### 5.4 Tests and goldens that move

Measured by running the whole suite under the crash rule, 29 failures of the 2,670 tests that exist before this
change, and again under the crash and the reset. Each was read for why it fails. **None is a real break of the
engine; every one is an intended move.** `tests/test_story_plots.py:173-181` holds as written. The goldens of the six
hazard-free examples stay unregenerated and byte-identical.

| test | why it moved | what it pins now |
|---|---|---|
| `tests/test_events_one_world.py`, eleven cases on the read-back lines and the contract's list | §1.7 and §4.2 replace both sentences | the new sentences, whole, through two helpers; `test_a_rate_prints_as_none_or_certain_only_when_it_is` also pins the chance by the horizon |
| `tests/fixtures/opted_out/{showcase_demographic_prior,uncertainty_surface,uncertainty_surface.decompose}.json` | they state a hazard, and the fixture a reset | regenerated; §3 explains the moved verdicts |
| `tests/test_rates.py`, the showcase's cheapest option | §3: house becomes rent | `rent` |
| `tests/test_story_plots.py::test_verdict_numbers_match_rendered_result` | that spec's house states a hazard, so its $8,786 margin is 2.9% of its PV and inside the band | the tie title, still derived from the totals passed |
| `tests/test_decomposition_run.py::TestThePublishedFigures`, five tests | §1.6, §4.1: the fixture's all-frozen run is now condo by $47,392 | the portfolio leads the level register at +$52,368 because the margin now runs through the best of the other two options; the tenancy's row is +$4,556; the gap is $96,106. The two tests whose witnesses stopped being witnesses take others: `economy` for a level inside its noise, the fixture at a rent of $1,000 for a resolved level with an unresolved share |
| `tests/test_reversal_register.py`, thirteen tests | the fixture's winner is no longer rent, so its shape changed: the winner flips from house to condo at 2.8652%, not to rent at 1.6052%, the runner-up has two edges, and decisiveness has a crossing | the new figures. The shape the old tests relied on, rent ahead with the house reachable below, is pinned on the fixture at a rent of $1,000. **The contract rate now flips the winner**, at 1.7975%, so `test_the_contract_rate_alone_reverses_no_winner_anywhere_in_its_bracket` became `test_the_contract_rate_flips_the_winner_further_from_what_the_config_states` |
| `test_no_spread`, `tests/test_decomposition_sentences.py`'s `no_spread_constant_below_zero` | `CRASH_EVERY_YEAR`'s best guess now equals every path, so its margin cannot be below zero. It stays in the test on the positive side | a prior with one drift in every scenario, `tests/fixtures/scenario_prior_one_drift.json`, is the negative witness: the best guess reads no prior, so the margin is one figure on every future and below zero |
| `tests/test_decomposition_contract_doc.py::test_a_decisive_boundary_is_identified_on_the_option_its_sides_are_computed_from` | `DECISIVE_FOR_THE_HOUSE`'s winner changed | the witness at a house of $520,000 and a rent of $1,150, where rent wins and stays flat while the house's chance moves |
| `ALL_OTHER`, `NEAR_NONE` and what reads them: `test_the_spread_keys_and_its_refusal`, `test_one_future_on_the_other_side_prints_the_table`, the `no_sign_variation` witness | they relied on a near-certain reset the best guess ignored; it now prices the reset, so the winner is cheapest on every path | the one-drift prior again: the condo wins the best guess and rent every future, and at a rent of $1,584 the condo is cheapest in exactly one of 2,000 futures |
| `TestTheFreezeIdentity`, `TestTheIdentityIsGated`, `test_the_identity_refusals_forced_on_a_real_run` | they moved or escaped rent's array, which no longer reaches the fixture's margin once the runner-up is the house | the offset moves the winner's array; the small leak runs without the house |
| `test_the_interacting_rows`, `test_the_refused_fields`, `test_the_text_block_holds_six_kinds_of_line`, `test_the_text_block_prints_the_registers_own_judgments`, `test_the_text_block_prints_the_contract_s_lines_in_its_order_and_no_others`, `test_the_partition_of_the_numbers_is_whole`, the `unchanged` and `scan_mismatch` witnesses | the fixture now has interacting rows and no refused boundary, and its alone shares no longer sum clearly above one | a new corpus run, `rent_ahead`, the fixture at a rent of $1,000, which has the old shape |

## 6. Tests

Each test names the mutation that kills it. All of them read rendered output or a public result unless they
say otherwise.

| # | test | what it pins | mutation that fails it |
|---|---|---|---|
| T1 | `test_expected_severity_is_the_clipped_mean` | S at (0.95, 0.8) = 0.67134, (0.6, 0.6) = 0.55038, (0.5, 1.5) = 0.30609, (0.4, 1.0) = 0.34291 and (1.0, 0.5) = 0.80259 from the function, and `expected severity of 67.1%` in the rendered read-back | `S = m`; remove the clip; swap `d` and `d − σ`; the `m ≤ 0` guard widened to 0.5; the `σ ≤ 0` guard widened to 0.5 |
| T2 | `test_sigma_zero_and_severity_zero_are_legal` | (0.3, 0) gives S 0.3, (0, 0.3) gives M = 1, both through the loader | drop either branch: `ZeroDivisionError` or a math domain error |
| T3 | `test_zero_multiplier_prices_a_worthless_home_on_both_sides` | h 1, m 1, σ 0: central total = every path's total; the all-frozen run is finite and exact | route the frozen step through `_drop_step`: `ZeroDivisionError`, measured |
| T4 | `test_the_futures_mean_agrees_with_the_central_line` | market channel only, 20,000 paths, seed 42, h 0.15, m 0.6, σ 0.6, both options: \|central − mean\| ≤ 3 SE (measured at this seed and count: 0.49 and 0.33) | `S = m`: 14.28 and 13.43 SE, measured; exponent t − 1: 10.3 and 6.83 SE, measured |
| T5 | `test_hazard_zero_is_the_old_call` | `tests/test_opted_out_goldens.py` stays green unregenerated for every hazard-free example; a block at hazard 0 prices the same totals as no block, and prints no crash line; a stated growth's appreciation is exactly `V₀·g` | Multiplying by x = 1.0 changes no float, so that half cannot fail. What fails: dropping the gate on `appreciation_year1` (`(1+g)−1 ≠ g`), dropping the gate on the read-back line, and widening `expected_crash_path` to any block |
| T6 | `test_read_back_says_what_is_priced` | the §1.7 sentence, whole, for a condo and for a house | restore `no price crash`; print m as the loss; print `maintenance` on a condo; omit the cash clause |
| T7 | `test_tilt_is_ignored_and_both_chances_print` | hand-built prior with tilt 2.0: central equals the same config with no prior; the read-back prints the priced chance and the drawn range apart, and at a tilt of 1 prints no second figure. Shipped tilts are all 1.0, so shipped data could not fail this | `crash_hazard(shock, tilt)` in x; print one figure for both; print the drawn range at every prior |
| T8 | `test_maintenance_is_reached` | house `maintenance_pv` = the hand sum of rate × value × M(t), discounted | drop M from maintenance; use M(t−1) |
| T9 | `test_sale_value_is_reached_net_of_selling_costs` | `terminal_equity_pv` = −(V·M(N)·(1−s) − balance)/(1+r)^N by hand; condo and house | M(N−1); M applied after selling costs |
| T10 | `test_hazard_on_one_option_moves_that_option` | a hazard on either owned option alone: the other and the rent bit-identical, that one moved | one M for all owned options, either way round |
| T11 | `test_cash_lines_exclude_the_expected_loss` | `years_*_exceeds`, ratios, `cash_year1`, `principal_year1` equal the hazard-free run on a house config | route M through the public `drop_path`: house affordability falls |
| T12 | `test_public_drop_path_raises_beside_a_hazard` | raises for a positive hazard on either option | delete the guard |
| T13 | `test_public_drop_path_still_runs_at_hazard_zero` | a block at hazard 0 beside `drop_path` runs and equals no block; the panel on such a config still prints rows | widen the guard to "any `price_shock`" |
| T14 | `test_crash_panel_refusal_is_unchanged` | `hazard_wired` is the rendered refusal on a positive hazard, not a `ValueError` | delete `check_panel`'s check, so the raise surfaces instead |
| T15 | `test_expected_appreciation_is_the_expected_change` | P1 at 0.20, 0.2 prints −$8,928, net of the expected crash loss; a positive case; a real-mode 0% case prints a negative figure rather than nothing | `g × M(1)` (+$9,072); `$-8,928`; a gate that hides negatives |
| T16 | `test_decompose_identity_holds_at_a_positive_hazard` | P2-5 and the showcase: not refused, `all_frozen_margin` = `verdict.margin_pv` within budget | leave frozen channel 1 at `shock = None`: `identity_failed` |
| T17 | `test_story_curve_ends_at_the_central_line_under_a_hazard` | the existing reconcile test, parametrized with a hazard on both options, condo and house | drop M from `_owned_financing_flows` or from the maintenance flow: $30,584 off on the showcase's condo |
| T18 | `test_verdict_stops_disagreeing_when_the_futures_support_it` | P1 at 0.20, 0.2 prints rent, `option`; P1 at 0.03, 0.2 prints rent, `tie`; P1b at 0.01, 0.2 prints condo, `disagreement` | M = 1 fails the first two; a `tie` forced on every agreement fails the third |
| T19 | `test_hazard_sweep_and_break_even_see_the_multiplier` | the `--sweep` flip and the 7.70% crossing of §5.1, re-entering the loader at each point | read M once from the base spec |
| T20 | `test_decisiveness_warning_names_what_the_line_carries` | §5.2's wording with a hazard, today's bytes without | either branch's text swapped; the gate widened to a block at hazard 0 |
| T21 | `test_neutral_growth_warning_names_the_expected_loss` | the same two cases for `config.py:736`, per option | apply it to the option with no hazard |
| T22 | `test_annual_vol_note_states_the_root_h_consequence` | the schema note and the skill line carry √H, `lognormal` and `sd(H-year change)/√H` | drop the qualifier; state it unconditionally |
| T23 | `test_showcase_central_winner_is_rent` | `verdict.best` rent, margin $4,740, state `tie`; `STORY.md` regenerated and byte-stable | revert any of the above; a stale story |
| - | `test_a_tiny_loss_never_prints_as_zero` | a loss under the printed decimals says `under 0.01%`, and one just under the whole value says `over 99.99%` | a bare `{:.2%}`; either guard dropped |
| - | `test_act_four_says_its_line_is_before_the_expected_loss` | act 4's legend with a hazard, and without one at hazard 0 and no block | the clause always on; never on |
| - | `test_a_hazard_you_typed_is_named_when_no_futures_run` | §5.2's warning under `--no-monte-carlo`: fires on a typed crash hazard and reset hazard, decisive; silent on a stated one, on hazard 0 and on a vol the line does not read | the gate left at `mc_floor`; the filter dropped |
| - | `test_the_skill_routes_a_crash_by_what_is_stated` | a stated drop to the panel, a stated chance to `price_shock`, the no-crash majority stated with its condition | the old sentence restored; the new one removed; the split stated as holding at any low hazard |
| - | `tests/test_events_one_world.py::test_a_chance_of_one_prints_as_certain_and_not_as_an_average`, `::test_a_chance_of_one_the_tilt_lowers_stays_an_average` | the §1.7 wording at a chance of 1, at h 1 and m 0 with σ > 0 a fixed size, and an average when the tilt lowers what the futures draw | the average's wording at h = 1; the `severity_mean <= 0` arm of the fixed-size test dropped; certain beside a lower drawn chance |
| - | `tests/test_events_one_world.py::test_a_drawn_chance_of_one_is_certain_in_the_futures`, `::test_a_crash_rate_that_varies_by_year_prints_as_its_range` | a drawn 100% in every scenario of every year, of 10 years, of 6 years: `that is an average` and the count; 100% in two scenarios of three: the clause stays; a drawn `over 99.9%`: the clause stays | the clause kept at a drawn 100%; every scenario relaxed to any one; the bound moved off 1; the count's two forms merged |

The rent reset's, in `tests/test_central_expected_rent.py`:

| # | test | what it pins | mutation that fails it |
|---|---|---|---|
| T24 | `test_the_rent_is_the_mix_of_the_two_tracks` | `rent_pv` = the hand sum, each track at its own rate | q(t − 1); the market track at the tenant's rate; the weights swapped |
| T25 | `test_a_certain_reset_is_the_market_track_from_year_one` | h 1: the market track from year 1, on the central line and every path | q(t − 1) |
| T26 | `test_no_hazard_is_the_old_call` | no hazard reaches the closed form exactly and prints no reset line | the gate on `rent_pv` dropped; the gate on the read-back line dropped |
| T27 | `test_read_back_says_what_is_priced` | the §4.2 sentence, whole | `never resets` restored; the annual chance printed as the chance by the horizon; the cash clause omitted |
| T28 | `test_cash_lines_stay_on_the_sitting_tenancy` | ratios, breaches and year-1 cash equal the run with no reset | the mix applied in `_annual_costs_for_option` |
| T29 | `test_the_futures_mean_agrees_with_the_central_line` | shelter channel only: \|central − mean\| ≤ 3 SE | q(t − 1); h/2 on the central line |
| T30 | `test_the_frozen_shelter_channel_is_the_central_line` | the all-frozen run prices the mix; `--decompose` is not refused | frozen channel 5 left on the own-rent track |
| T30b | `test_frozen_shelter_reads_the_path_s_own_inflation` | a reset to one's own rent at one's own rate costs nothing on any path, with the economy live | the frozen market track at the central rate |
| T31 | `test_the_story_curve_ends_at_the_central_line` | the rent's curve ends at its total, at hazards 0.05 and 0.15 | the story's flows left on the own-rent track; its gate widened to 0.1 |
| T32 | `test_the_verdict_follows_the_table` | §4's second table at hazards 0.05, 0.10 and 0.20 | the mix removed |
| T32b | `test_a_market_rent_below_your_own_is_priced_downward` | a market rent below the tenant's: the hand sum on the central line and the frozen shelter channel, and rent `option` at $1,900 own, $1,200 market, hazard 0.2 | `q·max(own, market)` |
| T33 | `test_a_hazard_with_no_market_figure_raises` | a directly built spec raises | the raise deleted |
| T34 | `test_decisiveness_warning_names_what_the_line_carries` | beside a crash and alone | either clause dropped; the gate widened to hazard 0 |
| T35 | `test_a_crash_panel_beside_a_reset_still_prints_rows` | the panel prints rows, and a row's central rent is the mix | the panel widened to refuse a reset; the rent's mix left out of the panel's central line |

A chance by the horizon that a float rounds to 1 prints `over 99.9%` unless h is 1, pinned in
`tests/test_events_one_world.py`.

## 7. Out of scope

- The prior's drift in the central line, which is the remaining gap under a prior.
- The hazard-0 miss between the central line and the futures mean (§3).
- A default bracket for `--break-even` on a hazard.
- `--crash-panel` beside a hazard, which stays refused: a panel row is conditional, and an expected loss on
  top of a stated drop would make it conditional on something else.
