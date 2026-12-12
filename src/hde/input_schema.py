"""The input contract, emitted as data (agents query the living
schema; docs rot, this cannot). REQUIRED flags and NOTES are hand-curated beside
the machine key-sets; a test pins completeness against `_SECTION_KEYS` so a key
added to the parser without a schema entry fails the suite.
"""
from __future__ import annotations

from typing import Any, Dict

from .anchors import ANCHORS
from .config import _SECTION_KEYS

_NOMINAL_PLANNING = ANCHORS["economic.inflation_rate.nominal_planning"]

# Jurisdictions the registry has no source for, read OFF the registry so the
# note cannot claim "source: none" for a city that has since been sourced.
_UNSOURCED_JURISDICTIONS = ", ".join(
    name.split(".", 1)[1].replace("_", " ").title()
    for name, anchor in sorted(ANCHORS.items())
    if name.startswith("property_tax.") and anchor.kind == "unsourced"
)

# What the loader refuses in an events list, said once for the three options.
_EVENT_REFUSALS = (
    ". A hazard (timing_model: hazard) fires only from max(min_year, hazard_start_year) to "
    "min(max_year, years). REFUSED: two events with one name; min_year past years or above "
    "max_year; expected_year outside [min_year, max_year], or for a hazard outside the years "
    "it can fire; a negative timing_std_years or "
    "cost_vol; a hazard whose hazard_start_year is past years or max_year, or that is 0 in "
    "every year it can fire")

