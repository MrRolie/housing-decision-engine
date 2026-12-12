# The connector: the engine as a remote MCP server (2026-12-05)

Status: design, before code. Supersedes the 2026-09-01 removal of the MCP server for one reason: a consumer
without a shell exists (a person in Claude or ChatGPT on the web or a phone). The CLI with `--json` stays the core;
the connector is a second door onto the same run, never a second implementation of it.

## What it is

A remote MCP server, streamable HTTP, stateless and authless, shipped in this package behind an optional extra:

- `src/hde/connector.py` and an entry point `hde-connector` (serve on a host and port).
- Extra `connector = ["mcp>=2.3,<3", "uvicorn"]`. The core's dependencies do not change; `pip install hde` without
  the extra never imports `mcp`. (mcp 2.x renamed FastMCP to `MCPServer`, `mcp.server.mcpserver`; checked
  2026-12-05 against mcp 2.3.0 on Python 3.11.)
- `housing_compare` renders from `hde.run.run_pipeline`, and its document is `hde.run.document` of that run: the
  function `--json` prints, so with `document="full"` the bytes equal `run_document`'s (by default, the same
  document less a named drop list). The other two tools serve the functions
  `--print-schema` and `--print-anchors` print (`input_schema()`, the anchor registry). No tool assembles a run of
  its own; the old server drifted exactly that way.

## Tools (three, each declaring its annotations)

All three: `read_only_hint=True`, `destructive_hint=False`, `idempotent_hint=True`, `open_world_hint=False`.

1. `housing_input_contract(section=None)`: the input contract headed by the answer flow's intake rules. By default
   a compact contract, every accepted key on one line: whether it is required, and the sentences of its
   `--print-schema` note about a default, a unit or the accepted values, quoted whole (keys condo and house share
   word for word are listed once). It states no default, unit or value of its own; it measured 21 KB as received
   (2026-12-05): the whole `--print-schema` document (about 50 KB) was over a chat client's tool-result budget in
   the first trial. `section="house"` (any block) returns that block as `--print-schema` prints it; the two blocks
   that read a file add a line that their path is refused here. The blocks that read a file are named once as not
   accepted. A client that reads nothing else still meets the missing-information gate here.
