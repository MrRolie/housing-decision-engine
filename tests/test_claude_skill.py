"""The engine as a Claude.ai skill zip (docs/specs/2026-12-05-claude-skill.md).

The zip's layout and file list, SKILL.md generated from the answer flow, and a
clean-room run: the zip extracted, a fresh venv holding only numpy and PyYAML,
and the runner's stdout compared byte for byte with what the connector sends
for the same input, for the listed requests."""

import ast
import asyncio
import copy
import hashlib
import importlib.metadata
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work

REPO = Path(__file__).resolve().parent.parent
NAME = "housing-decision-engine"
FTB = "examples/first_time_buyer_montreal.yaml"
NOT_ADVICE = ("This tool compares housing costs under the numbers given; "
              "it does not give financial advice.")

# The modules a run never reaches and that need what the sandbox may lack. Owned
# here, not read from the build script: widening the build's list turns this red.
EXCLUDED = {"connector", "cli", "reporting", "story_plots", "story_page", "decomposition_text"}

# A $650k first-time buyer in Montréal with $80k of cash, a 4.29% quote, $2,000 rent
# and a 10-year horizon: illustrative figures.
FIRST_HOME = {
    "years": 10, "province": "QC",
    "economic": {"mode": "nominal", "inflation_rate": 0.021},
    "condo": {"initial_value": 650000, "monthly_fee": 450, "cash_available": 80000,
              "mortgage_rate": 0.0429, "mortgage_term_years": 25, "mortgage_insurance": "auto",
              "land_transfer_tax": "auto", "municipality": "montreal", "first_time_buyer": True,
              "purchase_costs": 2500},
    "rent": {"monthly_rent": 2000, "invested_down_payment": 80000},
}


def _example(rel=FTB):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _requests():
    refused = copy.deepcopy(_example())
    refused["renewal_rates"] = {"path": "rates.json"}
    return {
        "first_home_650k": {"config": FIRST_HOME},
        "sweep_and_break_even": {"config": _example(), "sweep": "condo.initial_value=420000,480000",
                                 "break_even": ["rent.monthly_rent"], "read_back": "short"},
        "full_document": {"config": FIRST_HOME, "document": "full"},
        "crash_panel": {"config": _example(), "crash_panel": "drop=0.2;year=3;recovery=5"},
        # rent now, buy later: the wait, the take-home and the series, with a sweep of the
        # purchase year
        "wait_then_buy": {"config": _example("examples/wait_then_buy_tight.yaml"),
                          "sweep": "wait.years=2,4"},
        "empty_lists": {"config": FIRST_HOME, "sweep": [], "break_even": []},
        "refused_path_key": {"config": refused},
        "refused_by_the_engine": {"config": {**FIRST_HOME, "no_such_key": 1}},
    }


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_claude_skill", REPO / "scripts" / "build_claude_skill.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _builder().build(tmp_path_factory.mktemp("build") / f"{NAME}.zip")


def _files(zip_path):
    return sorted(n for n in zipfile.ZipFile(zip_path).namelist() if not n.endswith("/"))


def _frontmatter(zip_path):
    text = zipfile.ZipFile(zip_path).read(f"{NAME}/SKILL.md").decode("utf-8")
    assert text.startswith("---\n")
    head, body = text[4:].split("\n---\n", 1)
    return yaml.safe_load(head), body


# --- the zip -------------------------------------------------------------------------

def _expected_files():
    version = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    names = {f"{NAME}/SKILL.md", f"{NAME}/run.py", f"{NAME}/engine/hde/answer_flow.md",
             f"{NAME}/engine/housing_decision_engine-{version}.dist-info/METADATA"}
    names |= {f"{NAME}/engine/hde/{p.name}" for p in (REPO / "src" / "hde").glob("*.py")
              if p.stem not in EXCLUDED}
    return sorted(names)


def test_the_zip_holds_exactly_the_files_the_skill_needs(built):
    assert _files(built) == _expected_files()


