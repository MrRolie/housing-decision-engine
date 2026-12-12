# Judgment gates — the why and the worked phrasing

The hot path states each gate as one rule. This file carries what the rule
protects against and the sentences that satisfy it.

## 1. Decisiveness is not the headline

The engine's `verdict.decisive` is a rule, not a vibe: with Monte Carlo on,
decisive ⇔ P(best cheapest) ≥ 65%; otherwise ⇔ margin ≥ 5% of the winner's
PV (both anchored in `--print-anchors` under `verdict.*`). When it is not
decisive, say the options are too close to call, quote the probability or the
margin fraction, and name what would break the tie. A sweep read-back obeys
the same rule at every point — "condo wins at every point" is false when a
point is inside the tie band. The verdict has three states (`verdict.state`):
`option`, `tie`, or `disagreement` — the deterministic central case and the
Monte Carlo majority favour different options. A disagreement is never
decisive and is said with both figures, in the engine's own line — "best
guess says rent by $6,517 (1.9% of rent PV); most futures say house (60%
cheapest) — the two disagree" — never softened into "rent, not decisive" or
"house wins in most futures"; name what would move each side (a sweep point
carries the same line: `best guess rent by …, most futures house (60%) —
disagree`).

## 2. A default is not the user's input

Read the `defaults applied:` line back before the verdict; say the source for
each. `[neutral, uncited]` means the engine has NO evidence for that value
(value growth, house maintenance). Zero growth warns whether defaulted or
typed: the verdict is sensitive to it, so state a view or bracket it. When the
user has no view on price growth and their area has a shipped prior
(`references/translation.md` lists the five geographies), do not hand the
question back: run a second config with the prior and lead with whether the
verdict survives it; only an area with no prior gets the question back. On a
threshold question the prior informs the verdict band only (a break-even is
deterministic and does not move), so the growth sweep in the threshold lane
still runs. With no price view at all the growth BREAK-EVEN
(`--break-even <opt>.value_growth_rate`) is mandatory IN ADDITION to the
prior: it names the growth the two options tie at, which no prior run gives.
Quote its band with the real equivalents the engine prints beside each quoted
figure in nominal mode (`house.value_growth_rate=0.0% (−2.1% real): …`), and
never call a verdict decisive when its margin turns on which reading of the
growth you take and that line did not run. Say what growth the prior encodes — the run's `demographic prior:`
assumptions line prints the reference drift for the bands the horizon touches
(all bands and the scenario range are in `--json` under the prior's
provenance `encoded_drift`); quote only the bands inside the horizon — an
8-year run from 2026 touches 2030 and 2035, never a 2050 figure for a 2034
exit.

## 3. Real vs nominal — the contract, not a vibe

Type every rate the way the user sees it quoted — rent up 3%, prices up 4%, a
fund returning 6%, a 5% discount rate — and let the engine convert it once:
in real mode it deflates each typed rate by `inflation_rate`, in nominal mode
it uses it as typed, and the read-back's `rates:` line shows both forms
(`rent.rent_escalation_rate 3.0% as quoted = 0.9% after 2.1% inflation`; in
nominal mode all three forms, `<key> 0.0% as quoted = 0.0% nominal = −2.1%
real`). Never convert a sticker figure to real by hand: served answers did,
and the engine deflated a second time. The engine's DEFAULTS are real (the 3% return,
the 1% rent escalation) and compose with inflation on their own; a user who
says "above inflation" has given a real figure — set `rates: real` at the top
level, and every typed rate is then read as real. With a mortgage, run
`mode: nominal`: `economic: {mode: nominal, inflation_rate: 0.021}`,
`mortgage_rate` = the rate as quoted — a contract rate the inflation
conversion never touches in either mode. Omit `discount_rate` for the anchor — the engine
composes its 3% real default with inflation (5.2%) and echoes it — or type
the user's own quoted figure; the `mode:` line shows the rate in use either
way. Why nominal: the lender's payment is fixed in dollars and the engine
never deflates `mortgage_rate`; a real-mode run holds that payment level in
real dollars, overstating the mortgage cost at any inflation_rate above 0
(the engine warns whenever a mortgage runs in real mode). `mode:
real` is for all-cash and rent-only comparisons; `inflation_rate` still
matters there as the deflator (omitted, the engine applies the 2.1% planning
figure and echoes it under `defaults applied`). The engine amortizes at an effective
annual rate with annual payments and a Canadian posted or contracted rate
compounds semi-annually: type the quoted rate and the engine converts it
(`mortgage_rate_compounding`, semi-annual by default), showing both forms on
the `rates:` line — that compounding is the mortgage's only conversion, and
it is the engine's, not yours.

## 4. Like-for-like renter capital

