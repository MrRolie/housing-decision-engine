# The answer in a friend's voice (2026-12-09)

Why: the earlier answer assumed the reader knew the engine, and its table was hard to read. The answer now
explains from scratch, the way a friend would, still with tables and charts; right after the short version it
lists the numbers the verdict rests on, so the person can push back on any of them and get a rerun.

This replaces "The answer shape" of `2026-12-05-wait-then-buy.md` (items 1-11 there), which now points here.
Truth stays the floor: every figure is the engine's, every warning reaches the user, every flip said is true.

## The reply, in order

1. The not-advice line.
2. **The short version**: `ranking.lead`, the bands' call in plain words ("Buying now is the expensive
   path. Renting and saving then buying come out about even, so close that a small change in the numbers
   could flip which one wins."). One unquoted plain name per path everywhere the answer quotes (judge11 C4,
   replacing judge10 R3's quoted labels): "buying now" ("buying the condo now" with both kinds), "saving then
   buying", "renting" or "moving out later and renting", "saving without buying" (`ranking.table_name`; the
   table's first column capitalizes it). No name carries a number, so none changes along a range a cell
   reads (rev-r15 B2). The read-back keeps its own names. With no lead (the futures make the call), the old rule 3 stands, in the same voice.
3. **That rests on these numbers. If any is off, say so and I'll rerun it.** (the offer before the table,
   judge10 R5): `ranking.numbers` as a table (the figure / where it comes from / if it's
   different; named `numbers`, not `assumptions`, because the connector's default document cuts every
   `assumptions` key wherever it sits, ruled 2026-12-05), then `ranking.losing_line` when present.