def test_nothing_from_outside_the_runtime(built):
    for name in zipfile.ZipFile(built).namelist():
        assert not re.search(r"__pycache__|\.pyc$|/tests?/|/docs/|/examples/|/scenarios/|\.yaml$",
                             name), name


def test_one_root_folder_named_as_the_skill(built):
    meta, _ = _frontmatter(built)
    assert set(meta) == {"name", "description"}
    assert {n.split("/")[0] for n in zipfile.ZipFile(built).namelist()} == {meta["name"]}
    assert meta["name"] == NAME
    assert len(meta["name"]) <= 64 and re.fullmatch(r"[a-z0-9-]+", meta["name"])
    assert 0 < len(meta["description"]) <= 200


def test_the_root_folder_has_its_own_entry(built):
    """An uploader that lists the zip's top level sees one folder."""
    assert f"{NAME}/" in zipfile.ZipFile(built).namelist()


def test_skill_md_carries_the_answer_flow_verbatim_and_the_not_advice_line(built):
    _, body = _frontmatter(built)
    assert work.answer_flow(work.Limits()) in body
    assert "{caps}" not in body
    assert NOT_ADVICE in body


def test_skill_md_states_every_request_field_as_the_connector_does(built):
    _, body = _frontmatter(built)
    assert list(work.COMPARE_ARGUMENTS) == ["config", "sweep", "break_even", "break_even_done",
                                            "crash_panel", "read_back", "document"]
    for name, text in work.COMPARE_ARGUMENTS.items():
        assert re.search(rf"^- `{name}`( \(required\))?: {re.escape(text)}$", body, re.M), name


def test_skill_md_maps_every_tool_the_rules_name_to_a_command(built):
    _, body = _frontmatter(built)
    tools = set(re.findall(r"\bhousing_[a-z_]+", work.answer_flow()))
    assert tools == {"housing_compare", "housing_input_contract", "housing_source"}
    for tool in tools:
        assert re.search(rf"^\|\s*{tool}\s*\|.*run\.py", body, re.M), tool


def test_every_module_is_bundled_or_named_excluded(built):
    source = {p.stem for p in (REPO / "src" / "hde").glob("*.py")}
    bundled = {Path(n).stem for n in _files(built) if "/engine/hde/" in n and n.endswith(".py")}
    assert EXCLUDED <= source, "an exclusion names no module"
    assert bundled == source - EXCLUDED