# key -> (required?, note[, required_if]) per section; top-level scalars AND the
# section blocks themselves live under "top". `required` means "required when the
# block is present"; `required_if` states a conditional requirement in the
# validator's own words so the schema and the refusal can never disagree.
_NOTES: Dict[str, Dict[str, Any]] = {
    "top": {
        "years": (True, "analysis horizon in years (>=1)"),
        "discount_rate": (False, "annual discount rate — the household's opportunity cost, "
                                  "DECIMAL (0.05 = 5%), AS QUOTED like every typed rate: the "
                                  "engine deflates it by inflation_rate in real mode and uses it "
                                  "as typed in nominal mode, and the read-back shows both forms; "
                                  "DEFAULT 0.03 real = the anchored investment return (FP Canada "
                                  "2026 PAG 60/40), composed with inflation_rate in nominal mode"),
        "rates": (False, "'as_quoted' (DEFAULT) or 'real' — the convention of every rate you "
                         "TYPE (growth, escalation, return and discount rates; never "
                         "mortgage_rate, a contract rate converted by its own compounding, "
                         "mortgage_rate_compounding, not by inflation): as_quoted means the figure as you see "
                         "it quoted, converted ONCE at load — deflated by inflation_rate in real "
                         "mode, (1 + r)/(1 + π) − 1, used as typed in nominal mode — and the "
                         "read-back's `rates:` line shows both forms; 'real' means your figures "
                         "are already real and are read as before (composed with inflation_rate "
                         "in nominal mode). Anchored defaults are real either way"),
        # Section blocks: all optional, but at least one option must be present;
        # a key marked required inside a block is required only when the block is.
        "condo": (False, "optional block — at least ONE of condo / house / rent must be "
                         "present; keys marked required apply only when the block is present"),
        "house": (False, "optional block — at least ONE of condo / house / rent must be present"),
        "rent": (False, "optional block — at least ONE of condo / house / rent must be present"),
        "income": (False, "optional block; annual_income enables affordability ratios, "
                          "monthly_take_home money left each month"),
        "wait": (False, "optional block — rent now, buy the house or condo later: a fourth "
                        "option, 'wait', priced on the same paths as buying now and renting "
                        "and ranked by the one verdict. The household rents, keeps "
                        "rent.invested_down_payment invested and saves each month; it buys "
                        "the named owned block in the first year from wait.years on in "
                        "which the pile covers buying now's down-payment share of the "
                        "then-price, the buffer and the closing costs: cash needed at "
                        "closing (before any first-time-buyer credit). NEEDS a rent: block "
                        "and the owned block; a financed one needs economic.mode: nominal "
                        "and a premium schedule (mortgage_insurance: auto or explicit). "
                        "REFUSED beside market_scenario, renewal_rates, --crash-panel, "
                        "--decompose, --story and --plots, with a tax.fhsa still saving "
                        "(years_until_purchase > 0), tax.hbp_withdrawal or "
                        "tax.renter_capital.rrsp > 0, and when the best-guess pile never "
                        "covers the purchase by years − 1 (the refusal quotes the monthly "
                        "saving that would)"),
        "simulation": (False, "optional block; Monte Carlo + uncertainty knobs"),
        "economic": (False, "optional block; real (default) vs nominal mode"),
        "market_scenario": (False, "optional block; demographic prior (path + geography)"),
        "renewal_rates": (False, "a renewal-rate path file the USER supplies (schema "
                                 "hde.renewal_rate_paths), written by a model fitted outside the "
                                 "engine; an assistant never proposes, invents or builds one"),
        "tax": (False, "optional block — the tax treatment of the two sides' money "
                       "(docs/specs/2026-09-05-tax-treatment.md): the renter's TAXABLE share earns "
                       "the after-tax return (sheltered TFSA / RRSP / FHSA shares untouched), the "
                       "owner's principal-residence exemption is named, and for a first_time_buyer "
                       "the FHSA refunds and a Home Buyers' Plan withdrawal join the day-one cash. "
                       "Absent = neither side taxed (the engine warns when the renter holds "
                       "capital). Keys: marginal_rate, renter_capital, taxable_return_treatment, "
                       "retirement_marginal_rate, fhsa, hbp_withdrawal"),
        "province": (False, "QC | ON | other — the jurisdiction whose tax on insurance "
                            "premiums applies to a mortgage-insurance premium (CMHC: the "
                            "tax 'can't be added to the loan amount', so it is cash at "
                            "closing). REQUIRED with mortgage_insurance: auto; an option "
                            "may override it (an Ottawa-vs-Gatineau config prices two "
                            "provinces at once). Rates: QC 9%, ON 8%, other 0%. Québec's "
                            "rate rises to 9.975% for premiums paid after 2026-12-31 "
                            "(Bill 99) — the engine applies 9% and names it. SK taxes the "
                            "premium but its rate is not anchored: state an explicit "
                            "schedule instead of being charged 0%. QUOTE THE CODE — "
                            "province: \"ON\" — an unquoted ON (or NO / YES / OFF) is a YAML "
                            "boolean and is refused with that hint"),
        "sources": (False, "optional block; WHO stated each value — a mapping from a dotted "
                           "config key the config actually sets (e.g. rent.monthly_rent, "
                           "simulation.investment_return_vol, house.events for a whole list) to "
                           "'user' (the user's own figure), 'assistant' (a value typed on their "
                           "behalf) or 'anchor:<name>' (a name from --print-anchors). It changes "
                           "no figure the engine computes: it splits the assumption echo into user-stated / "
                           "assistant-typed / anchor-sourced / unattributed lines, and lets the "
                           "engine warn when the verdict's decisiveness rests on uncertainty inputs "
                           "the user never stated (with no Monte Carlo, only on a crash or rent-reset "
                           "hazard, which the best guess itself carries). Declare a key that the config does not set, a "
                           "value outside those three forms, or an anchor name outside the "
                           "registry, and the load refuses. With any sources block (an "
                           "anchors-only one included), every typed figure or switch that prints a row in "
                           "the answer's table (ranking.numbers), or would once listed, must be "
                           "listed, or the run is refused naming the keys. "
                           "<option>.mortgage_renewal_rates is "
                           "user | assistant only: an anchor: declaration on it is refused at "
                           "any figure, a renewal rate being a stated scenario no anchor "
                           "forecasts (mortgage_rate, today's contract, may cite one). An "
                           "other_recurring_costs LINE is "
                           "declared by NAME — <option>.other_recurring_costs.<line name>."
                           "annual_amount (or .escalation_rate) — so a $813 insurance line "
                           "may declare anchor:home_insurance.qc and a dollar tax line "
                           "anchor:property_tax.<municipality> (compared as amount ÷ "
                           "initial_value, the read-back's own probe); the bare list key stays "
                           "user | assistant only, and an unknown line name is refused naming "
                           "the lines that exist"),
    },
    "condo": {
        "initial_value": (True, "purchase price in DOLLARS (480000, not 480)"),
        "value_growth_rate": (False, "annual price growth, decimal, AS QUOTED — the engine "
                                       "deflates it by inflation_rate in real mode and uses it as "
                                       "typed in nominal mode; the read-back shows both forms; "
                                       "default 0.0 real — neutral, no universal long-run real "
                                       "default; set your view or a market_scenario prior. With a "
                                       "prior, its drift is ADDED to this base in the Monte Carlo; "
                                       "the deterministic line uses this base alone"),
        "monthly_fee": (True, "condo fee, $/month — REQUIRED whenever a condo: block is "
                             "present; use 0 for a fee-free unit"),
        "fee_escalation_rate": (False, "annual fee growth, decimal, AS QUOTED (converted once at "
                                       "load like value_growth_rate); default 0.0 real — fees "
                                       "track inflation"),
        "down_payment": (False, "$ paid at purchase; with mortgage_rate + mortgage_term_years "
                               "it is the capital structure", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "cash_available": (False, "$ of cash you bring to the closing table — an ALTERNATIVE to "
                                   "down_payment, never both: the engine nets purchase_costs out of "
                                   "it and the remainder IS the down payment (financed_purchase_costs "
                                   "ride the loan and are NOT netted). Use it when you know the pile "
                                   "rather than the split; the assumptions line shows the netting, and "
                                   "the loan-to-value and the 20% mortgage-insurance test read the "
                                   "computed figure. Like-for-like rent.invested_down_payment = this "
                                   "number", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_rate": (False, "the lender's rate AS QUOTED, decimal — a contract rate, never "
                                "converted by inflation; the engine converts it ONCE by its "
                                "compounding (mortgage_rate_compounding, default semi_annual: "
                                "(1 + r/2)^2 − 1) to the EFFECTIVE ANNUAL rate the ANNUAL level "
                                "payment uses, and the read-back's `rates:` line shows both "
                                "figures. No quote in hand? "
                                "`hde --print-anchors` → `mortgage_rate.posted_5y`, the Bank of "
                                "Canada's weekly POSTED 5-year conventional rate: a list price and "
                                "so a CEILING — contracted rates run lower, and the anchor's "
                                "rationale carries what borrowers actually paid", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_rate_compounding": (False, "how mortgage_rate was quoted: 'semi_annual' (DEFAULT — "
                                             "the Canadian fixed-rate convention the registry's "
                                             "mortgage_rate.* restatements encode; the engine converts "
                                             "the quote to its effective annual rate, (1 + r/2)^2 − 1) "
                                             "or 'effective_annual' (the figure is already the effective "
                                             "annual rate and is used as typed)"),
        "mortgage_term_years": (False, "amortization term in years","owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_renewal_years": (False, "the RATE contract's length in years — the "
                                          "Canadian \"term\", at most 5 on a fixed rate, NOT "
                                          "mortgage_term_years (the amortization). With it the "
                                          "engine re-amortizes the remaining balance over the "
                                          "REMAINING amortization at each renewal: the payment "
                                          "steps, the affordability ratio steps with it, and the "
                                          "read-back prints the schedule. Omitted, one rate is "
                                          "held for the whole amortization and a warning says "
                                          "renewal risk is not modelled",
                                          "requires mortgage_renewal_rates — the two renewal keys "
                                          "travel together — or a renewal_rates.path file, which "
                                          "supplies the rates and refuses mortgage_renewal_rates"),
        "mortgage_renewal_rates": (False, "the rate charged at each renewal, decimal: ONE figure "
                                         "applied to every renewal, or a list in order whose LAST "
                                         "entry carries forward. Quoted exactly like mortgage_rate "
                                         "and converted the same way by mortgage_rate_compounding. "
                                         "NO DEFAULT AND NO ANCHOR: no defensible forward rate path "
                                         "exists, so this is a scenario you state, never a forecast "
                                         "the engine makes, and sources: refuses an anchor: "
                                         "declaration on it (declare it user or assistant) — "
                                         "bracket it with `--sweep "
                                         "house.mortgage_renewal_rates=0.03:0.08:6` (each grid "
                                         "point replaces the whole path with one flat figure, and "
                                         "the run says so). ONE RATE PER RENEWAL: a 25-year "
                                         "amortization on a 5-year term renews FOUR times and the "
                                         "first entry is the rate at the FIRST renewal, not the "
                                         "opening term — more rates than renewals is refused, "
                                         "naming both counts. A renewal past simulation.years is "
                                         "priced by nothing, and the run warns rather than "
                                         "reporting it as a step it took",
                                         "requires mortgage_renewal_years — the two renewal keys "
                                         "travel together"),
        "all_cash": (False, "true = the whole price is paid at purchase, no financing", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "selling_cost_rate": (False, "fraction at sale; DEFAULT 0.05 — seller-side "
                                       "commissions 4–5% + notary (WOWA 2026); "
                                       "dominates short horizons"),
        "purchase_costs": (False, "$ paid at purchase (year 0, undiscounted, outside the "
                                   "affordability ratio): land-transfer/welcome tax, notary, "
                                   "inspection, a mortgage-insurance premium paid in cash; "
                                   "default 0 — warns when an owned option models no purchase "
                                   "or carrying costs. Use purchase_costs_rate instead when the "
                                   "price is the thing being swept or solved"),
        "purchase_costs_rate": (False, "closing costs as a FRACTION of the price (0.03 = 3%) — an "
                                        "ALTERNATIVE to purchase_costs, never both: the loader "
                                        "derives the dollars from initial_value on EVERY load, so "
                                        "--sweep / --break-even on the price re-derive them (a "
                                        "dollar figure stays sized for the seed price and moves the "
                                        "threshold it reports); cash_available nets the DERIVED "
                                        "figure"),
        "property_tax_rate": (False, "annual property tax as a FRACTION of value (0.0085 = 0.85%/yr) "
                                      "— an ALTERNATIVE to an other_recurring_costs tax line, never "
                                      "both: the loader derives the bill from initial_value on EVERY "
                                      "load, so a price sweep or break-even re-derives it, and it "
                                      "escalates at this option's value_growth_rate so it stays that "
                                      "fraction of the home's value. No default: absent means no "
                                      "property tax is modelled, and the missing-costs warning "
                                      "fires only if other_recurring_costs is empty too"),
        "financed_purchase_costs": (False, "$ rolled INTO THE LOAN at purchase — a financed "
                                            "mortgage-insurance premium (CMHC/Sagen, due under 20% "
                                            "down): raises the payment and the balance, never year-0 "
                                            "cash; requires the mortgage block; default 0. The MANUAL "
                                            "path: prefer mortgage_insurance: auto, which derives the "
                                            "premium from the anchored schedule and re-derives it at "
                                            "every --sweep / --break-even grid point. Refused together "
                                            "with mortgage_insurance (double counting)"),
        "mortgage_insurance": (False, "'none' (DEFAULT — nothing priced; beside a wait: block, the "
                                       "financed option bought later defaults to 'auto' when a "
                                       "province is set), 'auto' "
                                       "(the anchored CMHC schedule — --print-anchors lists every "
                                       "band), or an explicit {bands: [{ltv_max, rate}], "
                                       "premium_tax_rate} schedule for your lender's own sheet. With "
                                       "auto above 80% loan-to-value the engine picks the tier on the "
                                       "loan BEFORE the premium, ADDS the premium to the loan, and "
                                       "pays the provincial tax on it in CASH — counted in "
                                       "purchase_costs either way, so netted out of cash_available when stated "
                                       "(CMHC: the tax 'can't be added to the loan amount'). Adds "
                                       "0.20% when mortgage_term_years exceeds 25. Needs province; "
                                       "refuses all_cash, financed_purchase_costs, and a loan-to-value "
                                       "above the schedule maximum (95%), quoting both figures"),
        "province": (False, "QC | ON | other for THIS option, overriding the top-level province: the "
                             "tax on the mortgage-insurance premium and the land-transfer-tax "
                             "schedule both follow the property's own jurisdiction, so an "
                             "Ottawa-vs-Gatineau comparison prices each side correctly. See the "
                             "top-level province note for the rates. Quote it (province: \"ON\"): "
                             "an unquoted ON is a YAML boolean and is refused"),
        "land_transfer_tax": (False, "'none' (DEFAULT — nothing priced), 'auto' (the anchored "
                                      "schedule for this option's province and municipality — "
                                      "--print-anchors lists every bracket), or an explicit "
                                      "{brackets: [{up_to, rate}], first_time_buyer_rebate} schedule "
                                      "(omit up_to on the last bracket for the uncapped top band). "
                                      "The duty is CASH at closing: it is ADDED to purchase_costs / "
                                      "purchase_costs_rate — which go on covering notary, inspection "
                                      "and the rest — and so netted out of cash_available when you "
                                      "state one. Derived on every load, so --sweep and --break-even "
                                      "re-derive it at each price. Anchored schedules: QC and ON "
                                      "provincial, montreal (which REPLACES the Québec table) and "
                                      "toronto (which ADDS to Ontario's). Needs province; refuses a "
                                      "municipality outside its province, and a province with no "
                                      "anchored schedule rather than charge $0 of a tax really owed. "
                                      "The base is the PRICE — in Québec the duty is levied on the "
                                      "GREATER of price and municipal assessment × the year's "
                                      "comparative factor, so a purchase well under assessment is "
                                      "under-taxed here"),
        "municipality": (False, "montreal | toronto — the city whose own transfer-tax schedule "
                                 "applies; read only with land_transfer_tax: auto. Omit for the "
                                 "provincial schedule alone. Montréal publishes one complete table "
                                 "that REPLACES the provincial one; Toronto's municipal tax is "
                                 "charged IN ADDITION to Ontario's. Stated alone, it also places "
                                 "the option in its province for the coherence notes (montreal → "
                                 "QC school tax; toronto → the Ontario assessment base)"),
        "first_time_buyer": (False, "true | false (DEFAULT false) — applies the anchored "
                                     "first-time-buyer rebate where the schedule has one (Ontario "
                                     "refund max $4,000, Toronto rebate max $4,475; neither Québec "
                                     "schedule has an anchored rebate, and the read-back says so "
                                     "rather than implying a zero was computed). Each rebate is "
                                     "capped at its own leg's tax, so it never becomes a payment to "
                                     "the buyer. This is YOUR assertion that you qualify: the engine "
                                     "cannot check age, occupancy, or prior ownership anywhere in "
                                     "the world"),
        "events": (False, "list of {name, base_cost, expected_year, ...} — one-offs during "
                          "the horizon (roof, appliances, special assessment); purchase-time "
                          "costs belong in purchase_costs" + _EVENT_REFUSALS),
        "other_recurring_costs": (False, "list of {name, annual_amount, escalation_rate} — "
                                         "property tax, home/unit insurance, utilities the "
                                         "owner pays; escalation_rate is AS QUOTED like every "
                                         "typed rate (deflated by inflation_rate in real mode, "
                                         "used as typed in nominal mode; omitted = 0.0 real, the "
                                         "line tracks inflation). PROPERTY TAX AND HOME "
                                         "INSURANCE ARE YOUR OWN FIGURES — the engine applies "
                                         "no default for either. Published figures to check "
                                         "them against: `hde --print-anchors`, keys "
                                         "property_tax.<municipality> and "
                                         "home_insurance.<province>; a line named 'property "
                                         "tax' or 'insurance' is cited by name in the "
                                         "assumptions read-back when your figure equals a "
                                         "published one. Municipal rates are levied on "
                                         "ASSESSED value, which is not market value (Ontario's "
                                         "2026 assessments are January 2016 values), so a rate "
                                         "× purchase price is an approximation. Québec's "
                                         "school tax is a separate provincial levy on top "
                                         "of the municipal rate (school_tax.qc). No source "
                                         f"registered for: {_UNSOURCED_JURISDICTIONS}. A Québec "
                                         "option (province QC or municipality montreal) with a "
                                         "property-tax line and no line named for the school tax "
                                         "gets a coherence warning naming the rate; an Ontario "
                                         "tax line no anchor matches carries the 2016 assessment "
                                         "base in its read-back line. Declare a line's source by "
                                         "name: sources: <option>.other_recurring_costs.<line "
                                         "name>.annual_amount"),
        "price_shock": (False, "{annual_hazard, severity_mean, severity_vol}. A positive hazard "
                               "moves the Monte Carlo by a crash in some years and the best "
                               "guess by the expected loss, on the sale value"),
        "reserve_contribution_rate": (False, "fraction of each year's fees set aside into the "
                                             "reserve fund; default 0 = reserve not modelled"),
        "reserve_initial_balance": (False, "$ in the reserve fund at year 0; default 0"),
        "reserve_growth_rate": (False, "annual growth on the reserve balance, decimal, AS QUOTED "
                                       "(converted once at load like every typed rate); default 0 "
                                       "real"),
    },
    "house": {
        "initial_value": (True, "purchase price in DOLLARS"),
        "value_growth_rate": (False, "annual price growth, decimal, AS QUOTED — the engine "
                                       "deflates it by inflation_rate in real mode and uses it as "
                                       "typed in nominal mode; the read-back shows both forms; "
                                       "default 0.0 real — neutral, no universal long-run real "
                                       "default; set your view or a market_scenario prior. With a "
                                       "prior, its drift is ADDED to this base in the Monte Carlo; "
                                       "the deterministic line uses this base alone"),
        "annual_maintenance_rate": (False, "fraction of value per year; DEFAULT 0.0 = no "
                                            "maintenance modelled (neutral, warns when omitted); "
                                            "NAHB 2019 AHS routine ≈ 0.6% of value/yr"),
        "maintenance_curve": (False, "list of {year, rate} overrides"),
        "down_payment": (False, "$ paid at purchase; with mortgage_rate + mortgage_term_years "
                               "it is the capital structure", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "cash_available": (False, "$ of cash you bring to the closing table — an ALTERNATIVE to "
                                   "down_payment, never both: the engine nets purchase_costs out of "
                                   "it and the remainder IS the down payment (financed_purchase_costs "
                                   "ride the loan and are NOT netted). Use it when you know the pile "
                                   "rather than the split; the assumptions line shows the netting, and "
                                   "the loan-to-value and the 20% mortgage-insurance test read the "
                                   "computed figure. Like-for-like rent.invested_down_payment = this "
                                   "number", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_rate": (False, "the lender's rate AS QUOTED, decimal — a contract rate, never "
                                "converted by inflation; the engine converts it ONCE by its "
                                "compounding (mortgage_rate_compounding, default semi_annual: "
                                "(1 + r/2)^2 − 1) to the EFFECTIVE ANNUAL rate the ANNUAL level "
                                "payment uses, and the read-back's `rates:` line shows both "
                                "figures. No quote in hand? "
                                "`hde --print-anchors` → `mortgage_rate.posted_5y`, the Bank of "
                                "Canada's weekly POSTED 5-year conventional rate: a list price and "
                                "so a CEILING — contracted rates run lower, and the anchor's "
                                "rationale carries what borrowers actually paid", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_rate_compounding": (False, "how mortgage_rate was quoted: 'semi_annual' (DEFAULT — "
                                             "the Canadian fixed-rate convention the registry's "
                                             "mortgage_rate.* restatements encode; the engine converts "
                                             "the quote to its effective annual rate, (1 + r/2)^2 − 1) "
                                             "or 'effective_annual' (the figure is already the effective "
                                             "annual rate and is used as typed)"),
        "mortgage_term_years": (False, "amortization term in years","owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "mortgage_renewal_years": (False, "the RATE contract's length in years — the "
                                          "Canadian \"term\", at most 5 on a fixed rate, NOT "
                                          "mortgage_term_years (the amortization). With it the "
                                          "engine re-amortizes the remaining balance over the "
                                          "REMAINING amortization at each renewal: the payment "
                                          "steps, the affordability ratio steps with it, and the "
                                          "read-back prints the schedule. Omitted, one rate is "
                                          "held for the whole amortization and a warning says "
                                          "renewal risk is not modelled",
                                          "requires mortgage_renewal_rates — the two renewal keys "
                                          "travel together — or a renewal_rates.path file, which "
                                          "supplies the rates and refuses mortgage_renewal_rates"),
        "mortgage_renewal_rates": (False, "the rate charged at each renewal, decimal: ONE figure "
                                         "applied to every renewal, or a list in order whose LAST "
                                         "entry carries forward. Quoted exactly like mortgage_rate "
                                         "and converted the same way by mortgage_rate_compounding. "
                                         "NO DEFAULT AND NO ANCHOR: no defensible forward rate path "
                                         "exists, so this is a scenario you state, never a forecast "
                                         "the engine makes, and sources: refuses an anchor: "
                                         "declaration on it (declare it user or assistant) — "
                                         "bracket it with `--sweep "
                                         "house.mortgage_renewal_rates=0.03:0.08:6` (each grid "
                                         "point replaces the whole path with one flat figure, and "
                                         "the run says so). ONE RATE PER RENEWAL: a 25-year "
                                         "amortization on a 5-year term renews FOUR times and the "
                                         "first entry is the rate at the FIRST renewal, not the "
                                         "opening term — more rates than renewals is refused, "
                                         "naming both counts. A renewal past simulation.years is "
                                         "priced by nothing, and the run warns rather than "
                                         "reporting it as a step it took",
                                         "requires mortgage_renewal_years — the two renewal keys "
                                         "travel together"),
        "all_cash": (False, "true = the whole price is paid at purchase, no financing", "owned option: declare all_cash: true OR the full mortgage block (down_payment OR cash_available, plus mortgage_rate + mortgage_term_years) — the two are exclusive"),
        "selling_cost_rate": (False, "fraction at sale; DEFAULT 0.05 — seller-side "
                                       "commissions 4–5% + notary (WOWA 2026)"),
        "purchase_costs": (False, "$ paid at purchase (year 0, undiscounted, outside the "
                                   "affordability ratio): land-transfer/welcome tax, notary, "
                                   "inspection, a mortgage-insurance premium paid in cash; "
                                   "default 0 — warns when an owned option models no purchase "
                                   "or carrying costs. Use purchase_costs_rate instead when the "
                                   "price is the thing being swept or solved"),
        "purchase_costs_rate": (False, "closing costs as a FRACTION of the price (0.03 = 3%) — an "
                                        "ALTERNATIVE to purchase_costs, never both: the loader "
                                        "derives the dollars from initial_value on EVERY load, so "
                                        "--sweep / --break-even on the price re-derive them (a "
                                        "dollar figure stays sized for the seed price and moves the "
                                        "threshold it reports); cash_available nets the DERIVED "
                                        "figure"),
        "property_tax_rate": (False, "annual property tax as a FRACTION of value (0.0085 = 0.85%/yr) "
                                      "— an ALTERNATIVE to an other_recurring_costs tax line, never "
                                      "both: the loader derives the bill from initial_value on EVERY "
                                      "load, so a price sweep or break-even re-derives it, and it "
                                      "escalates at this option's value_growth_rate so it stays that "
                                      "fraction of the home's value. No default: absent means no "
                                      "property tax is modelled, and the missing-costs warning "
                                      "fires only if other_recurring_costs is empty too"),
        "financed_purchase_costs": (False, "$ rolled INTO THE LOAN at purchase — a financed "
                                            "mortgage-insurance premium (CMHC/Sagen, due under 20% "
                                            "down): raises the payment and the balance, never year-0 "
                                            "cash; requires the mortgage block; default 0. The MANUAL "
                                            "path: prefer mortgage_insurance: auto, which derives the "
                                            "premium from the anchored schedule and re-derives it at "
                                            "every --sweep / --break-even grid point. Refused together "
                                            "with mortgage_insurance (double counting)"),
        "mortgage_insurance": (False, "'none' (DEFAULT — nothing priced; beside a wait: block, the "
                                       "financed option bought later defaults to 'auto' when a "
                                       "province is set), 'auto' "
                                       "(the anchored CMHC schedule — --print-anchors lists every "
                                       "band), or an explicit {bands: [{ltv_max, rate}], "
                                       "premium_tax_rate} schedule for your lender's own sheet. With "
                                       "auto above 80% loan-to-value the engine picks the tier on the "
                                       "loan BEFORE the premium, ADDS the premium to the loan, and "
                                       "pays the provincial tax on it in CASH — counted in "
                                       "purchase_costs either way, so netted out of cash_available when stated "
                                       "(CMHC: the tax 'can't be added to the loan amount'). Adds "
                                       "0.20% when mortgage_term_years exceeds 25. Needs province; "
                                       "refuses all_cash, financed_purchase_costs, and a loan-to-value "
                                       "above the schedule maximum (95%), quoting both figures"),
        "province": (False, "QC | ON | other for THIS option, overriding the top-level province: the "
                             "tax on the mortgage-insurance premium and the land-transfer-tax "
                             "schedule both follow the property's own jurisdiction, so an "
                             "Ottawa-vs-Gatineau comparison prices each side correctly. See the "
                             "top-level province note for the rates. Quote it (province: \"ON\"): "
                             "an unquoted ON is a YAML boolean and is refused"),
        "land_transfer_tax": (False, "'none' (DEFAULT — nothing priced), 'auto' (the anchored "
                                      "schedule for this option's province and municipality — "
                                      "--print-anchors lists every bracket), or an explicit "
                                      "{brackets: [{up_to, rate}], first_time_buyer_rebate} schedule "
                                      "(omit up_to on the last bracket for the uncapped top band). "
                                      "The duty is CASH at closing: it is ADDED to purchase_costs / "
                                      "purchase_costs_rate — which go on covering notary, inspection "
                                      "and the rest — and so netted out of cash_available when you "
                                      "state one. Derived on every load, so --sweep and --break-even "
                                      "re-derive it at each price. Anchored schedules: QC and ON "
                                      "provincial, montreal (which REPLACES the Québec table) and "
                                      "toronto (which ADDS to Ontario's). Needs province; refuses a "
                                      "municipality outside its province, and a province with no "
                                      "anchored schedule rather than charge $0 of a tax really owed. "
                                      "The base is the PRICE — in Québec the duty is levied on the "
                                      "GREATER of price and municipal assessment × the year's "
                                      "comparative factor, so a purchase well under assessment is "
                                      "under-taxed here"),
        "municipality": (False, "montreal | toronto — the city whose own transfer-tax schedule "
                                 "applies; read only with land_transfer_tax: auto. Omit for the "
                                 "provincial schedule alone. Montréal publishes one complete table "
                                 "that REPLACES the provincial one; Toronto's municipal tax is "
                                 "charged IN ADDITION to Ontario's. Stated alone, it also places "
                                 "the option in its province for the coherence notes (montreal → "
                                 "QC school tax; toronto → the Ontario assessment base)"),
        "first_time_buyer": (False, "true | false (DEFAULT false) — applies the anchored "
                                     "first-time-buyer rebate where the schedule has one (Ontario "
                                     "refund max $4,000, Toronto rebate max $4,475; neither Québec "
                                     "schedule has an anchored rebate, and the read-back says so "
                                     "rather than implying a zero was computed). Each rebate is "
                                     "capped at its own leg's tax, so it never becomes a payment to "
                                     "the buyer. This is YOUR assertion that you qualify: the engine "
                                     "cannot check age, occupancy, or prior ownership anywhere in "
                                     "the world"),
        "events": (False, "list of {name, base_cost, expected_year, ...} — one-offs during "
                          "the horizon (roof, appliances, special assessment); purchase-time "
                          "costs belong in purchase_costs" + _EVENT_REFUSALS),
        "other_recurring_costs": (False, "list of {name, annual_amount, escalation_rate} — "
                                         "property tax, home/unit insurance, utilities the "
                                         "owner pays; escalation_rate is AS QUOTED like every "
                                         "typed rate (deflated by inflation_rate in real mode, "
                                         "used as typed in nominal mode; omitted = 0.0 real, the "
                                         "line tracks inflation). PROPERTY TAX AND HOME "
                                         "INSURANCE ARE YOUR OWN FIGURES — the engine applies "
                                         "no default for either. Published figures to check "
                                         "them against: `hde --print-anchors`, keys "
                                         "property_tax.<municipality> and "
                                         "home_insurance.<province>; a line named 'property "
                                         "tax' or 'insurance' is cited by name in the "
                                         "assumptions read-back when your figure equals a "
                                         "published one. Municipal rates are levied on "
                                         "ASSESSED value, which is not market value (Ontario's "
                                         "2026 assessments are January 2016 values), so a rate "
                                         "× purchase price is an approximation. Québec's "
                                         "school tax is a separate provincial levy on top "
                                         "of the municipal rate (school_tax.qc). No source "
                                         f"registered for: {_UNSOURCED_JURISDICTIONS}. A Québec "
                                         "option (province QC or municipality montreal) with a "
                                         "property-tax line and no line named for the school tax "
                                         "gets a coherence warning naming the rate; an Ontario "
                                         "tax line no anchor matches carries the 2016 assessment "
                                         "base in its read-back line. Declare a line's source by "
                                         "name: sources: <option>.other_recurring_costs.<line "
                                         "name>.annual_amount"),
        "price_shock": (False, "{annual_hazard, severity_mean, severity_vol}. A positive hazard "
                               "moves the Monte Carlo by a crash in some years and the best "
                               "guess by the expected loss, on the sale value and maintenance"),
    },
    "rent": {
        "monthly_rent": (True, "$/month; 0 for a household living with family (a contribution "
                               "to the household counts as rent), then state move_out_year and "
                               "reset_to_monthly_rent"),
        "rent_escalation_rate": (False, "annual, AS QUOTED — the figure as your lease or market "
                                          "quotes it, converted once at load (deflated by "
                                          "inflation_rate in real mode, used as typed in nominal "
                                          "mode; the read-back shows both forms); DEFAULT 0.01 real "
                                          "(FP Canada 2026 PAG shelter-cost growth, 3.1% quoted)"),
        "invested_down_payment": (False, "capital the renter keeps invested instead of buying: charged at year 0 like "
                                        "the buyer's down payment and credited at its terminal value; like-for-like "
                                        "= the buyer's TOTAL year-0 cash, down_payment + purchase_costs (all cash: "
                                        "price + purchase_costs); DEFAULT 0 = assume it earns exactly the discount rate. "
                                        "With a tax.renter_capital block, OMIT it and the engine derives it as the sum "
                                        "of the shares (plus the derived FHSA share) — the read-back says "
                                        "'(derived from tax.renter_capital)'; stated beside the block, the shares must "
                                        "add up to it"),
        "investment_return_rate": (False, "annual, AS QUOTED — the return as your fund quotes "
                                            "it, converted once at load like value growth; "
                                            "DEFAULT 0.03 real (FP Canada 2026 PAG 60/40, ≈ 5.1% "
                                            "quoted)"),
        "events": (False, "list of {name, base_cost, expected_year, ...} — one-offs such as "
                          "moving costs" + _EVENT_REFUSALS),
        "other_recurring_costs": (False, "list of {name, annual_amount, escalation_rate} — "
                                         "tenant insurance, parking, utilities the tenant pays. "
                                         "The home_insurance.* anchors are HOMEOWNER premiums "
                                         "and are deliberately never matched against a tenant "
                                         "policy: different product, different price"),
        "reset_hazard": (False, "annual probability the tenancy ENDS and rent resets to market "
                                "— the renter's side of the owned options' price-crash channel, "
                                "which the model otherwise gives only to the owner. Default 0. "
                                "Nobody possesses this number, so no anchor ships and the "
                                "engine will not guess it; it is the honest place for a "
                                "sitting tenant far below market to state their exposure. "
                                "A positive hazard moves the Monte Carlo by a reset on some "
                                "paths and the best guess by the expected rent, on the rent's "
                                "present value",
                         "rent: requires reset_to_monthly_rent — both keys or neither; refused "
                         "beside move_out_year"),
        "reset_market_escalation_rate": (False, "annual growth of the MARKET rent, AS QUOTED — "
                                          "not the rate your own lease renews at. DEFAULT "
                                          "1.0% real (FP Canada 2026 shelter projection): a "
                                          "protected tenant renews near 0.0% real (Québec TAL "
                                          "base rate; landlords pass through only ~21% of "
                                          "market moves at renewal), so if the market track "
                                          "used your own rate the engine would tell you market "
                                          "rents are frozen for the whole horizon and erase the "
                                          "exposure this channel exists to show",
                                   "rent: accepted only with reset_hazard or move_out_year"),
        "reset_to_monthly_rent": (False, "what a COMPARABLE UNIT asks per month TODAY (beside "
                                         "move_out_year: the apartment's rent). The engine "
                                         "carries it forward at reset_market_escalation_rate, "
                                         "so a reset in year 8 lands "
                                         "on year 8's market rent, not today's figure. This is "
                                         "a fact the household has (you can look up what your "
                                         "building asks), which is why it is a required field "
                                         "rather than an estimate",
                                  "rent: requires reset_hazard or move_out_year"),
        "move_out_year": (False, "a whole year from 1 to years − 1: the LAST year a household "
                                 "living with family stays at home. Through it the renter pays "
                                 "monthly_rent (0, or a contribution); from the next year, "
                                 "reset_to_monthly_rent on the market track, in the present "
                                 "value, affordability and money left alike. The rent option is "
                                 "then home, then an apartment; a wait that buys later moves "
                                 "out first. The household's own fact, never guessed",
                          "rent: requires reset_to_monthly_rent; refused beside reset_hazard"),
    },
    "economic": {
        "mode": (False, '"real" (DEFAULT) or "nominal". In both, a typed growth, escalation, '
                        'return or discount rate is AS QUOTED (top-level rates: as_quoted, the '
                        'default): deflated by inflation_rate in real mode, used as typed in '
                        'nominal mode; anchored defaults are real and the engine composes '
                        'inflation_rate on top of them in nominal mode; mortgage_rate — a quoted '
                        'contract rate — is used as entered in both. Nominal mode keeps the payment '
                        'a lender actually collects, which is why a mortgage runs there'),
        "inflation_rate": (False, "the deflator of every rate typed as quoted in real mode, and "
                                    "the rate composed onto the real defaults in nominal mode; "
                                    f"DEFAULT in real mode {_NOMINAL_PLANNING.value} "
                                    f"({_NOMINAL_PLANNING.short_cite}, echoed under defaults "
                                    "applied), 0.0 in nominal mode (the engine warns and suggests "
                                    "the same figure) and under rates: real (inert there)"),
        "inflation_vol": (False, "vol of the annual inflation factor, drawn ONCE per Monte "
                                    "Carlo path and shared by every option; drives the "
                                    "correlated cost shocks through corr_inflation_*, and in "
                                    "NOMINAL mode also moves every escalation on that path — "
                                    "the owners' costs and value growth, and the renter's rent, "
                                    "other costs and invested return. Inert on escalation in "
                                    "real mode, where rates are used as typed. Default 0.0"),
    },
    "income": {
        "annual_income": (False, "$/year before tax — the gross the affordability ratio "
                                 "divides by; the block itself is optional (omit it to skip "
                                 "affordability)",
                          "income: block: annual_income OR monthly_take_home, or both — "
                          "take-home alone prices money left each month but no "
                          "affordability ratio, and then a tax: block needs "
                          "tax.marginal_rate typed"),
        "monthly_take_home": (False, "$/month after tax and payroll deductions, today's "
                                     "dollars — the user's own figure (the engine cannot "
                                     "compute it); it follows income_growth_rate and "
                                     "pay_drop_events, and prices money left each month "
                                     "(the `series` block) for every option"),
        "income_growth_rate": (False, "annual, AS QUOTED (converted once at load like every "
                                        "typed rate, so income and costs share one convention in "
                                        "the affordability ratio); DEFAULT 0.01 real (FP Canada "
                                        "2026 PAG salary growth, 3.1% quoted)"),
        "affordability_threshold": (False, "cost/income ratio; DEFAULT 0.32 (legacy GDS "
                                             "32%, below CMHC's 39% cap)"),
        "pay_drop_events": (False, "list of {year, magnitude, year_jitter_std, magnitude_vol}; "
                                    "magnitude = retained-income fraction in (0, 1] (0.8 = 20% "
                                    "cut); shocked draws are clamped to [0.01, 1.0]; a year "
                                    "outside [1, years] is REFUSED"),
    },
    "simulation": {
        "num_sims": (False, "Monte Carlo paths; default 10,000"),
        "random_seed": (False, "default 42 — same seed, same answer"),
        "house_maintenance_vol": (False, "annual vol of house maintenance (lognormal "
                                         "multiplicative shock); uncertainty knobs all "
                                         "default 0 = single-path run, NOT a forecast"),
        "condo_fee_vol": (False, "annual vol of condo fees; default 0 (see house_maintenance_vol)"),
        "other_cost_vol": (False, "annual vol of each other recurring cost — ONE meaning on all "
                                    "three options (condo, house AND the renter's lines): a "
                                    "lognormal shock drawn once per YEAR per cost line and "
                                    "applied to the amount carried forward, so it is the vol of "
                                    "the year-to-year CHANGE and the level's uncertainty "
                                    "COMPOUNDS — a line's spread around its escalation path "
                                    "widens roughly as vol x sqrt(years), so 0.05 over 25 years "
                                    "is about 25% on the level, not 5%. That is the process an "
                                    "assessor or an insurer runs: each year re-prices from last "
                                    "year's figure, so the innovation is annual and the level is "
                                    "sticky. Correlated with the year's inflation shock through "
                                    "corr_inflation_other, on the renter's lines as on the "
                                    "owners'. Not a knob for 'I am unsure what my insurance "
                                    "quote is today' — that is a --sweep. Default 0"),
        "rent_escalation_vol": (False, "vol of the rent escalation rate per path; default 0"),
        "value_growth_vol": (False, "ANNUAL vol of the home's value growth, applied to the "
                                      "value track every year from ONE draw the condo and the "
                                      "house share (a path has one housing market). Default 0, "
                                      "which leaves the value with no ORDINARY year-to-year "
                                      "spread — the price_shock channel, if you wire one, still "
                                      "supplies a rare drawdown, so the two are different "
                                      "things and setting one is not setting the other. No "
                                      "anchor ships: a defensible figure needs a published "
                                      "Canadian price series with a stated window, so whatever "
                                      "you put here is your figure and the read-back says so. "
                                      "The label's consequence: under the default lognormal "
                                      "model, for this channel's own spread, a run's H-year "
                                      "spread of log value is the figure × √H, so size it from "
                                      "history as sd(H-year change)/√H rather than from a "
                                      "one-year sd. "
                                      "Under shock_model: normal the multiplier is 1 + vol·z, so "
                                      "the √H does not hold as stated, and it is clipped at "
                                      "zero, so a large vol can drive a value track to exactly "
                                      "$0 and it stays there for the rest of the run; the "
                                      "default lognormal model cannot do that"),
        "investment_return_vol": (False, "ANNUAL volatility of the renter's gross return "
                                           "(one mean-preserving shock per year on 1 + r, so "
                                           "capital can end below principal): 0.10 ≈ a 60/40 "
                                           "portfolio, 0.16 ≈ all equities; default 0 = risk-free "
                                           "at investment_return_rate (asymmetric against an "
                                           "owned option with price_shock — the engine warns)"),
        "corr_inflation_house": (False, "correlation of house-maintenance shocks with the "
                                        "inflation shock, [-1, 1]; default 0; inert unless "
                                        "economic.inflation_vol > 0"),
        "corr_inflation_condo": (False, "correlation of condo-fee shocks with inflation, [-1, 1]; default 0"),
        "corr_inflation_other": (False, "correlation of other-cost shocks with inflation, [-1, 1]; "
                                         "default 0. Named for the COST CATEGORY, not a tenure: it "
                                         "governs the other_recurring_costs lines on the condo, the "
                                         "house AND the renter alike, as corr_inflation_event_cost "
                                         "already does for events"),
        "corr_inflation_event_cost": (False, "correlation of event-cost shocks with inflation, [-1, 1]; default 0"),
        "shock_model": (False, '"lognormal" (default) or "normal"'),
    },
    "tax": {
        "marginal_rate": (False, "the household's combined marginal income-tax rate as a FRACTION "
                                 "in [0, 1) (0.3612 = 36.12%) — never a percentage, never "
                                 "converted by the rates convention. Omit it to have the engine "
                                 "resolve it from income.annual_income and the top-level province "
                                 "(QC or ON) through the registry's 2026 brackets "
                                 "(tax_rates.marginal_rate: the Québec abatement or the Ontario "
                                 "surtax applied); the read-back names the derivation. Held flat "
                                 "for the run",
                          "tax: type marginal_rate, or state income.annual_income with a top-level province of QC or ON — refused when neither is available and the rate reaches money (a taxable share, an fhsa block, or an FHSA share with no retirement_marginal_rate); an all-TFSA/RRSP capital needs none"),
        "renter_capital": (False, "{tfsa, rrsp, fhsa, taxable} in DOLLARS — where the renter's "
                                  "invested capital sits at year 0; REQUIRED when "
                                  "rent.invested_down_payment > 0 and refused without a rent: "
                                  "block; the shares must sum to rent.invested_down_payment (an "
                                  "omitted share is 0) — or omit rent.invested_down_payment and "
                                  "the engine DERIVES it from the shares, so the figure is typed "
                                  "once. The taxable share earns the after-tax "
                                  "return; the sheltered shares are untouched (the RRSP's pre-tax "
                                  "nature is not modelled — symmetric across the two sides). With "
                                  "a tax.fhsa block the fhsa share is DERIVED (balance + "
                                  "contributions) and must not be stated. A TFSA share above the "
                                  "cumulative room since 2009 draws a warning"),
        "taxable_return_treatment": (False, "'capital_gains' (DEFAULT: the drag on the taxable "
                                            "share is marginal_rate × the one-half inclusion rate "
                                            "[tax.capital_gains_inclusion_rate]) or 'interest' "
                                            "(marginal_rate × 1). Gains are taxed in nominal terms: "
                                            "the engine composes the return to nominal, taxes it and "
                                            "deflates back in real mode. Annual realisation is "
                                            "assumed (deferral not modelled — toward buying)"),
        "retirement_marginal_rate": (False, "fraction in [0, 1): the rate the renter pays when the "
                                            "FHSA share, rolled into an RRSP, is eventually "
                                            "withdrawn — the haircut on that share at the horizon "
                                            "end. DEFAULT = the current marginal rate, printed "
                                            "'(= current, default)'"),
        "fhsa": (False, "{balance, annual_contribution, years_until_purchase} for a first-time "
                        "buyer (an owned option with first_time_buyer: true, financed — never "
                        "all_cash; needs a rent: block): today's FHSA balance; the contribution "
                        "in each saving year before year 0 (one figure, or a list per year); "
                        "the number of saving years (DEFAULT 0 = the decision is now, no "
                        "refunds to add). Each year's deductible contribution is capped by the "
                        "room — $8,000 + carry-forward (≤ $8,000, none assumed on entry), "
                        "within the $40,000 lifetime limit (today's balance stands in for "
                        "contributions to date). Refunds = Σ contributions × marginal_rate and "
                        "accrue to BOTH sides (the deduction does not depend on buying): they "
                        "join the buyer's down payment and the renter's taxable share. The "
                        "renter's FHSA share (balance + contributions) rolls to an RRSP tax-free "
                        "and its RRSP withdrawal is taxed at retirement_marginal_rate, charged at "
                        "the horizon; the buyer's leaves "
                        "tax-free. No growth inside the saving years. With wait: "
                        "years_until_purchase is 0 and annual_contribution is each wait "
                        "year's contribution (unstated: none is priced)"),
        "hbp_withdrawal": (False, "$ withdrawn from an RRSP under the Home Buyers' Plan for a "
                                  "first-time buyer (first_time_buyer: true, financed; needs a "
                                  "rent: block): ≤ $60,000 [hbp.withdrawal_limit] and ≤ "
                                  "tax.renter_capital.rrsp. It JOINS the down payment on either "
                                  "financing path — state cash_available OR down_payment WITHOUT "
                                  "it; the loader adds it to whichever is stated. Like-for-like "
                                  "is cash_available + hbp_withdrawal = rent.invested_down_payment, "
                                  "or down_payment + purchase_costs + hbp_withdrawal = "
                                  "rent.invested_down_payment — the engine warns otherwise. Its "
                                  "cost is the repayment schedule alone: fixed "
                                  "nominal outlays of 1/15 a year from year 5 (2026–2028 "
                                  "withdrawals) [hbp.repayment_years, hbp.repayment_grace_years] "
                                  "against the RRSP they rebuild, credited at the horizon at the "
                                  "renter's return — hbp_repayment_pv, zero when that return "
                                  "equals the discount rate. Outside the affordability ratio and "
                                  "the year-1 cash line (a transfer into the household's own RRSP)"),
    },
    "wait": {
        "years": (True, "N, a whole number from 1 to years − 1: the first year a purchase "
                        "may happen; on a path where the pile is short then, it buys in "
                        "the first later year the pile covers the purchase"),
        "option": (False, "house | condo — the owned block bought later; DEFAULT the one "
                          "owned block",
                   "wait.option: name the one bought later when the config has both a "
                   "condo and a house"),
        "monthly_saving": (False, "$/month in today's dollars, carried at inflation, saved "
                                  "on top of rent until the purchase; or 'cost_gap' "
                                  "(DEFAULT): each year, what owning now would cost above "
                                  "renting, never below 0; refused for a household at home "
                                  "(rent.monthly_rent 0 or rent.move_out_year), where the "
                                  "household states its own saving. The saving compounds untaxed "
                                  "(TFSA/FHSA assumed), and is counted as if invested the same "
                                  "way under keep renting, so it favours no option"),
        "mortgage_rate": (False, "the rate AS QUOTED for the loan opened at the purchase, "
                                 "converted by the owned block's mortgage_rate_compounding; "
                                 "DEFAULT the owned block's rate path in force in the year "
                                 "after the purchase — the engine forecasts no rate and "
                                 "warns when that is today's quote. sources: user or "
                                 "assistant only — anchor: is refused. Refused on an "
                                 "all-cash purchase"),
        "buffer": (False, "$ in today's dollars, carried at inflation, DEFAULT 0: a cushion "
                          "the pile must hold above the down payment and closing costs "
                          "before buying; it raises the target only and stays invested"),
    },
    "renewal_rates": {
        "path": (True, "the path file, relative to the working directory as market_scenario.path "
                       "is: sampled renewal-rate paths, one row per future, a column per renewal, "
                       "with the fitted model's method, data window and validation record. Every "
                       "financed option states mortgage_renewal_years equal to the file's "
                       "term_years and no mortgage_renewal_rates; the deterministic case prices "
                       "the row nearest the per-renewal median. sources: declares it user — "
                       "assistant is refused"),
    },
    "market_scenario": {
        "path": (True, "ScenarioPrior JSON (see examples/showcase_demographic_prior.yaml)"),
        "geography": (True, "exact string; the shipped prior (tests/fixtures/scenario_prior_golden.json) carries "
                            "HORS_RMR, LAVAL_RA13, MTL_ISLAND_RA06, MTL_RMR, QC_RMR — use the finest one that "
                            "contains the user's area; a refusal lists what the file has"),
    },
}


def input_schema() -> dict:
    """The full input contract as a dict (one section per YAML block)."""
    sections: Dict[str, Any] = {}
    for section, keys in _SECTION_KEYS.items():
        notes = _NOTES.get(section, {})
        block: Dict[str, Any] = {}
        for key in sorted(keys):
            required, note, *rest = notes.get(key, (False, ""))
            entry: Dict[str, Any] = {
                "required": bool(required),
                "note": note or "see examples/README.md",
            }
            if rest and rest[0]:
                # conditional requirement, quoting the validator's own sentence
                entry["required_if"] = rest[0]
            block[key] = entry
        sections[section] = block
    sections["top_level"] = {
        key: {"required": req, "note": note}
        for key, (req, note) in sorted(_NOTES["top"].items())
    }
    return sections
