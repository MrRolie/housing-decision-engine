"""No request value reaches a log line. The server runs as `hde-connector` in
its own process, every byte it writes to stdout and stderr is captured, and a
sentinel rides every channel a stranger controls: a config figure, an unknown
key's name, a sweep string, a tool name, the query string, the Host and
Origin headers, a refused call, a call stopped at its time limit, and a worker
that crashes. The capture is shown to work first: the server's own lines and
a withheld record are in it."""

import asyncio
import json
import logging
import os
import socket
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path

import httpx2
import pytest
import yaml

from hde import connector

REPO = Path(__file__).resolve().parent.parent
SENTINEL = "7319.0417"  # a figure, so it can ride a numeric field
WORD = "zqxsentinelzqx"  # and a word, for names and headers
HEADERS = {"accept": "application/json, text/event-stream"}


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _rpc(name, args, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
            "params": {"name": name, "arguments": args}}


def _entry_point():
    exe = Path(sys.executable).with_name("hde-connector")
    return [str(exe)] if exe.exists() else [sys.executable, "-c",
                                             "from hde.connector import main; main()"]


@pytest.fixture
def served(tmp_path):
    port = _free_port()
    log = tmp_path / "server.log"
    env = {**os.environ, "HDE_CONNECTOR_PORT": str(port),
           "HDE_CONNECTOR_TIMEOUT_SECONDS": "5",
           # the over-limit call is a heavy run, which the default caps refuse
           "HDE_CONNECTOR_MAX_SIMS": "20000", "HDE_CONNECTOR_MAX_SWEEP_POINTS": "25"}
    env.pop("HDE_CONNECTOR_HOST", None)
    with open(log, "wb") as sink:
        proc = subprocess.Popen(_entry_point(), stdout=sink, stderr=subprocess.STDOUT, env=env)
        try:
            url = f"http://127.0.0.1:{port}/mcp"
            for _ in range(400):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.05)
            yield url, log
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def test_no_request_value_reaches_the_log(served):
    url, log = served
    raw = yaml.safe_load((REPO / "examples/mortgage_house_vs_rent.yaml").read_text())
    raw["rent"]["monthly_rent"] = float(SENTINEL)
    unknown = dict(raw, **{WORD: 1})
    heavy = dict(raw, years=40, simulation={**raw.get("simulation", {}), "num_sims": 20000})
    calls = [
        (_rpc("housing_compare", {"config": raw}), False),
        (_rpc("housing_compare", {"config": unknown}), True),
        (_rpc("housing_compare", {"config": raw,
                                  "sweep": [f"rent.monthly_rent={SENTINEL},2000"]}), False),
        (_rpc("housing_compare", {"config": raw,
                                  "sweep": [f"rent.monthly_rent={SENTINEL},{WORD}"]}), True),
        (_rpc("housing_compare", {"config": raw, "break_even": [f"{WORD}.x={SENTINEL}:9"]}), True),
        (_rpc("housing_compare", {"config": raw, "crash_panel": f"drop={WORD}"}), True),
        (_rpc("housing_compare", {"config": dict(raw, market_scenario={"path": WORD})}), True),
        (_rpc("housing_compare", {"config": WORD}), True),
        (_rpc("housing_compare", {"config": heavy,
                                  "sweep": ["house.value_growth_rate=0:0.04:25"]}), True),
        (_rpc("housing_source", {"key": WORD}), True),
        (_rpc(WORD, {"x": SENTINEL}), True),
    ]
    with httpx2.Client(timeout=60) as h:
        texts = []
        for body, refused in calls:
            r = h.post(url + f"?q={WORD}", json=body,
                       headers={**HEADERS, "x-probe": WORD, "user-agent": WORD})
            assert r.status_code == 200, r.text
            assert r.json()["result"]["isError"] is refused, body
            texts.append(r.json()["result"]["content"][0]["text"])
        # the heavy call was stopped at its limit, and says so
        assert "stopped" in texts[8]
        # headers the transport refuses, carrying the sentinel
        assert h.post(url, json=calls[0][0], headers={**HEADERS, "host": WORD}).status_code == 421
        assert h.post(url, json=calls[0][0],
                      headers={**HEADERS, "origin": f"http://{WORD}"}).status_code == 403
        # a body that is not JSON-RPC
        h.post(url, content=f'{{"{WORD}": {SENTINEL}'.encode(),
               headers={**HEADERS, "content-type": "application/json"})
    time.sleep(0.5)
    text = log.read_text(encoding="utf-8", errors="replace")

    # the capture works: the server's own lines, and a withheld foreign record
    assert "tool=housing_compare outcome=ok" in text
    assert "tool=housing_compare outcome=refused" in text
    assert "tool=housing_compare outcome=timeout" in text
    assert "withheld" in text
    # and nothing a request carried
    assert SENTINEL not in text
    assert WORD not in text