def _imports(tree):
    """Every module of the package a file imports, lazy imports included."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                if node.module:
                    yield node.module.split(".")[0]
                else:
                    yield from (a.name for a in node.names)
            elif node.module and node.module.split(".")[0] == "hde" and "." in node.module:
                yield node.module.split(".")[1]
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("hde."):
                    yield a.name.split(".")[1]


def _externals(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0]
        elif isinstance(node, ast.Import):
            yield from (a.name.split(".")[0] for a in node.names)


def test_every_import_in_the_bundle_resolves_inside_it(built):
    z = zipfile.ZipFile(built)
    modules = {n: z.read(n).decode("utf-8") for n in _files(built)
               if "/engine/hde/" in n and n.endswith(".py")}
    bundled = {Path(n).stem for n in modules}
    for name, text in modules.items():
        tree = ast.parse(text)
        assert set(_imports(tree)) <= bundled, name
        assert not {"matplotlib", "mcp", "uvicorn", "pydantic"} & set(_externals(tree)), name


def test_two_builds_give_the_same_bytes(built, tmp_path):
    again = _builder().build(tmp_path / f"{NAME}.zip")
    assert again.read_bytes() == built.read_bytes()


def test_every_entry_has_a_fixed_stamp_and_mode(built):
    for info in zipfile.ZipFile(built).infolist():
        assert info.date_time == (1980, 1, 1, 0, 0, 0), info.filename
        mode = info.external_attr >> 16
        assert mode == (0o40755 if info.filename.endswith("/") else 0o100644), info.filename


# --- the clean room ------------------------------------------------------------------

def _link_distribution(name, site):
    dist = importlib.metadata.distribution(name)
    for top in sorted({Path(str(f)).parts[0] for f in dist.files or ()}):
        if top.startswith("..") or top.endswith(".pth"):
            continue
        target = Path(dist.locate_file(top))
        if target.exists() and not (site / top).exists():
            (site / top).symlink_to(target)


def _venv(root, dists):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root)], check=True,
                   capture_output=True, timeout=120)
    python = root / "bin" / "python"
    site = Path(subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_paths()"
                                "['purelib'])"], check=True, capture_output=True, text=True,
                               timeout=60).stdout.strip())
    for dist in dists:
        _link_distribution(dist, site)
    return python


_CLEAN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C"}


def _tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def room(built, tmp_path_factory):
    base = tmp_path_factory.mktemp("room")
    zipfile.ZipFile(built).extractall(base / "skill")
    python = _venv(base / "venv", ("numpy", "PyYAML"))
    return {"base": base, "skill": base / "skill" / NAME, "python": python,
            "before": _tree(base / "skill")}


def _run(room, *args, stdin=None):
    """The runner as the sandbox runs it: the venv's python, a working directory
    outside the skill, no PYTHONPATH."""
    return subprocess.run([str(room["python"]), str(room["skill"] / "run.py"), *args],
                          cwd=room["base"], env=_CLEAN_ENV, capture_output=True, input=stdin,
                          timeout=300)


def test_the_clean_room_holds_numpy_and_pyyaml_only(room):
    probe = ("import importlib, json\n"
             "out = {}\n"
             "for m in ('numpy', 'yaml', 'hde', 'mcp', 'matplotlib', 'uvicorn'):\n"
             "    try:\n"
             "        importlib.import_module(m); out[m] = True\n"
             "    except ImportError:\n"
             "        out[m] = False\n"
             "import numpy, yaml\n"
             "out['versions'] = [numpy.__version__, yaml.__version__]\n"
             "print(json.dumps(out))\n")
    out = subprocess.run([str(room["python"]), "-c", probe], cwd=room["base"], env=_CLEAN_ENV,
                         capture_output=True, text=True, check=True, timeout=120)
    seen = json.loads(out.stdout)
    import numpy
    assert seen == {"numpy": True, "yaml": True, "hde": False, "mcp": False,
                    "matplotlib": False, "uvicorn": False,
                    "versions": [numpy.__version__, yaml.__version__]}


def _connector_text(tool, args):
    from mcp import Client

    from hde import connector
    server = connector.build_server(connector.Settings.from_env({}))

    async def go():
        async with Client(server) as client:
            return await client.call_tool(tool, args)
    result = asyncio.run(go())
    assert len(result.content) == 1
    return bool(result.is_error), result.content[0].text


@pytest.mark.parametrize("case", list(_requests()))
def test_compare_prints_the_connectors_text(room, tmp_path, case):
    request = _requests()[case]
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    out = _run(room, "compare", str(path))
    is_error, text = _connector_text("housing_compare", request)
    assert out.stdout.decode("utf-8") == text + "\n"
    assert out.returncode == (1 if is_error else 0)
    assert is_error == case.startswith("refused")


def test_compare_reads_the_request_on_stdin(room):
    request = {"config": FIRST_HOME, "read_back": "short"}
    out = _run(room, "compare", "-", stdin=json.dumps(request).encode("utf-8"))
    _, text = _connector_text("housing_compare", request)
    assert out.returncode == 0
    assert out.stdout.decode("utf-8") == text + "\n"


@pytest.mark.parametrize("args, tool, call", [
    (("contract", "house"), "housing_input_contract", {"section": "house"}),
    (("contract", "market_scenario"), "housing_input_contract", {"section": "market_scenario"}),
    (("contract", "no_such_block"), "housing_input_contract", {"section": "no_such_block"}),
    (("source", "simulation.discount_rate"), "housing_source", {"key": "simulation.discount_rate"}),
    (("source", "simulation.discount"), "housing_source", {"key": "simulation.discount"}),
])
def test_a_lookup_prints_the_connectors_text(room, args, tool, call):
    out = _run(room, *args)
    is_error, text = _connector_text(tool, call)
    assert out.stdout.decode("utf-8") == text + "\n"
    assert out.returncode == (1 if is_error else 0)


def test_the_contract_is_the_compact_contract_headed(room):
    """The connector's no-section contract adds the intake rules (SKILL.md
    carries them) and the server's privacy notice (a server's claim): the
    skill's is the compact contract alone, headed."""
    out = _run(room, "contract")
    assert out.returncode == 0
    assert out.stdout.decode("utf-8") == f"{NOT_ADVICE}\n\n{work.compact_contract()}\n"


