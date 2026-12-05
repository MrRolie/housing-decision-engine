"""The connector ships behind an optional extra: the core never imports `mcp`,
the wheel carries the answer flow, and the container image holds the package
and its dependencies only."""

import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

# Every module of the package except the connector itself, imported with `mcp`
# made unimportable, then the CLI run on an example.
_CORE_WITHOUT_MCP = r"""
import importlib, pkgutil, sys

class _NoMcp:
    def find_spec(self, name, path=None, target=None):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError("mcp is not installed in this check")
        return None

sys.meta_path.insert(0, _NoMcp())
import hde
for info in pkgutil.iter_modules(hde.__path__):
    if info.name != "connector":
        importlib.import_module(f"hde.{info.name}")
from hde.cli import main
sys.argv = ["hde", "examples/basic_config.yaml", "--quiet", "--no-monte-carlo"]
code = main()
assert "mcp" not in sys.modules, "mcp was imported"
print("CORE-OK", code)
"""


def test_the_core_never_imports_mcp():
    out = subprocess.run([sys.executable, "-c", _CORE_WITHOUT_MCP], cwd=REPO,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "CORE-OK 0" in out.stdout


def test_the_worker_module_is_part_of_the_core():
    """The worker the server kills at its time limit imports no `mcp`: it is
    started once per call, so it must not pay for the SDK."""
    out = subprocess.run([sys.executable, "-c", _CORE_WITHOUT_MCP.replace(
        'sys.argv = ["hde"', 'import hde.connector_work\nsys.argv = ["hde"')], cwd=REPO,
        capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr


def test_the_extra_and_the_entry_point():
    meta = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    project = meta["project"]
    assert not any(dep.split("[")[0].strip().lower().startswith("mcp")
                   for dep in project["dependencies"])
    assert project["optional-dependencies"]["connector"] == ["mcp>=2.3,<3", "uvicorn"]
    assert project["scripts"]["hde-connector"] == "hde.connector:main"


@pytest.fixture(scope="module")
def wheel(tmp_path_factory):
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    out = tmp_path_factory.mktemp("wheel")
    subprocess.run([uv, "build", "--wheel", "--out-dir", str(out), str(REPO)],
                   check=True, capture_output=True, timeout=300)
    (built,) = out.glob("*.whl")
    return built


def test_the_wheel_carries_the_answer_flow_and_the_connector(wheel):
    names = set(zipfile.ZipFile(wheel).namelist())
    assert "hde/answer_flow.md" in names
    assert "hde/connector.py" in names
    assert "hde/connector_work.py" in names


def test_the_wheel_carries_nothing_outside_the_package(wheel):
    names = zipfile.ZipFile(wheel).namelist()
    outside = [n for n in names if not (n.startswith("hde/") or ".dist-info/" in n)]
    assert outside == []


# The image test builds the container, so it runs only when asked:
#   HDE_TEST_IMAGE=1 uv run --extra dev python -m pytest tests/test_connector_packaging.py
@pytest.mark.skipif(os.environ.get("HDE_TEST_IMAGE") != "1" or shutil.which("docker") is None,
                    reason="set HDE_TEST_IMAGE=1 with docker on PATH to build the image")
def test_the_image_holds_the_package_and_its_dependencies_only():
    tag = "hde-connector:test"
    subprocess.run(["docker", "build", "-t", tag, str(REPO)], check=True, timeout=1800)
    listing = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "python", tag, "-c",
         "import os\n"
         "for root in ('/app', '/home', '/root', '/srv', '/opt'):\n"
         "    for d, _, fs in os.walk(root):\n"
         "        for f in fs: print(os.path.join(d, f))\n"],
        check=True, capture_output=True, text=True, timeout=300).stdout.split()
    assert not any(p.endswith((".yaml", ".md")) and "site-packages" not in p for p in listing)
    assert not any("/tests/" in p or "/examples/" in p or "/docs/" in p
                   for p in listing if "site-packages" not in p)
    pip = subprocess.run(["docker", "run", "--rm", "--entrypoint", "python", tag, "-m", "pip",
                          "show", "-f", "housing-decision-engine"],
                         check=True, capture_output=True, text=True, timeout=300).stdout
    assert "hde/answer_flow.md" in pip
    assert "hde/connector.py" in pip