4. **How I worked it out**: `ranking.method_line`.
5. **The comparison**: `ranking.columns` and the rows' `cells`, then `ranking.how_to_read`.
6. **The causes**: "Why buying now costs more" (its insurance and its stretch and lender test, from their
   warnings; the lender sentence ends with which plans its omission flatters, the direction each plan's
   "unpriced" line carries, since the answer quotes it in their place: judge10 T5); "The catch"
   (`ranking.squeeze_line`); then one line on the down payment, verbatim (`ranking.down_line`, judge11
   C4): the wait's down line ("Saving then buying keeps the same 5.91% down; the extra $57,623 stays
   invested, not put down, which is why its money left each month differs.", judge12 J6) followed, when
   it prints, by the whole 20%-down line, lead-in kept (judge12 J7): `ranking.twenty_down_line` opens
   "One more option worth knowing is buying with 20% down after year 4, a year after the 3-year wait."
   ("putting 20% down when you buy after year 3" in the wait's own year; judge10 R6), so the answer
   cannot drop what keeps it out of the verdict. The year it buys is said once (trial 15 A K2: "buying a
   year later … Wait 4 years" read as two years), and its call is the lead's: "That option comes out
   about even with buying now, $8,041 (2.2%) cheaper" (K3; never "too close to call").
7. The charts. The money-left chart draws renting and buying later after the saving through the saving
   years, as the table's cells read; the dashed after-saving line beside solid before-saving lines is
   removed (judge10 T6). The legend names each path as the table does (judge11 C4); what a line needs
   said (the years at home, the saving years, the dashed years, the years a line meets buying now's) is
   the chart's `caption`, drawn under the legend.
8. The remaining warnings, in plain words: at most three, those moving the verdict most, then one line
   "Also in the fine print:" with a few words for each other one, so every warning still reaches the
   person (judge10 R1). The flow bans "engine", "flags" and "nominally" (judge10 R4); the count in
   part 8's heading went with "flags".
9. The closing: offer the fine print; the one question.

## Engine fields (`ranking`)

- `lead` keeps its key; its words are a function of one state, the tie group (judge11 coarsening, trials 13:
  every shade of the state became a step in a cell): one plan inside the band of the cheapest: "X is clearly
  the cheapest; Y and Z cost clearly more than the cheapest."; two or more: "X and Y come out about even, so close that a small
  change could flip it; Z costs clearly more than the cheapest." (the rest only when there is one; "than the
  cheapest", rev-r17 S1, since a plan outside the tie can sit inside the band of one in it). Nothing is ranked inside the
  tie, and the rest have no levels; the plans are named in one fixed order, and where a name holds "and"
  ("moving out later and renting") every name of that list is quoted, in the lead and the cells alike
  (rev-r17 L3). Null under the same rule as before.
- `columns`: "If you...", "Over N years, compared with the cheapest path", "Left each month for everything
  else, year 1", "Year K". Row labels: "Move out in M years and keep renting" (with a move-out year) or "Keep
  renting"; "Save for K years, then buy" (K the purchase year); "Buy now" (each kind named when both are
  priced). Cells: "the cheapest"; "$X more: basically a tie" inside the band; "$X more" outside it; money left
  "$X (after putting $S aside)". The margin's share leaves the cell (the band's call carries it).
- `how_to_read`: what the gap column means, and, with money left, what the monthly columns are: take-home pay
  minus housing costs minus what is put aside.
- `assumptions`: rows `{label, figure, source, if_different, keys}`.
  - **Rows.** The person's own figures first (price, how long they stay, savings, first home, rent at home or
    rent, the apartment's rent, the monthly saving and the wait, income), each a fixed row over its keys; every
    other key the sources mark the person's gets a row in its plain words (beside a wait, not the FHSA's
    years until a purchase: they are the wait's own). Then the headline guesses: the
    mortgage rate (with the renewal "now and at renewal" when the ladder repeats it; a ladder of other rates
    is its own row, "Rate at renewal", and so is a renewal at today's rate whose source differs from the
    rate's, "today's rate again", so a person's quote is never called a guess; the tied row is one figure:
    a break-even on the rate moves its renewal with it, one chain and one cell clause, and the next call
    never asks for the renewal again; a sweep and the lender's stress test move the rate alone, as
    before, judge12 J3, `answer_tables.tied_ladder`), price growth (", just inflation" when it is the run's inflation as
    the person types rates: the inflation rate as quoted, zero in real terms), the condo
    fee, rent growth (the apartment's with a move-out year), the property tax rate, the extra closing costs;
    any key this call breaks even on gets a row too. Guesses that this call broke even on come first, nearest
    flip first (the nearer side's threshold, as a share of the run's value), then the rest in catalogue order.
    Every figure the person or the assistant typed has a row too (judge10 T3: amortization, the renewal term,
    upkeep, insurance lines, closing costs), so the intake can break even on every guess (cap 5 a call, split past it; the amortization searches
    10 to 30 years and the renewal term 1 to 10 with no bracket typed, `break_even.YEAR_BRACKETS`); the
    run's settings (mode, paths, seed, volatilities), the crash inputs and the engine's untyped defaults stay
    out; the flow offers them once, with the fine print in part 9 (rev-r14: "smaller standard figures included").
  - **Savings.** The cash figure, with its accounts in brackets only when they add up to it exactly; the
    renter's invested pile rides the row when it is the same sum, else it is a row of its own.
  - **Source.** "you" (sources: user); "my guess" (assistant); "a published figure" (an anchor the sources
    name); "a standard planning figure" (an engine default); "my guess: no source for where prices are
    headed" (a neutral growth default; other neutral defaults "my guess: no source behind it"); "no source
    given" (typed, no entry; a cost line is found in its list by name, rev-r15 S1). Any sources block lists
    every figure the table prints: a typed figure it leaves out that would print a row is refused before
    the run, at every door, every such key named (judge11 C3; rev-r16 B2 and L1, which dropped the old
    "both user and assistant" condition); so is one that gets a row only once listed (a selling cost, the
    wait's own rate, a switch such as all_cash: rev-r17 S2, one predicate `row_when_listed` for both, read
    key by key, so a typed first home its row calls a guess is refused too); a typed figure the table never
    prints (the run's own settings, the inflation rate) stays unattributed in the fine print, silence
    reported, never inferred. A run pricing one plan prints no table and is not
    refused. A first home not the person's reads "my guess: you didn't say", adding "; a
    first home adds a Québec credit" beside a "no" in Québec, and the closing asks it (judge10 T4).
    The First home row prints on every run that buys, typed or not (an untyped one is the engine's
    "no"); its cell is computed from a run with the switch flipped on every owned plan ("yes: renting
    is no longer about even", or "yes: same answer"), none on the person's own answer (judge12 J1). No anchor's name in a cell: the citation is the fine print's (rev-r14). A key's
    source is its own entry or its nearest block's (a cost line's is its list's). A row over several keys
    is one row only when its parts share a source; else each part is a row of its own, "Income" and
    "Take-home pay", "Paid at home" and "When you'd move out", "Savings" and "Where the savings sit", "Put
    aside each month" and "How long you'd save" (rev-r14 B2); savings accounts of two sources are a row
    each ("In the FHSA"), and the renter's pile of another source is "Kept invested if you rent". No row's
    keys mix sources (pinned by flipping each sourced key in turn). Each cost line is a row of its own.
    "Now and at renewal" only beside a typed ladder of the same source (rev-r14 B1); a guessed rate reads
    "X% (a typical bank rate)", a year count's row reads as a plain question ("How long the mortgage runs
    (amortization)", "Years between rate renewals"; judge11 C4), and no rate in a cell, a row or the lender sentence says "quoted" ("effective" when
    typed so; judge10 R2: "quoted" is the read-back's), and one a wait's loan also opens at adds ", and for buying
    later". Nominal growth of zero reads "stay flat"; zero real growth reads "rise only with inflation, no
    faster" (the lead, 2026-12-09: "0.00% real" is jargon; the fine print keeps the real figure). The reason after "my guess" is the
    assistant's, and the flow asks for it ("no source for X" where nothing backs it).
  - **If it's different**: null on a row whose source is "you", even when broken even (the ruling: rows for
    user figures have no flip cell); else from this call's break-even on the row's key, null otherwise (the flow then asks
    the assistant for the direction). Each point along the key where the short version (`ranking.lead`) would
    change, outward from the run's value, below first, "below X: WORDS; below Y: WORDS; above Z: WORDS"
    (judge11 C1, replacing the closed templates of judge10). The lead and the cell read one value,
    `ranking.lead_state`, the tie group (the plans within the band of the cheapest, unordered; judge11
    coarsening), and the cell's steps are where it changes along the key (`break_even.verdict_steps`,
    `lead_steps`, each `{value, interval, tie}`), so the two cannot disagree. The words
    (`answer_tables._change_words`, each case pinned), every clause naming its subject, never "it"
    (rev-r16 B1):
    - one plan alone: "P is clearly the cheapest";
    - a tie out of one cheapest plan, or one sharing no plan with the tie before: "P and Q come out about
      even";
    - otherwise "Q comes out about even too", "R is no longer about even", or both joined by "and"
      (judge12 J5: the short version's own words; "the tie" was never defined where the reader met it,
      and the shorter of the two fixes the lead offered, the other being a definition on the flow's
      invitation line).
    Two steps on one side closer than 0.05 points (or $5) are one clause at the farther, saying the
    change across both (a run of near steps never stretches a clause past 0.05 points of its first; on
    trial 14 A's upkeep, 1.08% and 1.09% read "above 1.09%: renting is clearly the cheapest"); a pair
    ending where it began says nothing (judge12 J5). A side lists at most two; past them, "…and the answer changes again below X: ask me", X the third, the
    decimals those three figures need and no more (rev-r16 S4). A rate prints two decimals less trailing
    zeros; a dollar figure whole dollars (cents where the figures need them to stay apart), rounded away
    from the run's value (rev-r16 L3), the losing line's figures alike. A whole-number key names the
    first figure past the step, inclusive: "24 years or less: …; 26 years or more: …" (trial 15 A K1:
    "below 25 years" and "above 25 years" with the run at 25), "at" before it under a figure. A
    searched side with no change: "same answer even at X" (the searched end, its trailing zeros dropped;
    judge10 R4) — only when the short version is unchanged over the whole side. No change either way:
    "same answer anywhere from X to Y" (the searched range; the lead's answer). A side a refusal ends, after
    its steps (judge10 T2): "above $6,100, buying now isn't possible with your savings" or "above X, the
    saving never covers the purchase"; X is the last point the loader accepts. An unsettled search, or no
    steps: null. A threshold keeps its two decimals less trailing zeros ("3.1%", "6%"; rev-r15 L1, the
    lead's answer 1). Every figure carries the row's unit: "of the price a year" (upkeep), "of the value a year"
    (property tax), "a month" (monthly money), "a year" (yearly money, growth and escalation), "N years"
    (a count of years); a mortgage rate has none. The oracle (`tests/test_friend_voice.py`, `_check_leads`)
    reads the printed lead, not the cell's scan: between two printed thresholds the lead is one sentence,
    and across each it changes. The losing line still reads `steps` (the dearest plan's wins).
    P is the plan as the run inside that stretch names it (the wait by its purchase year). A two-plan run's
    break-even carries its pair's crossings, not `cheapest_changes`; its steps are read with the same solver
    (`break_even.cheapest_changes`) over the same searched stretch, so its rows have cells too. With a renewal rate
    typed beside the rate as its own figure (another rate, or another source), the cell says "today's rate
    below X": a break-even on the rate leaves that renewal where it is ("same answer even with today's rate at
    1%", "same answer with today's rate anywhere from 1% to 10%"); a renewal tied to the rate (the same figure,
    the same source: "now and at renewal") moves with it, one clause with no figure named (judge12 J3).
- `next_call` (judge11 C2): a guess or default the table prints with no cell read "not tested". Each key,
  not each row (rev-r16 S1: a cell on the rate left the renewal in its row unnamed), each one
  neither this call nor an earlier one of the same answer searched (the request's `break_even_done`,
  the CLI's `--break-even-done`, rev-r16 S2: without it the second call re-listed the first's keys;
  each entry split on commas, an unknown key refused by name, rev-r17 B1)
  and that has a default bracket (`break_even.default_bracket`) is named on a
  "[next call] break even: k1, k2, …" line, five to a line (beside a sweep, 15 // (points + 1), the joint cap: rev-r17 L1) (the connector's cap); the connector closes the
  read-back block with them, and the flow makes the first reply's calls, their cells filling the first
  table's rows verbatim. The rent's growth a Québec-lease warning names is such a default, so it is among
  them whenever the warning fires. None on the person's own figures, published ones, a typed figure nobody
  sourced, one that follows another, or a run where a break-even is refused (three plans, no wait). While
  a call is pending, a losing line that says no guess could flip the answer is held back (it counts this
  call's guesses only). A call carrying `break_even_done` never says "None…" and scopes what it found as
  "Of the other guesses I tested, …"; "None…" comes only from a lone call, with nothing pending and nothing
  searched before, so the flow quotes each call's losing line verbatim (judge12 J2).
- `losing_line`: when the dearest plan is outside the band of the cheapest, the guess rows broken even on in
  this call whose steps (the whole chain, each side) make it clearly the cheapest, at the nearest such point
  each way, in the cells' language, never a "cheapest" inside a tie (judge12 J4): "Of the guesses I tested,
  only one could make renting clearly the cheapest: rate at renewal above 6.08%." / "Of the guesses I tested,
  two could make …: A; B." / "None of the guesses I tested makes buying now clearly the cheapest, within the
  ranges searched." No line with no such row, or when any of those searches is unsettled.
- `method_line`: what the run adds up, each noun only when its part is priced (rent at home, rent, the down
  payment, the mortgage, fees, property tax, upkeep, each other cost line by name, closing costs), the credit
  for what is owned at the end (the home sold, minus selling costs when there are any, and what is left on the
  mortgage; the renter's savings and what they earned), each Québec first-time-buyer credit in today's
  dollars by plan, and "Everything is in today's dollars, so money from different years compares fairly."

## Warning coverage (`warning_notes`)

`covered_by` is "numbers" (the warning's keys each have a row of `ranking.numbers`, or its growth figure is
the growth row's), "causes" (buy-now's stretch or lender-test figure, the lender test, buy-now's mortgage
insurance), or "none". The wait's and renting's stretch warnings are "none": the new shape says them in part 8.

## Removed

The verbatim flip lines in the answer (they stay in the document and the read-back); "What I guessed" and
"What would change the answer" as parts (the table carries both); the stretch section (buy-now's share and the
lender test move to the causes, the others, renting's share after a move-out among them, to the warnings); "Counted for you" (in `method_line`); the margin's
share in the table.

## Measured differences from the hand sample

Recorded in the hand-back of the build that lands this: the plan names in a cell are the engine's ("buying after
year 3", not "saving then buying"); directions read "below"/"above"; the engine names only priced parts.