@pytest.mark.parametrize("request_, why", [
    ({"sweep": "years=5,10"}, "config"),
    ([FIRST_HOME], "object"),
])
def test_a_request_outside_the_six_fields_is_refused(room, tmp_path, request_, why):
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request_), encoding="utf-8")
    out = _run(room, "compare", str(path))
    text = out.stdout.decode("utf-8")
    assert out.returncode == 2
    assert text.startswith(NOT_ADVICE + "\n\n")
    assert why in text
    assert "READ-BACK" not in text


@pytest.mark.parametrize("key, value", [
    ("limits", {"num_sims": 100_000}), ("today", "2030-01-01"), ("8271", 1),
])
def test_an_unknown_key_is_refused_with_the_six_fields_and_never_its_name(room, tmp_path, key,
                                                                           value):
    path = tmp_path / "request.json"
    path.write_text(json.dumps({"config": FIRST_HOME, key: value}), encoding="utf-8")
    out = _run(room, "compare", str(path))
    text = out.stdout.decode("utf-8")
    assert out.returncode == 2
    assert text.startswith(NOT_ADVICE + "\n\n")
    assert key not in text
    for field in work.COMPARE_ARGUMENTS:
        assert field in text, field
    assert "READ-BACK" not in text


def test_a_request_that_is_not_json_is_refused_without_quoting_it(room, tmp_path):
    path = tmp_path / "request.json"
    path.write_text('{"config": {"secret-figure-8271": ', encoding="utf-8")
    out = _run(room, "compare", str(path))
    assert out.returncode == 2
    assert "secret-figure-8271" not in out.stdout.decode("utf-8")
    assert out.stderr == b""


def test_usage_is_printed_for_an_unknown_command(room):
    out = _run(room, "frobnicate")
    assert out.returncode == 2
    assert out.stdout.decode("utf-8").startswith(NOT_ADVICE + "\n\n")
    assert "run.py compare" in out.stdout.decode("utf-8")


def test_the_runs_leave_the_skill_folder_unchanged(room, tmp_path):
    path = tmp_path / "request.json"
    path.write_text(json.dumps({"config": FIRST_HOME}), encoding="utf-8")
    for args in (("compare", str(path)), ("contract",), ("source", "simulation.discount_rate")):
        assert _run(room, *args).returncode == 0
    assert _tree(room["base"] / "skill") == room["before"]


def test_the_document_names_the_engine_version(room, tmp_path):
    path = tmp_path / "request.json"
    path.write_text(json.dumps({"config": FIRST_HOME, "document": "full"}), encoding="utf-8")
    text = _run(room, "compare", str(path)).stdout.decode("utf-8")
    version = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert f'"engine_version": "{version}"' in text


