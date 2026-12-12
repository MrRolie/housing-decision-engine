# Living with family, then moving out (design, 2026-12-08)

Status: approved 2026-12-08 as written, with the answers and the two adds under "Rulings"; built.

## Problem

A household living with family pays $0 or a small contribution while it saves. Its plan: stay home N years, then
buy, or move into an apartment at a rent it can look up. The engine cannot state that plan.

- `rent.monthly_rent: 0` is refused ("must be positive", `config.py:2446`).
- At $600 the rent option is staying home for the whole stay: rent is cheapest by 231% (measured), a plan nobody
  holds.

## Shape

The engine already steps rent to market by chance each year: the lease-reset channel, `reset_hazard` with
`reset_to_monthly_rent` (what a comparable unit asks today, carried forward at the rent's escalation). Moving out
is the same step at a known year.

- `rent.monthly_rent` may be 0. It is still refused below 0.
- New key `rent.move_out_year`, Y in 1..H−1: from year Y + 1 the renter pays `reset_to_monthly_rent`.
  `reset_to_monthly_rent` then requires `reset_hazard` or `move_out_year`.
- `move_out_year` beside `reset_hazard` is refused in this slice (two steps on one tenancy is a later question).
- Rent 0 with no `move_out_year` loads, with one warning: the rent option is staying home for the whole stay.

The options then read as the household means them:

- **rent:** stay home to Y, then an apartment.
- **wait:** stay home and save, then buy in year k. The wait already pays `rent_flows` until it buys, so with Y < k
  it moves out first.
- **buy now:** leaves home in year 0.

No new option, no verdict change.

## Intake

Question (2) gains: "rent now (0 if you live with family: then the year you'd move out and what an apartment
costs)". That fills `monthly_rent`, `move_out_year` and `reset_to_monthly_rent`. These are the household's own
facts and are never guessed. As built: "(living with family: 0 or their contribution; move-out year, apartment rent,
"how much could you put aside each month": wait.monthly_saving)", 20 words, so a contributing household is
asked too; the cap is 700 for this clause only. Rule 2's
"after_move_out from its year" (4 words) is paid by four cuts: "run" before economic.mode, "and" to a comma in
question (4), "its" in rule 7, "if above 0" to "if positive" in rule 6. The flow is 700 words.
Judge round 6 (item 5): one trial left the bare noun "move-out year" unasked, so it is now the quoted
question "when would you move out?" (rent.move_out_year), asked whenever the user lives with family.
rev-r6 D4: the saving question moved from (2) to (3), its one home, asked only when a wait is in play.

## Money left

- `series.money_left.rent`, and `wait` before its purchase, step at Y + 1. The existing chart shows the step.
- `series.stretch.renting` is year 1's, the rosiest year at home. It gains `after_move_out`:
  `{year: Y + 1, money_left, housing_share}`, present only with Y.
- Rule 2's renting clause then quotes both: "$M at home, $M' from year Y + 1 in an apartment".
- About 60 B where present, inside 3.9 KB (3,912 B measured at N = 39, about 3,930 B with `cheapest`). Measured before it lands.
  Measured 2026-12-08 at the budget pin's fixture (N = 39, H = 40) with Y added and the apartment at 1.2x the
  rent: 3,996 B at Y = 2, 4,023 B at Y = 38, against the 3.9 KB pin (3,993 B); 3,912 B without Y. The block
  is about 70 B and the stepped rent's money-left figures the rest. Ruled 4.1 KB (4,198 B) the same day, with a
  pin at Y = 38. That pin states a saving, since cost_gap is now refused at home: $1,500 a month measures
  4,095 B at Y = 2 and 20, 4,099 B at Y = 38.
  Ruled 4,300 B (judge round 6, item 1): the 20%-down plan's `sentence` and `within_band` measured 4,044 B
  without Y and 4,261 / 4,260 / 4,256 B at Y = 2 / 20 / 38; the pin holds Y = 2 (the maximum) and Y = 38.
  rev-r6 D3 adds `saving` to `after_move_out`: 4,285 / 4,284 / 4,280 B.