2. `housing_compare(config, sweep=None, break_even=None, break_even_done=None, crash_panel=None, read_back="full", document="short")`:
   - `config` is the mapping a scenario YAML parses to, as a JSON object. The engine validates it exactly as the
     CLI does (unknown keys, missing figures and unsupported provinces are refused with the engine's own message).
   - The response, in this order: the not-financial-advice line; the answer flow's lead paragraph; the read-back
     (`full` by default: every default applied with its source, and every `[warning]` line; `short` on request,
     which carries the warnings); then the `--json` document. By default the document is `run_document`'s less
     exactly the keys `connector_work.DROP` names, wherever they sit: `assumptions`, `warnings` and the per-year
     affordability series (`annual_incomes`, `ratios`, `years_exceeding`). Every other key is kept, in its order
     and with its value; a line before the document names what is left out, as does the tool's description.
     `document="full"` returns it whole. Measured as received on 2026-12-05: each shipped example that runs 4.9-10.6 KB;
     calls at every cap on configs with the shipped examples' list lengths 40.9-43.6 KB, over the 30 KB target for
     one result and under the 49.5 KB a chat client was measured delivering whole; with `document="full"` those
     calls measured 103-105 KB. The caps do not bound a config's list lengths: with 60 and 100 condo recurring
     costs the same call measured 50.7 and 52.7 KB.
   - `sweep`, `break_even` and `crash_panel` take the CLI flags' own grammar and reach `run_document` unchanged;
     `break_even_done` (rev-r16 S2) is the keys earlier calls of the answer broke even on, which the
     `[next call]` lines leave out (the CLI's `--break-even-done`): a list, or a line's comma string as
     printed; a key no break-even could search is refused by name (rev-r17 B1).
   - Not exposed: `--story`, `--plots` (they write files), `--decompose` (an interpretation-bound block that
     needs the skill's reading rules; a later version may add it).
3. `housing_source(key)`: one anchor record from the provenance registry, by name (`--print-anchors` is about
   233 KB, over a tool result's budget; the full read-back cites each default a run applied, and the `assumptions`
   block of a `document="full"` run names each anchor).

## The answer flow travels with the server

A Claude.ai or ChatGPT user never loads `.claude/skills/hde/`. The rules a correct answer depends on are therefore
served, in three places, so no single client feature has to hold them:

- the server `instructions` (the first 512 characters stand alone: ChatGPT keeps that much);
- each tool's description (`housing_compare`: "ask the user, in ONE message, for every figure the question lacks
  before calling; never invent the user's own numbers");
- the head of every `housing_compare` response.

Their text has one home: `src/hde/answer_flow.md`, packaged. It holds the intake gate, the honesty contract (every
number carries its source class: the user's figure, an engine anchor, or the assistant's labelled estimate),
every warning restated in everyday words with the read-back on request (amended 2026-12-07 for the casual answer
shape), "a cost comparison under the user's numbers, never a recommendation",
and the jurisdiction line (Canada; Québec and Ontario taxes priced; elsewhere the user's own figures with the gaps
named). In v0 the skill is left as it is; the overlap between `answer_flow.md` and `SKILL.md` is listed, and folding
the skill onto it is a later, measured change (the skill's hot path was tuned over measured rounds).

## Hosted safety

A public endpoint takes its config from a stranger's model.

- **No file reads.** `market_scenario.path` and `renewal_rates.path` open local files. The connector refuses any
  config carrying either key, before the run, with its own message. No demographic prior ships in v0.
- **Bounded work.** Caps, each refused with a message naming the cap: `simulation.num_sims` ≤ 10,000
  (the engine's default); `years` ≤ 40; sweep points ≤ 3 in total; at most 5 break-even keys (3 until judge10 T3, 2026-12-09; at every other cap a call measured 19.6 s with 3 keys, 22.4 s with 5, 28.3 s with 8, against the 30 s limit); beside a sweep, break-even keys × (sweep points + 1) ≤ 15, since each key is re-solved at every sweep point (judge11 S4, 2026-12-10: 5 keys beside 3 points overran 30 s on the late wait at every other cap; 3 keys beside 3 points ran 22.3 s, 5 beside 2 ran 19.3–19.8 s); crash-panel cells ≤ 1
  (set 2026-12-05; a call that still overruns the run limit is stopped and refused). The caps bind EVERY run a call makes, read after defaults are applied (a config that omits `num_sims` gets the default, and a sweep
  point over a cap, e.g. `years=5,80`, is refused), never only the keys as typed. The caps are stated before a call,
  from the settings the server runs with, in the compare description (the answer flow dropped its copy on
  2026-12-07: flow text the engine enforces by refusal goes first). A refusal at a cap that adds up across calls (sweep points, break-even keys,
  their solves beside a sweep, crash cells) says to split the call; one at the paths or years cap does not. At most 2 runs at
  once, with two budgets each refused for its own cause: the wait for a slot (30 s, refused as busy) and the run
  itself (30 s, whole; a run over it is stopped and refused as an overrun). A client that disconnects stops its run.
- **No file writes.** Nothing the connector exposes writes a file.
- **No retained inputs.** Stateless: no session store, no cache keyed on inputs, no request bodies or tool
  arguments in any log line. The server logs a tool name, a duration and an outcome class, nothing else.
- **Request size and rate.** Request bodies over 64 KB are refused. GLOBAL rate limits, one for comparisons and one
  for the cheap lookups (default 60 calls a minute each, so lookups cannot lock out comparisons), behind the global
  cap of 2 concurrent runs. GET on the endpoint is 405: stateless JSON mode needs no server-to-client stream. Not per address: a hosted client (Claude.ai) may reach the server from
  its vendor's addresses, so one address can be every user; which address the host sees is checked on the first test.
- **Host-neutral.** One ASGI app (`hde.connector:app`) plus a container file; every setting (port, caps, limits,
  allowed Host headers if the SDK validates them) comes from the environment; no path, host name or network name of
  any machine is in the code or the image. The image installs the built wheel only (no repo checkout is copied), and a
  test lists the image's files.
- **The date** a run reads as today is the server's clock, as on the CLI.
- **Amounts only.** The input contract has no name, address, email or account field, and the tool text tells the
  assistant not to send identifying details. Access logs on the host are short-lived or IP-truncated, with the
  retention stated in the page's privacy notice.
- **Notice at collection.** The fixed text claims only what the code does: what is sent (amounts, no identity),
  that the server stores and logs none of it. Where it runs and the privacy-notice pointer come from the environment
  (`HDE_CONNECTOR_NOTICE`) and print nothing while unset: there is no host or page yet, and the law is unchecked.
- **TLS is the host's.** The platform that terminates TLS can see request bodies even though this server logs
  none; the page's privacy line says so.

## Not financial advice

Every response, refusals included, opens with one plain line: the tool compares costs under the numbers given and
does not give financial advice. The engine's own strings already avoid "you should" and "recommend" (measured
2026-12-05 over `src/` and the rendered outputs); the connector's own text meets the same bar.

## Tests (red first)

- Tool listing: three tools, each with the four annotations above.
- `housing_compare`'s document with `document="full"` equals `run_document` on the same input, byte for byte once
  serialized (one core); the default document equals it less exactly the drop list's keys, printed byte for
  byte.
- The not-advice line opens every response, a refusal included; deleting it turns a test red.
- Each path key refused, at the top level and nested; widening the refusal to an unrelated key turns a test red.
- Each cap refused at cap + 1 and accepted at the cap.
- A run past the time limit is stopped and refused.
- No log record carries any value from the request (a sentinel figure in the config never appears in captured
  logs).
- `pip install` without the extra never imports `mcp`.
- A sweep point over a cap is refused; a config that omits `num_sims` runs at the (capped) default.
- What the client receives: if the SDK emits structured content as well as text, the not-advice line and the
  read-back are in both.
- The image's file list holds the package and its dependencies only.

## Out of scope for v0

The demographic prior, renewal-rate path files, `--decompose`, story graphs (the page carries graphs), OAuth, and
any per-user state.