def test_a_missing_dependency_is_one_line_and_no_traceback(built, tmp_path):
    zipfile.ZipFile(built).extractall(tmp_path / "skill")
    python = _venv(tmp_path / "venv", ("numpy",))
    out = subprocess.run([str(python), str(tmp_path / "skill" / NAME / "run.py"), "contract"],
                         cwd=tmp_path, env=_CLEAN_ENV, capture_output=True, timeout=120)
    text = out.stdout.decode("utf-8")
    assert out.returncode == 3
    assert out.stderr == b""
    assert text.startswith(NOT_ADVICE + "\n\n")
    head, line = text.rstrip("\n").split("\n\n")
    assert "\n" not in line
    assert "PyYAML" in line and "pip install pyyaml" in line


# --- what a run imports, where matplotlib and mcp are installed -----------------------

_PROBE = r"""
import json, runpy, sys
skill, request = sys.argv[1], sys.argv[2]
ns = runpy.run_path(skill + "/run.py", run_name="probe")
codes = [ns["main"](["compare", request]), ns["main"](["contract"]),
         ns["main"](["contract", "house"]), ns["main"](["source", "simulation.discount_rate"])]
import hde
sys.stderr.write(json.dumps({"codes": codes, "hde": hde.__file__,
                             "matplotlib": "matplotlib" in sys.modules,
                             "mcp": "mcp" in sys.modules}))
"""


def test_a_run_imports_neither_matplotlib_nor_mcp(built, tmp_path):
    importlib.util.find_spec("matplotlib") or pytest.fail("matplotlib must be installed here")
    zipfile.ZipFile(built).extractall(tmp_path / "skill")
    skill = tmp_path / "skill" / NAME
    path = tmp_path / "request.json"
    path.write_text(json.dumps(_requests()["sweep_and_break_even"]), encoding="utf-8")
    out = subprocess.run([sys.executable, "-c", _PROBE, str(skill), str(path)], cwd=tmp_path,
                         capture_output=True, text=True, timeout=300)
    seen = json.loads(out.stderr.strip().splitlines()[-1])
    assert seen["codes"] == [0, 0, 0, 0]
    assert Path(seen["hde"]).resolve().is_relative_to(skill.resolve())
    assert seen["matplotlib"] is False and seen["mcp"] is False


# --- one core ------------------------------------------------------------------------

def test_the_connector_heads_with_the_cores_line():
    from hde import connector
    assert work.NOT_ADVICE == NOT_ADVICE
    assert connector.NOT_ADVICE is work.NOT_ADVICE
    assert work.headed("x") == f"{NOT_ADVICE}\n\nx"


def test_the_runners_own_copy_is_the_cores_line():
    """run.py states the line once more, for what it prints before the engine
    can be imported (usage, a missing package)."""
    tree = ast.parse((REPO / "scripts" / "claude_skill" / "run.py").read_text(encoding="utf-8"))
    (value,) = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                and [getattr(t, "id", None) for t in n.targets] == ["NOT_ADVICE"]]
    assert value == work.NOT_ADVICE


def test_the_build_writes_into_dist_which_git_ignores():
    out = subprocess.run(["git", "check-ignore", "-q", f"dist/{NAME}.zip"], cwd=REPO, timeout=30)
    assert out.returncode == 0
    assert _builder().DEFAULT_OUT == REPO / "dist" / f"{NAME}.zip"


def test_the_build_prints_path_size_and_digest(tmp_path):
    out = subprocess.run([sys.executable, str(REPO / "scripts" / "build_claude_skill.py"),
                          "--out", str(tmp_path / "s.zip")], capture_output=True, text=True,
                         check=True, timeout=120)
    data = (tmp_path / "s.zip").read_bytes()
    assert str(tmp_path / "s.zip") in out.stdout
    assert f"{len(data):,} bytes" in out.stdout
    assert hashlib.sha256(data).hexdigest() in out.stdout


# --- what SKILL.md says each exit status means ----------------------------------------

def _exit_clauses(body):
    """SKILL.md's exit-status list: `- N: clause`, one line each."""
    return {int(code): clause for code, clause in re.findall(r"^- ([0-9]): (.+)$", body, re.M)}