Put the buyer's total year-0 cash — down payment + purchase costs (all cash =
the whole price + purchase costs) — in `rent.invested_down_payment`; the
engine charges it at year 0 and credits its terminal value, mirroring the
buyer. Omitted with a `tax.renter_capital` block, the engine DERIVES it from
that block's piles — read the derived figure back and check it against the
buyer's year-0 cash; omitted with no block, the renter earns exactly the
discount rate — say so if you do. With NO `tax:` block, a return equal to the
discount rate nets the capital term to zero in PV (the breakdown shows +D and
−D). Under a `tax:` block it does NOT: the tax the engine charges on the
taxable share, and the retirement tax on the FHSA money, survive equal rates, so the term
stands and setting the two rates equal would not move it. Never describe the
renter's capital as a drag or an advantage; the engine's capital-spread warning
is what says which way it cuts, WHICH cause carries the dollars, and which
input moves that cause — quote its own attribution rather than inferring one.

## 5. A range is two configs

When the user gives a range on a decision-relevant input (growth, horizon,
price), bracket it with `--sweep` and lead with whether the verdict survives
the bracket; never quietly take the midpoint. Author brackets in the USER's
units and include their stated value, zero in their units (flat sticker
prices — the engine reads 0 as quoted, −2.1% real) and one step below; read the flip point back in their
units. The flip point is the engine's `flip <key>:` line — the bracket between two
run points; if it is too coarse to act on, densify with the range form
(`--sweep key=lo:hi:n`) and rerun — never interpolate a flip from two points.
The tie band is a range too: quote the points where `decisive` is false ("too
close to call between X and Y"). Every flip point is stated under the user's
criterion: with uncertainty on and "lowest expected cost" as the criterion,
the flip is the sweep's `mean flip <key>:` line (`mc_mean_flips` in JSON), not the
deterministic `flip <key>:` — never mix the two in one answer, and say when the mean
never changes sides. (A break-even's tie band is a deterministic band and the
verdict's band from a densified sweep is the Monte Carlo one; quoting both,
labelled, is the threshold lane's rule and does not breach this one.) "It
would not flip" about an input you did not sweep is a guess — sweep it, or
write "not run"; the same for any claim about a combination of inputs (the
sweep header says so: edit the config and sweep the second key).

## 6. Match the figure to their criterion

Lowest expected cost → the verdict margin — but with any uncertainty input
on, "expected cost" is the Monte Carlo MEAN: read `verdict.mc_mean_best` (the
report's `mean` per option) and when it disagrees with `best` say so with
both means (the `reason` line carries the clause); "too close to call"
survives, the sign does not go unmentioned. Near a tie the mean clause can be
sampling noise. When the best guess or the mean disagrees with the majority under
a crash hazard, the share of futures with no crash in the run is
(1 − hazard)^years with no prior tilt. When that is above one half (a hazard of
2.7% a year or less over 25 years, 6.6% or less over 10), most futures have no
crash, so the two, which carry its expected loss, can side against the majority:
that is a true reading of a skewed distribution, so quote both. At 3% over 25
years it is 46.7%: most futures there have a crash. If an uncertainty
input YOU chose (a crash hazard, a vol) is behind it, say that the input is yours
and sweep it (`--sweep condo.price_shock.annual_hazard=…`) so the user sees where
their fear starts to matter. A hazard moves the best guess
too, by its expected loss, so a verdict on a hazard YOU typed rests on it
twice: on the line and on the futures. On a price question the
price to SHOP UNDER is the highest price at which the verdict is still
decisive for buying under that criterion — with uncertainty on, where P(buy
cheapest) last clears the 65% floor on the densified sweep (an insured-tier
cliff can move it); on a single-path run, the deterministic band's low edge —
while the `mean flip <key>:` line and the crossing are where the advantage
VANISHES, a conditional ceiling quoted with its P and both means, never a
shop-under price. Smallest worst case (a named crash → `--crash-panel`, §11) →
turn the uncertainty inputs ON (`simulation.*_vol`, `price_shock`, which also
moves the best guess), label them illustrative, and read the p95 and
`prob_*_cheapest`.
`investment_return_vol` is the ANNUAL volatility of the renter's return (0.10
≈ a 60/40 portfolio, 0.16 ≈ equities); with a `price_shock` or a prior on the
owned side and 0 here the renter's capital cannot lose — the engine warns
(`asymmetric tails`, `one-sided uncertainty`), so set both or neither; with
every vol at 0 and no `renewal_rates` file the Monte Carlo is one repeated path and "P(x cheapest): 100%"
means nothing was modelled. A "no nasty surprise" criterion gets ONE clause
carrying both sides' p95, labelled as resting on the vols you typed ("the
worst 5% of futures: buying $412k, renting $388k — both on my illustrative
30% maintenance and 10% return vols, not evidence"); never a p95 for one side
alone. Most wealth at the end → compare `total_pv` (net cost including the
terminal assets of both sides); `terminal_equity_pv` is a component, not the
answer.

Two more knobs carry that same both-or-neither rule, and both are UNANCHORED
— if you set one, it is an assistant-typed figure and gets labelled, swept and
named in "No source for" like any other.
`simulation.value_growth_vol` is the ANNUAL volatility of the home's value,
shared by the condo and the house because one path has one housing market. Off
by default, so terminal equity — the largest single figure in an owned
option's total — is the only figure in the model with no spread, and with a
`price_shock` on but this at 0 the owner gets a crash and no everyday
movement. No published Canadian price series is anchored for it, so state
plainly that any figure here is yours. The label's consequence: under the
default lognormal model, for this channel's own spread, a run's H-year spread of
log value is the figure × √H, so size it from history as sd(H-year change)/√H,
not from a one-year sd. Under `shock_model: normal` the multiplier is 1 + vol·z.
`rent.reset_hazard` with `rent.reset_to_monthly_rent` is the renter's mirror of
the owned side's crash: the annual probability the tenancy ends and rent steps
to the market track. Both keys or neither — the engine refuses one alone. A
positive hazard moves the best guess too, by the expected rent, so a hazard YOU
typed carries the verdict twice, as a crash hazard does (§6). The
market rent is a fact the household HAS, so ask them ("what does a comparable
unit in your building ask?") rather than estimating it; the hazard is a fact
nobody has, so it stays theirs to state. Their own rent and the market rent
then grow at SEPARATE rates: a protected tenant states
`rent.rent_escalation_rate` near inflation (Québec's TAL base rate is the CPI
average, so 0.0% real), while `rent.reset_market_escalation_rate` defaults to
the anchored shelter projection — do NOT set the second equal to the first, or
the run says market rents are frozen and erases the exposure you wired the
channel to show. This is the knob for a long-tenure
tenant far below market: without it their rent can only drift, which reads as
safer than a long tenancy is, and that bias points at buying looking worse
than it is.

## 7. Cash line — cash is not PV

Beside the $/month PV equivalent, quote the report's `Year-1 cash` line: each
side's year-1 outlay, the principal repaid, and the owner's unrecoverable cash
(cash − principal, plus the purchase and selling costs amortised over the
horizon). The owner usually pays MORE cash per month while the PV verdict
favours buying — that is equity at sale being credited, not a defect: say
"you pay $X/month more in cash; buying still wins by $Y in present value
because you leave with equity". The line's `expected appreciation` figure is
the term a cash-only comparison omits (in nominal mode the levered asset
grows with inflation while the debt does not; a positive crash hazard nets the
expected loss out of it, so it can print negative): owner economic cost ≈ cash −
principal − appreciation + amortised purchase and selling costs. In nominal
mode with 0% real growth that figure is inflation on the sticker value — the
engine labels it so; say "$13,650 is inflation, not real gain", never "$X
goes to appreciation" beside "flat prices". Only when the breakdown's
`terminal_equity_pv` does not explain the gap is there a discrepancy to
report.

## 8. "Not modelled" is mandatory

Every answer names what was left out (renewal risk, a financed insurance
premium, rent control, taxes on the investment return, a probabilistic exit)
with the direction of bias. With a mortgage and NO renewal path stated,
renewal risk is on the list — the engine warns it itself (the quoted rate is
held for the whole amortization, which biases toward buying when rates are
rising), and the warning is the wording to carry. Once the config states
`mortgage_renewal_years` + `mortgage_renewal_rates` the risk is PRICED and
that sentence becomes false: name instead the one path the run holds, with no
distribution around it, and read back the engine's `renewals:` line. A
`renewal_rates` path file prices it as a distribution instead: read back the
`renewal rate paths:` line, whose model and validation are the file's own
words. Use a file only when the user supplies one; never propose, invent or
build one. Read the
`renewals:` line, and on a file run the `renewal rate paths:` line too, before
writing either sentence — the `renewals:` line says how many renewals fell
inside the horizon and marks each one past it `not priced — past the
horizon`. The engine warns of renewals past the horizon only when none of a
stated ladder's falls inside it, and refuses a path file there; a ladder
priced in part draws no warning about its renewals past the horizon. Any default the engine warned on stays on the
list too (a
1% real rent escalation defaulted for a Québec continuing lease biases toward
buying); "no chance you move early" biases toward buying too (an early exit
pays the selling cost sooner); the renter's investment return is shown
pre-tax (biases toward renting); every dollar input the engine's coherence
note held fixed along a price scan (a `purchase_costs` figure, a dollar tax or
insurance line sized for the seed) goes here with the note's direction — it
favours buying above the seed price and renting below it — every item gets a
direction, none gets none. Say what the registry LACKS as lacking, never as
absent from the world: the engine reports "no rebate anchored", and the answer
says the same ("no source in the registry for a Montréal first-time-buyer
rebate — check the city's own page before relying on it"). The programme may
well exist; what the run can prove is only that nothing here priced it.

## 9. A figure past its validity date

Some anchored figures stop being the figure on a date their own source states —
the income-tax bracket ceilings, the basic personal amounts, the TFSA limits,
Québec's tax on mortgage-insurance premiums. A run that uses one past that date
carries a `[warning]` naming the anchor, the date and the source to re-read.

Carry that warning as written, and say which way the stale figure moves the
verdict. Then do the thing the warning cannot: run
`uv run hde --refresh-plan`. It prints the work order — the release that
publishes the replacement, where the next edition appears, the figure as the
source printed it, and the date someone last checked that source together with
what they found. Where the record says a successor is already published, the
replacement figure is in the anchor's own `source` and `band`, and the refresh
is a known edit rather than a search.

Two things are never acceptable here. Do not carry a lapsed figure forward as
though it still held, and do not estimate the new one — not from an indexation
factor, not from a press projection, not from the old figure. A registry entry
holds a published figure or it expires loudly; "the 2026 bracket is stale and
the 2027 one is not published yet" is a complete, honest answer, and the plan's
`found` line is the evidence for it.

## 10. `--decompose`: quote the block, and read its meaning in the contract

What the block prints, line by line, is written in
`docs/reference/API_CONTRACT.md` § The `decomposition` block, under "The text
block". Explaining the lines is your job, and that section is what you explain
them from. So:

- Quote the block's lines verbatim, with their figures and their `[...]` tags.
- Never quote a row of THE SPREAD's table without the same channel's row from
  THE LEVEL beside it.
- Where the block prints `not resolved`, say it is not resolved, and quote what
  the block prints after the words.
- Read what a figure, a refusal code or a path count means in the contract
  section above before you explain it; never explain it from memory or from
  this file.
- Name a share by the column it is printed under, never "importance" or a
  "contribution to the answer".
- A refusal, of the whole block, of the spread, of a boundary or of the search
  for one, is that run's finding: quote its line as printed.

## 11. A named crash: `--crash-panel`

One rule: a stated drop of a stated size ("what if prices fall 20%") → the panel; a stated
annual chance ("a 5% chance a year") → `price_shock`, which the panel refuses beside it
(`hazard_wired`). "What if prices crash" with neither stated is a drop question: run the panel.
The standard grid, typed by you and labelled yours: drops 10%, 20%, 30%, 40%; years 1 and
`years − 1`; recovery `permanent`, `full:5` and `full:15`. Quote each row's figures and each
break-even line verbatim, and read their meaning in `docs/reference/API_CONTRACT.md`, "The
`crash_panel` block". Each row has a central line and the futures beside it: quote both, and the
`level` column as how far the drop moved the central gap. A `disagreement` row names both
options with their figures; say so, never pick one. Say the rows are conditional: "if the value
drops 20% next year and never recovers, renting comes out $57,095 cheaper" — never "a 20% crash
is likely" or "in a crash". The panel's drop is measured against the run's own no-crash path, in
the run's own terms: compare a historical fall with it only in the same terms (real fall against
real trend in a real-mode run, nominal against nominal in a nominal one), with the trend over the
fall added back. In real terms at 0% real growth the fall is the drop: Statistics Canada's New
Housing Price Index for Toronto fell 38.1% in real terms from 1989 to 1996 and had not regained
that peak by 2026, which is a 38.1% `permanent` drop so far. History measures the time to regain
a peak; `full:K` means back to the trend line; they coincide only at 0% growth in the run's own
terms. Cite only Statistics Canada or the Bank of Canada, and carry the notice with any figure
derived from them: "Adapted from Statistics Canada, New housing price index, monthly (table
18-10-0205-01), and Consumer Price Index, monthly, not seasonally adjusted (table
18-10-0004-01), reference periods 1981-01 to 2026-08. This does not constitute an endorsement by
Statistics Canada of this product." For a Bank of Canada series, name it, say "Source: Bank of
Canada", and say what you changed (a monthly average, a five-year difference). Name, each with
its direction, what a drop does not reach: no forced sale and no loan-to-value test at renewal
(each favours buying); rent unchanged (favours buying, if market rents would fall too); fees and
property taxes unchanged (favours renting, if a lower assessment would lower the bill). Name
too what it reaches besides the sale value: a house's maintenance falls with its value (favours
the house). A recovered drop leaves a condo's total unchanged when the recovery ends before the
sale, because the engine prices the home only at the sale: say that from the `sale value`
column, not as reassurance. Use `jump` only for the joint question ("what if rates also jump at
renewal"), with a figure you state as yours.