## What moves, what stays

- **cost_gap saving:** at home it saves the whole owning cost, a figure no one at home saves. Refused at rent 0
  (ruling 3 below): refused for a household at home, rent 0 or a move-out year; the refusal tells the
  assistant to ask how much the household could put aside each month. A rent above 0 with no Y still loads.
- **Affordability:** renting's share is 0 to Y; a breach can start only after the move.
- **Monte Carlo:** `rent_escalation_vol` moves the apartment rent as it moves any rent. As first built it did
  not: the path's shock scaled only the own track (the lease reset's market track is the market's, unshocked),
  so at rent 0 the rent's spread was exactly 0. Beside Y the shock now scales the market track too, in the rent
  PV and the wait's rent flows; hazard runs are unchanged. The omitted market rate is echoed under `defaults
  applied` beside Y, as beside a hazard.
- **Byte-identical:** every config without `move_out_year` and with a positive rent, so every golden and example.
  Exceptions: `--print-schema` and the compact contract gain the key.

## Tests first

- Rent 0 with Y: the rent PV equals the hand-summed home flows to Y plus the apartment's from Y + 1.
- Refused: Y = 0, Y = H, Y beside `reset_hazard`, `reset_to_monthly_rent` with neither.
- With Y < k the wait's flows step at Y + 1.
- `after_move_out` is absent without Y.
- Goldens unchanged.

## Rulings (2026-12-08)

1. A contribution counts as rent: the household's own outflow, whoever receives it.
2. The renter's own recurring costs (tenant insurance) run in every year as stated; no second key.
3. At home with a stated monthly saving, the wait uses that saving, never cost_gap. (Corrected by rev-r6: this
   line said the rent option uses it too; the rent option invests no saving, and the like-for-like treatment is
   a separate proposal.) The intake asks "how much could you put aside each month" once, in question (3), when a
   wait is in play: at home, or elsewhere with question (4) (rev-r6 D4: question (2) asked it while (3) said
   cost_gap, which is refused at home); the engine refuses
   cost_gap for a household at home, rent 0 or a move-out year (widened from rent 0 the same day: a $300
   contribution with Y priced cost_gap at $2,766 a month on the example household), telling the assistant
   to ask.
5. The read-back states the step, in the full and the short block, only with Y: "rent: $300/month to year 2,
   then $1,600/month (today's asking rent) from year 3, carried forward at 3.1% a year (1.0% real,
   rent.reset_market_escalation_rate)"; in real mode "… at 1.0% a year, real (…)".
4. An at-home example: `examples/living_with_family.yaml` (illustrative: a 26-year-old with parents in Laval
   paying $300 a month, $35,000 in an FHSA and a TFSA, saving $1,500 a month, a $450k condo, moving out after 2
   years to a $1,600 one-bedroom). Income ($72,000 gross, $4,400 take-home), the condo fee, tax bill and
   insurance are this file's own invented figures; the README's section 8 describes it.

## Siblings found in the build

Each surface drawn around one rent, checked against rent 0 and Y:

- `--break-even` on a money key at 0 searched 0.25x-4x of 0, the single point 0, and said "the high end is one
  the config refuses beyond", which was not so. Refused now: the user gives the bracket.
- `--story` and `--plots` draw one rent the whole stay and solve the flip on 0.25x-4x of it. Refused for a
  household at home (rent 0 or Y), at the CLI before anything prints and in the renderer.
- The one-sided-uncertainty hint offered `rent.reset_hazard` as the renter's remedy; beside Y that key is
  refused, so the clause is dropped there.
- The schema said `reset_to_monthly_rent` carries forward at the own rent's escalation; the code carries it at
  `reset_market_escalation_rate`. The note now says so.