def test_skill_md_gives_each_exit_status_its_own_clause(built):
    _, body = _frontmatter(built)
    clauses = _exit_clauses(body)
    assert set(clauses) == {0, 1, 2, 3, 4}
    assert "fail" in clauses[1] and "refus" in clauses[1]
    assert "matplotlib" in clauses[4] and "table" in clauses[4]
    assert "request" in clauses[2]
    assert "numpy" in clauses[3] and "PyYAML" in clauses[3]
    assert "nonzero exit is a refusal" not in body


def test_each_stated_exit_status_is_what_the_runner_returns(built, room, tmp_path):
    """0 to 4 as the runner returns them: a result, an engine refusal, an
    unusable request, a missing engine package and, in the clean room, which
    holds no matplotlib, a chart that cannot be drawn."""
    _, body = _frontmatter(built)
    good, refused, bad = (tmp_path / n for n in ("good.json", "refused.json", "bad.json"))
    good.write_text(json.dumps({"config": FIRST_HOME}), encoding="utf-8")
    refused.write_text(json.dumps({"config": {**FIRST_HOME, "no_such_key": 1}}), encoding="utf-8")
    bad.write_text(json.dumps({"config": FIRST_HOME, "limits": {}}), encoding="utf-8")
    seen = {_run(room, "compare", str(good)).returncode,
            _run(room, "compare", str(refused)).returncode,
            _run(room, "compare", str(bad)).returncode,
            _run(room, "chart", str(good)).returncode}
    python = _venv(tmp_path / "venv", ("numpy",))
    seen.add(subprocess.run([str(python), str(room["skill"] / "run.py"), "contract"],
                            cwd=tmp_path, env=_CLEAN_ENV, capture_output=True,
                            timeout=120).returncode)
    assert seen == set(_exit_clauses(body)) == {0, 1, 2, 3, 4}


_FAILING_ENGINE = r"""
import json, runpy, sys
ns = runpy.run_path(sys.argv[1] + "/run.py", run_name="probe")
from hde import connector_work
def boom(*a, **k):
    raise TypeError("a figure 4471 the message must not carry")
connector_work.compare = boom
code = ns["main"](["compare", sys.argv[2]])
sys.stderr.write(json.dumps({"code": code}))
"""


