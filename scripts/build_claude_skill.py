"""
Build the engine as a Claude.ai skill zip (docs/specs/2026-12-05-claude-skill.md).

    uv run python scripts/build_claude_skill.py [--out PATH]

Writes dist/housing-decision-engine.zip by default and prints its path, size
and sha256. The zip's root is one folder named as the skill: SKILL.md
(generated from the connector's answer flow), run.py (scripts/claude_skill/),
the package source under engine/hde/ less the modules a run never reaches, and
a dist-info carrying the version, so the result document names it. Two builds
from the same tree give the same bytes.
"""

import argparse
import ast
import hashlib
import sys
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME = "housing-decision-engine"
DEFAULT_OUT = REPO / "dist" / f"{NAME}.zip"

# The modules no run through run.py reaches. Five need what the sandbox may
# lack: the MCP server (mcp), the CLI and its plots (matplotlib). The sixth,
# decomposition_text, needs only the standard library and bundled modules; it
# is left out because the CLI alone imports it (its --decompose text), and
# run.py exposes no --decompose.
EXCLUDED = ("cli", "connector", "decomposition_text", "reporting", "story_page", "story_plots")

DESCRIPTION = ("Rent vs condo vs house in Canada, now or after renting a while, in present value "
               "under the user's own numbers. Use for any rent-or-buy, condo, house or mortgage "
               "cost question, however casual.")

_STAMP = (1980, 1, 1, 0, 0, 0)


RUNNER = REPO / "scripts" / "claude_skill" / "run.py"


def _runner_constant(name: str):
    """A literal run.py defines, read without running it."""
    for node in ast.parse(RUNNER.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == [name]:
            return ast.literal_eval(node.value)
    raise SystemExit(f"run.py defines no {name}")


def _version() -> str:
    return tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


# The folder Claude.ai shares with the user, where a file written there shows
# in the chat. Believed to be /mnt/user-data/outputs: UNVERIFIED, no run inside
# Claude.ai has confirmed it yet (a smoke test there will).
CHART_FOLDER = "/mnt/user-data/outputs"


def skill_md() -> str:
    """SKILL.md: the frontmatter, the map from the tools the rules name to the
    commands that run them, then the answer flow verbatim."""
    sys.path.insert(0, str(REPO / "src"))
    try:
        from hde import connector_work
    finally:
        sys.path.pop(0)
    if not Path(connector_work.__file__).resolve().is_relative_to(REPO / "src"):
        raise SystemExit(f"hde is imported from {connector_work.__file__}, not this tree's src/")
    NOT_ADVICE, Limits, answer_flow = (connector_work.NOT_ADVICE, connector_work.Limits,
                                       connector_work.answer_flow)
    exits = "\n".join(f"- {code}: {clause}" for code, clause in _runner_constant("EXITS").items())
    forms = " or ".join(f'"{f}"' for f in connector_work.FORMS)
    defaults = " and ".join(f'`{k}` is "{v}"' for k, v in connector_work.DEFAULTS.items())
    fields = "\n".join(f"- `{name}`{' (required)' if name == 'config' else ''}: {text}"
                       for name, text in connector_work.COMPARE_ARGUMENTS.items())
    head = f"""---
name: {NAME}
description: {DESCRIPTION}
---

# Housing decision engine

{NOT_ADVICE}

The engine is bundled in this folder: `run.py` beside this file, the package in `engine/`. The rules below
name three tools and the chart command; each is a command, run with python3 from the folder holding this file:

| Tool the rules name | Command |
|---|---|
| housing_input_contract | `python3 run.py contract`; one block in full: `python3 run.py contract house` |
| housing_compare | `python3 run.py compare REQUEST.json` |
| housing_source | `python3 run.py source simulation.discount_rate` |
| the chart command (rule 7) | `python3 run.py chart REQUEST.json --out {CHART_FOLDER}` |

REQUEST.json stands for the path of the request file you write: a JSON object whose fields are housing_compare's
arguments. Write it outside this folder.
`sweep`, `break_even` and `break_even_done` take one string or a list of them; `read_back` and `document` are {forms}.
By default {defaults}.

{fields}

Each command prints its whole result on stdout, headed by the not-advice line. Its exit status:

{exits}

The engine needs numpy and PyYAML. If a command says one is missing, run `pip install numpy pyyaml` and run the
command again. If the install fails, tell the user plainly that the engine cannot run here, and stop: never
compute, estimate or describe a result in its place.

## The rules

"""
    return head + answer_flow(Limits()).rstrip("\n") + "\n"


def _metadata() -> str:
    return f"Metadata-Version: 2.1\nName: {NAME}\nVersion: {_version()}\n"


def contents() -> dict:
    """Every file of the zip, by its name in it."""
    root = f"{NAME}/"
    files = {f"{root}SKILL.md": skill_md().encode("utf-8"),
             f"{root}run.py": RUNNER.read_bytes(),
             f"{root}engine/hde/answer_flow.md": (REPO / "src" / "hde" / "answer_flow.md").read_bytes(),
             f"{root}engine/housing_decision_engine-{_version()}.dist-info/METADATA":
                 _metadata().encode("utf-8")}
    for path in sorted((REPO / "src" / "hde").glob("*.py")):
        if path.stem not in EXCLUDED:
            files[f"{root}engine/hde/{path.name}"] = path.read_bytes()
    return files


def _dirs(names) -> list:
    out = set()
    for name in names:
        parts = name.split("/")[:-1]
        out |= {"/".join(parts[:i]) + "/" for i in range(1, len(parts) + 1)}
    return sorted(out)


def build(out: Path = DEFAULT_OUT) -> Path:
    files = contents()
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        for name in _dirs(files):
            info = zipfile.ZipInfo(name, date_time=_STAMP)
            info.create_system = 3
            info.external_attr = (0o40755 << 16) | 0x10
            z.writestr(info, b"")
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=_STAMP)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[name], compresslevel=9)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].strip())
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    out = build(parser.parse_args().out)
    data = out.read_bytes()
    print(f"{out}\n{len(data):,} bytes\nsha256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