def test_a_crashing_worker_and_a_raising_tool_leave_no_value_in_the_log(monkeypatch):
    """In process, with every logger opened to DEBUG: the worker writes the
    sentinel to its stderr and stdout and dies, and the handler's own
    exception path carries the sentinel in its message."""
    root = logging.getLogger()
    kept_handlers, kept_level = list(root.handlers), root.level
    stream = StringIO()
    handler = connector.configure_logging(stream)
    root.setLevel(logging.DEBUG)
    try:
        monkeypatch.setattr(connector, "WORKER_ARGV", (
            sys.executable, "-c",
            f"import sys; sys.stdin.read(); sys.stderr.write('{WORD}'); "
            f"sys.stdout.write('{WORD}'); raise SystemExit(3)"))
        from mcp import Client
        server = connector.build_server(connector.Settings.from_env({}))

        async def go():
            async with Client(server) as client:
                crashed = await client.call_tool("housing_compare", {"config": {"x": WORD}})
                return crashed
        crashed = asyncio.run(go())
        assert crashed.is_error is True
        # a foreign library logging the sentinel at every level
        for level in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR):
            logging.getLogger("mcp.server.probe").log(level, "value %s", WORD)
        try:
            raise RuntimeError(WORD)
        except RuntimeError:
            logging.getLogger("uvicorn.error").exception("boom %s", WORD)
        text = stream.getvalue()
        assert "tool=housing_compare outcome=error" in text
        assert "withheld" in text
        assert WORD not in text
    finally:
        root.removeHandler(handler)
        for kept in kept_handlers:
            root.addHandler(kept)
        root.setLevel(kept_level)


def _launch(tmp_path, worker_code, port):
    """The real server process, with its worker swapped for `worker_code`:
    whatever the worker writes to its stderr must not reach the server's."""
    launcher = tmp_path / "launch.py"
    launcher.write_text(
        "import sys\n"
        "import hde.connector as c\n"
        f"c.WORKER_ARGV = (sys.executable, '-c', {worker_code!r})\n"
        "c.main()\n", encoding="utf-8")
    env = {**os.environ, "HDE_CONNECTOR_PORT": str(port)}
    env.pop("HDE_CONNECTOR_HOST", None)
    return subprocess.Popen([sys.executable, str(launcher)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)


def _wait_for(port):
    for _ in range(400):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.05)


def test_the_workers_stderr_never_reaches_the_servers(tmp_path):
    port = _free_port()
    worker = ("import sys; sys.stdin.read(); "
              f"sys.stderr.write('{WORD} on the worker stderr'); sys.stderr.flush(); "
              "sys.stdout.write('{\"is_error\": false, \"outcome\": \"ok\", \"text\": \"x\"}')")
    proc = _launch(tmp_path, worker, port)
    try:
        _wait_for(port)
        with httpx2.Client(timeout=30) as h:
            r = h.post(f"http://127.0.0.1:{port}/mcp",
                       json=_rpc("housing_compare", {"config": {"years": 1}}), headers=HEADERS)
        assert r.json()["result"]["isError"] is False
    finally:
        proc.terminate()
        out, err = proc.communicate(timeout=10)
    text = (out + err).decode("utf-8", errors="replace")
    assert "tool=housing_compare outcome=ok" in text  # the capture works
    assert WORD not in text


def test_the_real_workers_warnings_never_reach_the_servers_stderr(served):
    """A config numpy warns on (an infinite rent) through the real worker."""
    url, log = served
    raw = yaml.safe_load((REPO / "examples/mortgage_house_vs_rent.yaml").read_text())
    raw["rent"]["monthly_rent"] = float("inf")
    with httpx2.Client(timeout=60) as h:
        r = h.post(url, content=json.dumps(_rpc("housing_compare", {"config": raw}),
                                           allow_nan=True).encode(),
                   headers={**HEADERS, "content-type": "application/json"})
    assert r.status_code == 200
    time.sleep(0.3)
    text = log.read_text(encoding="utf-8", errors="replace")
    assert "tool=housing_compare outcome=" in text
    assert "Warning" not in text and "invalid value" not in text


def test_a_warning_in_the_server_is_withheld():
    """A warning raised in the server process goes through logging and is
    withheld like any foreign record, never printed with its message."""
    import warnings
    root = logging.getLogger()
    kept_handlers, kept_level = list(root.handlers), root.level
    stream = StringIO()
    handler = connector.configure_logging(stream)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            warnings.warn(f"{WORD} in a warning", RuntimeWarning)
        text = stream.getvalue()
        assert "withheld" in text and "py.warnings" in text
        assert WORD not in text
    finally:
        logging.captureWarnings(False)
        root.removeHandler(handler)
        for kept in kept_handlers:
            root.addHandler(kept)
        root.setLevel(kept_level)