def test_an_engine_failure_exits_1_with_its_class_alone(built, tmp_path):
    zipfile.ZipFile(built).extractall(tmp_path / "skill")
    path = tmp_path / "request.json"
    path.write_text(json.dumps({"config": FIRST_HOME}), encoding="utf-8")
    out = subprocess.run([sys.executable, "-c", _FAILING_ENGINE, str(tmp_path / "skill" / NAME),
                          str(path)], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert json.loads(out.stderr.strip().splitlines()[-1]) == {"code": 1}
    assert out.stdout == (f"{NOT_ADVICE}\n\nThe engine failed on this input (TypeError); "
                          "nothing was computed.\n")


def test_the_runner_docstring_restates_no_exit_status():
    """The statuses have one home, run.py's EXITS, which SKILL.md renders."""
    doc = ast.get_docstring(ast.parse((REPO / "scripts" / "claude_skill" / "run.py")
                                      .read_text(encoding="utf-8")))
    assert "EXITS" in doc
    assert not re.search(r"\b[0-3]:", doc)


# --- nothing leaves the runner unheaded ----------------------------------------------

@pytest.mark.parametrize("raw", [
    b"[" * 200_000 + b"]" * 200_000,
    b'{"config": ' + b'{"a": ' * 100_000 + b"1" + b"}" * 100_000 + b"}",
    b"\xff\xfe not utf-8",
], ids=["deep_list", "deep_config", "not_utf8"])
def test_a_request_that_cannot_be_decoded_is_a_headed_exit_2(room, tmp_path, raw):
    path = tmp_path / "request.json"
    path.write_bytes(raw)
    out = _run(room, "compare", str(path))
    assert out.stderr == b""
    assert out.returncode == 2, out.stdout[:300]
    text = out.stdout.decode("utf-8")
    assert text.startswith(NOT_ADVICE + "\n\n")
    assert text.count("\n") == 3


_UNEXPECTED = r"""
import json, runpy, sys
ns = runpy.run_path(sys.argv[1] + "/run.py", run_name="probe")
from hde import connector_work
def boom(*a, **k):
    raise KeyError("a figure 5813 the message must not carry")
connector_work.source_record = boom
code = ns["main"](["source", "simulation.discount_rate"])
sys.stderr.write(json.dumps({"code": code}))
"""


def test_an_unexpected_failure_is_headed_and_names_its_class_alone(built, tmp_path):
    zipfile.ZipFile(built).extractall(tmp_path / "skill")
    out = subprocess.run([sys.executable, "-c", _UNEXPECTED, str(tmp_path / "skill" / NAME)],
                         cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert json.loads(out.stderr.strip().splitlines()[-1]) == {"code": 1}
    assert out.stdout.startswith(NOT_ADVICE + "\n\n")
    assert "KeyError" in out.stdout and "5813" not in out.stdout
    assert out.stdout.count("\n") == 3


# --- the listed shapes, refused by both doors ----------------------------------------

_SCHEMA_REFUSED = [
    ("read_back", None), ("read_back", ""), ("read_back", "medium"),
    ("document", None), ("document", ""), ("document", "medium"),
    ("sweep", 5), ("sweep", [1]), ("sweep", {"years": 5}), ("sweep", ["years=5,10", 2]),
    ("break_even", 5), ("break_even", [1]),
    ("crash_panel", 5), ("crash_panel", ["drop=0.2;year=3;recovery=5"]),
    ("config", [1]), ("config", "years: 10"), ("config", None),
]


@pytest.mark.parametrize("field, value", _SCHEMA_REFUSED,
                         ids=[f"{f}={v!r}" for f, v in _SCHEMA_REFUSED])
def test_each_listed_shape_is_refused_by_both_doors(room, tmp_path, field, value):
    request = {"config": FIRST_HOME, field: value}
    is_error, _ = _connector_text("housing_compare", request)
    assert is_error, "the connector accepts this"
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    out = _run(room, "compare", str(path))
    text = out.stdout.decode("utf-8")
    assert out.returncode == 2
    assert text.startswith(NOT_ADVICE + "\n\n")
    assert field in text and "READ-BACK" not in text


def test_absent_and_null_optional_arguments_run_as_the_connector_runs_them(room, tmp_path):
    request = {"config": FIRST_HOME, "sweep": None, "break_even": None, "crash_panel": None,
               "read_back": "full", "document": "short"}
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    out = _run(room, "compare", str(path))
    _, text = _connector_text("housing_compare", request)
    assert out.returncode == 0
    assert out.stdout.decode("utf-8") == text + "\n"


# --- SKILL.md's own head, run as written ---------------------------------------------

def _map_commands(body):
    """Every command SKILL.md's tool map gives, as written."""
    rows = re.findall(r"^\| housing_[a-z_]+ \|(.+)\|$", body, re.M)
    return [cmd for row in rows for cmd in re.findall(r"`(python3 run\.py[^`]*)`", row)]


def test_every_command_in_the_map_runs_as_written(built, room, tmp_path):
    _, body = _frontmatter(built)
    commands = _map_commands(body)
    assert len(commands) >= 3
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"config": FIRST_HOME}), encoding="utf-8")
    for command in commands:
        words = command.split()
        assert words[:2] == ["python3", "run.py"], command
        args = [str(request) if w == "REQUEST.json" else w for w in words[2:]]
        # As SKILL.md says: python3, from the folder holding SKILL.md.
        out = subprocess.run([str(room["python"]), "run.py", *args], cwd=room["skill"],
                             env=_CLEAN_ENV, capture_output=True, timeout=300)
        assert out.returncode == 0, (command, out.stdout[:300])
        assert out.stdout.decode("utf-8").startswith(NOT_ADVICE + "\n\n"), command


