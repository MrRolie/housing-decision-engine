# Housing Decision Engine

Should you rent or buy? This tool compares renting, buying a condo and buying a house over the
years you expect to stay, in today's dollars. It says how sure it is, and when the answer is too
close to call it says that instead of picking. Where you have no view of your own on local
price trends, it uses population scenarios from the Institut de la statistique du Québec (ISQ)
and the 2021 census.

Built with Claude Code under my direction.

![Bar chart of total cost in today's dollars over 25 years for renting ($537k), buying a condo ($519k) and buying a house ($515k, cheapest by best guess), each with a whisker spanning its middle 80% of 5,000 simulated futures; the whiskers overlap heavily; the verdict is too close to call.](docs/story/act1_the_answer.png)

*Example output for a made-up household with illustrative numbers (rent $2,400 a month, a $480k condo,
a $550k house, 25 years, Montréal metropolitan area). Each bar is the best-guess total cost; each whisker
spans the middle 80% of 5,000 simulated futures (10th to 90th percentile). The demographic prior in this
example is a test fixture committed to the repo, so read it as a demonstration, not a forecast.*

![Two panels showing total cost against monthly rent and against house price; the renting line crosses the house line near $2,298 a month and a $581k price, with a shaded band around the crossing where the verdict is too close to call.](docs/story/act6_the_market_line.png)

*The same household, the market line: the rent (left) or house price (right) at which the verdict flips. The shaded band is where it is too close to call.*

All six charts of this example, with every assumption listed, are in [docs/story/STORY.md](docs/story/STORY.md).

## What this is for

This tool answers one question — should this household rent or buy — and it is built to let
the answer be "I can't tell you." Every number it uses carries its source. Every number it
lacks is named as missing. When the best guess and the futures do not agree, it says so
instead of picking. It exists so a person renewing a mortgage, a kid leaving home, or a
renter weighing a purchase can see the shape of the question themselves, without paying
someone to see it first. It does not advise. It shows its work.

Of those three, it serves two today. **A household that already owns cannot yet be
described to it:** there is no way to state an existing mortgage, its remaining balance or
the years already paid, so someone facing a renewal cannot run their own situation. That is
not built yet. Until it is, this page says so,
rather than letting the tool look like it fits.

You run it with your own Claude, on your own numbers: in Claude Code from this folder (the
test drive below), or from a chat client with no shell through the connector, once someone
hosts it. Anyone can run the connector (below); this repo serves no public address. Nothing
here reports anywhere, and no part of an answer depends on the people who built it being around: every assumption,
source and caveat an answer needs is printed by the engine itself. Take a tagged release
if you want a stable engine — `main` is the development tree.

## Test drive

1. Install [uv](https://docs.astral.sh/uv/) and [Claude Code](https://docs.anthropic.com/en/docs/claude-code).
2. `git clone https://github.com/MrRolie/housing-decision-engine.git && cd housing-decision-engine`,
   then `git checkout $(git describe --tags --abbrev=0)` for the latest release
3. `claude` — accept the one-time dialog listing what this folder pre-approves (running the
   engine, writing your scenario under `scenarios/`), then ask in plain words, e.g.
   *"I pay $2,100 rent and condos like mine go for $450k. Should I buy?"* —
   [PROMPTS.md](PROMPTS.md) shows what you can ask and what to put in the first message.

Claude follows the repo's `hde` skill: it asks for whatever your question is missing
(how long you'll stay, how you'd pay, …), writes your scenario to `scenarios/` (git-ignored),
runs the engine, reads every assumption back with its source, and gives the verdict with its
decisiveness. Nothing to install beyond `uv`: the first run fetches the engine's dependencies.

Without Claude:

```bash
uv run hde examples/basic_config.yaml   # a worked scenario
uv run hde --print-schema               # every input and what is required
uv run hde --print-anchors              # where every default comes from
uv run hde --refresh-plan               # which figures expire, what to re-read, and where
uv run hde examples/mortgage_house_vs_rent.yaml --break-even rent.monthly_rent   # the rent at which renting and buying tie
```

Some figures — the income-tax brackets, the basic personal amounts, the TFSA limits,
Québec's tax on mortgage-insurance premiums — stop being the figure on a date their
own source states. `--refresh-plan` is the work order for replacing them: grouped by
the release that publishes each one, ranked by how soon it lapses, with the figure as
its source printed it, where the next edition appears, when that source was last
checked and what was found. It exits non-zero once a figure has actually lapsed. The
engine never carries a figure forward silently and never estimates the next one.

## The connector: no shell needed

`hde-connector` serves the same run as `hde --json` (`hde.run`) as a remote MCP server, so a
person whose AI client has no shell can reach it from a chat once it is hosted. Streamable HTTP, stateless, no
sign-in, three read-only tools:

- `housing_compare` — a comparison: the scenario as a JSON object (the mapping a scenario YAML
  parses to), with optional `sweep`, `break_even` and `crash_panel` in the CLI flags' grammar,
  and `break_even_done`, the keys earlier calls broke even on
- `housing_input_contract` — every key a scenario takes, one line each; one block of
  `--print-schema` whole on request
- `housing_source` — one record of `--print-anchors`, by name

Not every CLI flag has a counterpart: `--story` and `--plots`, which write files, are among
those left out. The `hde` skill does not reach a chat
client, so the answer rules travel with the server, from one file
([src/hde/answer_flow.md](src/hde/answer_flow.md)): in its instructions, in the
`housing_compare` description, and at the head of the compact input contract (not of one
block asked for by `section`) and of every comparison it returns. Every tool result, a refusal included, opens with:

> This tool compares housing costs under the numbers given; it does not give financial advice.

Run it yourself, from a checkout of `main`, which carries the connector while no tagged
release does:

```bash
uv run --extra connector hde-connector   # http://127.0.0.1:8000/mcp

docker build -t hde-connector .
docker run --rm -p 127.0.0.1:8000:8000 -e HDE_CONNECTOR_HOST=0.0.0.0 \
  -e 'HDE_CONNECTOR_ALLOWED_HOSTS=127.0.0.1:*,localhost:*' hde-connector
```

Every setting is an `HDE_CONNECTOR_*` environment variable; the full list is `Settings` and the
variable names beside it in [src/hde/connector.py](src/hde/connector.py). By default it listens on 127.0.0.1 and accepts
localhost Host and Origin headers only. To serve beyond the machine, set `HDE_CONNECTOR_HOST`
(`0.0.0.0` above) and `HDE_CONNECTOR_ALLOWED_HOSTS` / `HDE_CONNECTOR_ALLOWED_ORIGINS`:
comma-separated lists that replace the localhost defaults. A Host entry `name` matches a Host
header with no port and `name:*` one with any port; an Origin entry carries its scheme,
`https://name`, with `:*` for any port. A request whose Host or Origin header is not
listed is refused; that is a header check, not a control on who can connect. It speaks plain HTTP; TLS is whatever fronts it.

Limits (defaults, each its own setting): per call 10,000 Monte Carlo paths, 40 years, 3 sweep
points in all, 5 break-even keys (beside a sweep, keys × (sweep points + 1) at most 15) and 1 crash cell; a run stopped at 30 s; 2 runs at once, with
a 30 s wait for a slot; 60 comparisons and 60 lookups a minute across all callers; request
bodies up to 64 KiB. A config key that opens a local file (`market_scenario.path`,
`renewal_rates.path`) is refused, so the demographic prior and renewal-rate path files are not
available here.

It keeps nothing: no session, no cache, no copy of a request. `hde-connector` logs at most one
line per call (tool name, outcome class, duration) and nothing a request carries; a record
another library logs at WARNING or above becomes a line saying it was withheld, naming its
level and source. Served as `hde.connector:app` under another ASGI server, that server's
access log is its own. Design: [docs/specs/2026-12-05-connector.md](docs/specs/2026-12-05-connector.md).

## What you get

- **3-way PV comparison** — rent / condo / house, leveraged or all-cash, with end-of-horizon equity credited back
- **Monte Carlo uncertainty** — full cost distributions and P(each option cheapest), seeded and reproducible
- **Demographic priors via `ScenarioPrior`** — a population-based view of where local prices may head, used when you have no view of your own: ISQ population scenarios and 2021 census tables → demand-model drift bands that tilt price growth and crash risk by geography
- **Six-act story plots** — the verdict (with a decisiveness rule, never a coin flip dressed as a win — and when the central case and most simulated futures favour different options, a named disagreement that picks neither), the cost race, uncertainty, home-value futures, the demographic signal, the break-even market line ([docs/story/STORY.md](docs/story/STORY.md))
- **The welcome tax computed, not guessed** — `land_transfer_tax: auto` prices the duty from the published bracket schedule for the option's `province` and `municipality` (Québec and Ontario provincial, Montréal, Toronto), applies the first-time-buyer rebate where one is anchored, adds it to year-0 cash and re-derives it at every `--sweep` / `--break-even` grid point
- **Insured mortgages priced, not recalled** — `mortgage_insurance: auto` picks the CMHC tier from the anchored premium schedule, finances the premium and pays the provincial tax on it in cash, re-deriving the tier at every `--sweep` / `--break-even` grid point
- **A source class for every value you state** — an optional `sources:` block marks each input `user`, `assistant` or `anchor:<name>`, so the read-back can tell your numbers from the ones someone typed for you; when the verdict's decisiveness rests on uncertainty inputs you never stated (with no Monte Carlo, on a crash or rent-reset hazard you never stated, which the best guess itself carries), the engine says so and states the best guess's own margin against the tie band
- **Provenance for every default** — a registry with source, URL, band and retrieval date (`hde --print-anchors`), echoed as `assumptions` in `--json`, plus a figure glossary for every printed number ([docs/reference/ARCHITECTURE.md](docs/reference/ARCHITECTURE.md))
- **Published property-tax and home-insurance figures by jurisdiction** — municipal rates for Laval, Montréal, Québec City, Ottawa and Toronto, and provincial home-insurance figures for QC and ON, each with the figure as its source quotes it and the base it is levied on (assessed value, which is not market value). The engine applies none of them: they are there so your own figure gets cited when it matches, and so a jurisdiction with no source says `source: none` (Gatineau, which taxes by neighbourhood unit) instead of guessing

## The showcase

```bash
uv run hde examples/showcase_demographic_prior.yaml --story docs/story
```

Renders the full six-act story under the MTL_RMR demographic prior — the committed
[docs/story/STORY.md](docs/story/STORY.md) is this command's output, regenerable at any time.

## Repo map

```
src/hde/             # Core engine: models, pv, deterministic, monte_carlo,
                     #   config (YAML → ComparisonSpec), market_scenario (prior loader),
                     #   reporting, story_plots (six acts), story_page (STORY.md), cli,
                     #   anchors (provenance registry), sources (who stated each value),
                     #   serialization (--json core), input_schema, run (the run behind
                     #   --json), connector + connector_work (the remote MCP server),
                     #   answer_flow.md (the answer rules the connector serves)
examples/            # Scenario YAMLs + ordered walkthrough (examples/README.md)
tests/               # pytest suite (fixtures/ holds the golden ScenarioPrior)
docs/
  story/             # Living showcase: six-act PNGs + STORY.md + report.txt
  specs/ plans/ reference/ research/ archive/
demoflow/            # Self-contained uv project — the upstream demand-model pipeline
Dockerfile           # The connector as a container: the built wheel with the connector extra
```

## Going deeper

- **What to ask, and how** — [PROMPTS.md](PROMPTS.md): example prompts by question shape, what to front-load, what comes back, what is not modelled
- **Example walkthrough** — [examples/README.md](examples/README.md): the smallest config that runs, then six scenarios in reading order
- **Every figure explained** — [docs/reference/ARCHITECTURE.md](docs/reference/ARCHITECTURE.md) § Figure glossary; every default's source — `uv run hde --print-anchors`
- **Library use** — all engines take a single `ComparisonSpec`; see `src/hde/__init__.py` exports
- **What changed between releases** — `git tag -n99` (each tag's note lists what landed)

## Tests

```bash
uv run --extra dev python -m pytest -q
```
