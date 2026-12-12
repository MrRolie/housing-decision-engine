# The engine as a Claude.ai skill (2026-12-05)

Status: built 2026-12-05; not yet tried in Claude.ai. A third door onto the same run, for a person in Claude.ai: a skill zip uploaded once
under Customize > Skills, whose script runs the engine in Claude's own code-execution sandbox. Nothing is hosted.
The connector (`docs/specs/2026-12-05-connector.md`) stays as built; the skill renders from the same functions.

## What ships

`scripts/build_claude_skill.py` writes `dist/housing-decision-engine.zip` (`dist/` is git-ignored). Its root is one
folder named as the skill:

- `SKILL.md`: frontmatter `name: housing-decision-engine` and a description of at most 200 characters (the help
  center's limit; the platform docs allow 1,024). The body is generated: the not-advice line, a map from the tool
  names the rules use to the commands that run them, the request's fields in the connector's own argument text
  (`connector_work.COMPARE_ARGUMENTS`), what to do when a dependency is missing, then
  `connector_work.answer_flow()` verbatim (the connector's one home for the rules, its caps filled in). The rules
  text is not forked; `answer_flow.md` is unchanged.
- `run.py`: a thin runner over `hde.connector_work` (no `mcp`). `contract [section]`, `compare <request.json>`,
  `source <key>`, `chart <request.json>`. Every output is headed by the not-advice line and written to stdout as
  UTF-8; nothing is written to disk (no bytecode either) but the charts (amended 2026-12-07, cold trials): `chart`
  draws the answer's two charts (`hde.charts`, data only) to PNG files beside the request, never inside the skill
  folder, with matplotlib imported only there; byte-stable for two draws under one matplotlib. Without
  matplotlib it exits 4 and the reader gives the answer flow's table instead. The connector has no equivalent: its
  three tools write no files (A.12).
- `engine/hde/`: the package source, less the modules no run through `run.py` reaches. Five need what the sandbox
  may lack: `connector` (mcp), `cli`, `reporting`, `story_plots`, `story_page` (matplotlib). The sixth,
  `decomposition_text`, needs only the standard library and bundled modules; the CLI alone imports it (its
  `--decompose` text), and `run.py` exposes no `--decompose`.
- `engine/housing_decision_engine-<version>.dist-info/METADATA`: the version from `pyproject.toml`, so the
  document's `engine_version` reads as it does installed, rather than "unknown".

## One core

Three things the connector held behind its `mcp` import move to `connector_work`, and both doors call them: the
not-advice line and the function that heads a result with it, the anchor lookup (`source_record`, the record
or the not-found line with close names), and what each comparison argument is (`COMPARE_ARGUMENTS`). `compare` runs through `connector_work.handle`, so the defaults and the
exception path are the worker's own; the request's seven fields are read (`config`, `sweep`, `break_even`,
`break_even_done`, `crash_panel`, `read_back`, `document`), and any other key is refused. The runner also refuses
a config that is not an object, a sweep, break_even or break_even_done that is not a string or a list of strings, a crash_panel that is not a
string, and a read_back or document that is present but not "short" or "full". The date is the sandbox clock.
The caps are `Limits()`'s defaults.

On the same numpy, results and the engine's refusals are byte-equal to the connector's for the request shapes
the tests list. A request outside those shapes is handled by each door in its own way (the connector's transport
and SDK act before its tools do, for one). Under another numpy, a Monte Carlo summary figure can differ slightly.
The no-section contract differs by design: the connector's is the intake rules, the server's privacy notice and
`compact_contract()`; the skill's is `compact_contract()` alone, since SKILL.md carries the intake rules and the
notice claims what a server does ("keeps no copy"). The core's refusals open "Refused by this connector:" in
both doors: that is the connector's reviewed text, and the skill prints it unchanged.

## Dependencies

numpy and PyYAML. Without either, `run.py` prints one line naming the missing package and exits 3, never a
traceback. SKILL.md says to `pip install` it, and if that is blocked to tell the user the engine cannot run here,
never a result in its place.

## Checked (tests/test_claude_skill.py)

- The zip: one root folder named as the frontmatter `name` (at most 64 characters, `^[a-z0-9-]+$`); a
  description of at most 200 characters; exactly the file list the test owns (no tests, `__pycache__`, docs,
  examples or scenarios); every module of `src/hde` either bundled or named excluded, and every relative import
  in the bundle, lazy ones included, resolving inside it.
- SKILL.md carries `answer_flow()` verbatim, the not-advice line, a command for each tool the rules name, and
  each request field with the connector's text for it. Its own head is run as written: each command in the tool
  map runs from the skill folder; each exit-status clause (`run.py`'s `EXITS`) is a status the runner returns
  (0 a result, 1 an engine refusal or failure, 2 an unusable request, 3 a missing package); the stated forms and
  defaults of `read_back` and `document` are what the runner takes; the install line names the packages the
  runner asks for, beside the sentence forbidding a result in the engine's place.
- Clean room: the zip extracted, a fresh venv holding only the test interpreter's own numpy and PyYAML (no hde, no
  mcp, no matplotlib); `run.py compare` on a $650k first-time-buyer request, a sweep and break-even request and a
  refused one, `contract <section>` and `source` each print the connector's text byte for byte, and `contract`
  prints the compact contract headed; the extracted tree is unchanged afterward; with PyYAML absent, the one-line
  refusal. Each request shape the runner refuses is a headed exit 2; a request nested too deep to decode is a
  headed exit 2, and any unexpected exception a headed exit 1 naming its class alone.
- Under the dev interpreter, where matplotlib and mcp are installed, a run of the extracted `run.py` imports the
  bundled `hde` and neither of them.
- Two builds give the same bytes (fixed timestamps, modes and order).
- Mutations: deleting the not-advice line and widening the file list each turn a test red.

## Not checked

The sandbox's Python and numpy versions, and whether the same figures come out under a different numpy; whether
numpy and PyYAML are preinstalled; whether the skill folder is writable; the upload's size limit; mobile; the
sandbox's time limit against a run at the caps; that the zip is accepted by the upload at all. Those wait for a
first trial in Claude.ai. The build is byte-stable on one toolchain (zlib's output may differ on another).