def _runner_literal(name):
    tree = ast.parse((REPO / "scripts" / "claude_skill" / "run.py").read_text(encoding="utf-8"))
    (value,) = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                and [getattr(t, "id", None) for t in n.targets] == [name]]
    return value


def test_the_install_paragraph_names_the_packages_the_runner_asks_for(built):
    _, body = _frontmatter(built)
    (install,) = re.findall(r"`pip install ([^`]+)`", body)
    assert set(install.split()) == set(_runner_literal("_PIP").values()) == {"numpy", "pyyaml"}
    assert "never\ncompute, estimate or describe a result in its place." in body \
        or "never compute, estimate or describe a result in its place." in body
    assert "cannot run here" in body


def test_the_stated_forms_and_defaults_are_what_the_runner_takes(built, room, tmp_path):
    _, body = _frontmatter(built)
    (forms,) = re.findall(r'`read_back` and `document`\s+are\s+"(\w+)"\s+or\s+"(\w+)"', body)
    (defaults,) = re.findall(r'[Bb]y default\s+`read_back`\s+is\s+"(\w+)"\s+and\s+`document`\s+is'
                             r'\s+"(\w+)"', body)
    path = tmp_path / "request.json"

    def run(**fields):
        path.write_text(json.dumps({"config": FIRST_HOME, **fields}), encoding="utf-8")
        return _run(room, "compare", str(path))

    for form in forms:
        for field in ("read_back", "document"):
            assert run(**{field: form}).returncode == 0, (field, form)
    for field in ("read_back", "document"):
        assert run(**{field: "medium"}).returncode == 2
    stated = run(read_back=defaults[0], document=defaults[1])
    assert stated.returncode == 0
    assert run().stdout == stated.stdout


# --- the words Claude acts on, pinned --------------------------------------------------

def test_each_exit_line_says_what_to_do_word_for_word(built):
    """Short prose Claude acts on, pinned by equality: run.py's EXITS and the
    lines SKILL.md renders from it."""
    expected = {
        0: "a result.",
        1: "the engine refused the request or failed on it: show the text and act on it.",
        2: "the command or the request is not usable: fix it and run it again.",
        3: "numpy or PyYAML is missing: install it as the next paragraph says.",
        4: "the charts cannot be drawn here (matplotlib is missing): give the table rule 7 "
           "names instead.",
    }
    assert _runner_literal("EXITS") == expected
    _, body = _frontmatter(built)
    assert _exit_clauses(body) == expected



def test_skill_md_says_the_request_file_is_a_placeholder_written_outside_the_folder(built):
    _, body = _frontmatter(built)
    assert ("REQUEST.json stands for the path of the request file you write: a JSON object whose fields are "
            "housing_compare's arguments. Write it outside this folder.") in " ".join(body.split())


@pytest.mark.parametrize("raw, leaks", [
    (b'{"config": "\xff"}', ("0xff", "\\xff", "\xff", "position", "invalid start byte")),
    (b"[" * 200_000 + b"]" * 200_000, ("recursion", "depth")),
    (b'{"config": {"years": 10,, }}', ("Expecting", "line", "column", "char")),
], ids=["invalid_utf8", "too_deep", "bad_json"])
def test_a_decode_refusal_names_the_class_and_never_the_message(room, tmp_path, raw, leaks):
    path = tmp_path / "request.json"
    path.write_bytes(raw)
    out = _run(room, "compare", str(path))
    assert out.returncode == 2
    assert b"\xff" not in out.stdout
    text = out.stdout.decode("utf-8")
    assert re.search(r"\((UnicodeDecodeError|RecursionError|JSONDecodeError)\)\.$", text.rstrip("\n"))
    for leak in leaks:
        assert leak not in text, leak
