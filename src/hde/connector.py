"""
The connector: the engine as a remote MCP server, for a person in a chat
client with no shell (docs/specs/2026-12-05-connector.md).

Streamable HTTP, stateless, authless. Three read-only tools render from the
same functions the CLI prints: `housing_compare` (the run, `hde.run`),
`housing_input_contract` (a compact form quoting `--print-schema`'s notes,
or one block of it whole) and `housing_source` (one record of
`--print-anchors`). Installed with the `connector` extra; the core never
imports this module.

A public endpoint takes its config from a stranger's model, so:

- every comparison runs in its own worker process (`hde.connector_work`),
  killed at the per-call time limit, at most `max_concurrent` at once, behind
  one global rate limit;
- a config key that would open a file is refused, and the work a call may ask
  for is capped (`connector_work.Limits`);
- the request body is capped and the Host header checked by the SDK's own
  transport guards, configured here;
- nothing a request carries reaches a log line: the server logs a tool name,
  an outcome class and a duration, and withholds every other library's
  record (`configure_logging`).

Every setting comes from the environment (`Settings.from_env`). Run it with
`hde-connector`; `hde.connector:app` is the same ASGI app for a host that
brings its own server, whose access log is then the host's to switch off.
"""

import asyncio
import dataclasses
import datetime
import difflib
import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Annotated, Any, Callable, Dict, List, Literal, Mapping, Optional, Tuple

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp_types import CallToolResult, TextContent, ToolAnnotations
    from pydantic import Field
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError("hde.connector needs the connector extra: "
                      "pip install 'housing-decision-engine[connector]'") from e

from .connector_work import (DROP, REFUSED, Limits, answer_flow, answer_flow_lead, caps_text,
                             answer_flow_section, compact_contract, contract_section)

NOT_ADVICE = ("This tool compares housing costs under the numbers given; "
              "it does not give financial advice.")

NOTICE = ("Send amounts only: no name, address, email or account number. This server keeps "
          "no copy of what is sent and writes none of it to its logs.")

LOG = logging.getLogger("hde.connector")

# The worker a comparison runs in: the request on stdin, the response on stdout.
WORKER_ARGV: Tuple[str, ...] = (sys.executable, "-m", "hde.connector_work")

ANNOTATIONS = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                              idempotent_hint=True, open_world_hint=False)


# --- settings ------------------------------------------------------------------------

_LOCAL_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
_LOCAL_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")

# field -> environment variable
_ENV = {
    "host": "HDE_CONNECTOR_HOST",
    "port": "HDE_CONNECTOR_PORT",
    "timeout_seconds": "HDE_CONNECTOR_TIMEOUT_SECONDS",
    "queue_seconds": "HDE_CONNECTOR_QUEUE_SECONDS",
    "max_concurrent": "HDE_CONNECTOR_MAX_CONCURRENT",
    "calls_per_minute": "HDE_CONNECTOR_CALLS_PER_MINUTE",
    "cheap_calls_per_minute": "HDE_CONNECTOR_CHEAP_CALLS_PER_MINUTE",
    "max_body_bytes": "HDE_CONNECTOR_MAX_BODY_BYTES",
    "allowed_hosts": "HDE_CONNECTOR_ALLOWED_HOSTS",
    "allowed_origins": "HDE_CONNECTOR_ALLOWED_ORIGINS",
    "notice": "HDE_CONNECTOR_NOTICE",
}
_LIMITS_ENV = {
    "num_sims": "HDE_CONNECTOR_MAX_SIMS",
    "years": "HDE_CONNECTOR_MAX_YEARS",
    "sweep_points": "HDE_CONNECTOR_MAX_SWEEP_POINTS",
    "break_evens": "HDE_CONNECTOR_MAX_BREAK_EVENS",
    "crash_cells": "HDE_CONNECTOR_MAX_CRASH_CELLS",
}


@dataclass(frozen=True)
class Settings:
    """Everything the server takes, each from one environment variable."""
    host: str = "127.0.0.1"
    port: int = 8000
    timeout_seconds: float = 30.0
    queue_seconds: float = 30.0
    max_concurrent: int = 2
    calls_per_minute: int = 60
    cheap_calls_per_minute: int = 60
    max_body_bytes: int = 65536
    allowed_hosts: Tuple[str, ...] = _LOCAL_HOSTS
    allowed_origins: Tuple[str, ...] = _LOCAL_ORIGINS
    notice: str = ""
    limits: Limits = Limits()

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        env = os.environ if env is None else env
        values: Dict[str, Any] = {}
        for name, var in _ENV.items():
            if var in env:
                values[name] = _parse(var, env[var], type(getattr(cls, name)))
        limits = {name: _parse(var, env[var], int)
                  for name, var in _LIMITS_ENV.items() if var in env}
        return cls(**values, limits=Limits(**limits))

    def replace(self, **changes: Any) -> "Settings":
        return dataclasses.replace(self, **changes)

    def replace_limits(self, **changes: Any) -> "Settings":
        return dataclasses.replace(self, limits=dataclasses.replace(self.limits, **changes))


def _parse(var: str, text: str, kind: type) -> Any:
    if kind is tuple:
        return tuple(part.strip() for part in text.split(",") if part.strip())
    if kind is str:
        return text
    try:
        value = kind(text)
    except ValueError:
        raise ValueError(f"{var} must be a number, got {text!r}") from None
    if value <= 0:
        raise ValueError(f"{var} must be above 0, got {text!r}")
    return value


def notice_text(settings: Settings) -> str:
    """The notice at collection: the fixed text, which claims only what this
    code does, then where it runs and the privacy-notice pointer, which only
    the host can state (`HDE_CONNECTOR_NOTICE`; nothing while unset)."""
    return f"{NOTICE} {settings.notice}" if settings.notice else NOTICE


# --- the hosted guards ---------------------------------------------------------------

class RateLimit:
    """One limit for every caller: a hosted client may reach the server from
    its vendor's addresses, so one address can be every user."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic):
        self.per_minute = per_minute
        self._clock = clock
        self._stamps: deque = deque()

    def allow(self) -> bool:
        now = self._clock()
        while self._stamps and now - self._stamps[0] >= 60.0:
            self._stamps.popleft()
        if len(self._stamps) >= self.per_minute:
            return False
        self._stamps.append(now)
        return True


@dataclass(frozen=True)
class Reply:
    is_error: bool
    text: str
    outcome: str  # ok | refused | rate_limited | busy | timeout | error


class Gate:
    """At most `max_concurrent` comparisons at once, each in a worker process.
    Two budgets, each refused for its own cause: the wait for a slot
    (`queue_seconds`, refused as busy), then the run itself
    (`timeout_seconds`, whole, refused as an overrun and stopped)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.running = 0
        self._slots: Optional[asyncio.Semaphore] = None

    def _semaphore(self) -> asyncio.Semaphore:
        if self._slots is None:
            self._slots = asyncio.Semaphore(self.settings.max_concurrent)
        return self._slots

    async def compare(self, config: Any, *, sweep: Any, break_even: Any,
                      crash_panel: Optional[str], read_back: str,
                      document: str = "short") -> Reply:
        wait = self.settings.queue_seconds
        slots = self._semaphore()
        try:
            await asyncio.wait_for(slots.acquire(), timeout=wait)
        except (asyncio.TimeoutError, TimeoutError):
            n = self.settings.max_concurrent
            return Reply(True, f"{REFUSED} the server is busy: it runs "
                               f"{n} comparison{'' if n == 1 else 's'} at once, and no "
                               f"slot opened within {wait:g} s. Try again shortly.",
                         "busy")
        self.running += 1
        try:
            payload = {"op": "compare", "config": config, "sweep": sweep,
                       "break_even": break_even, "crash_panel": crash_panel,
                       "read_back": read_back, "document": document,
                       "today": datetime.date.today().isoformat(),
                       "limits": dataclasses.asdict(self.settings.limits)}
            return await self._run(payload)
        finally:
            self.running -= 1
            slots.release()

    async def _run(self, payload: Dict[str, Any]) -> Reply:
        limit = self.settings.timeout_seconds
        proc = await asyncio.create_subprocess_exec(
            *WORKER_ARGV, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(
                proc.communicate(json.dumps(payload).encode("utf-8")), timeout=limit)
        except (asyncio.TimeoutError, TimeoutError):
            return Reply(True, f"{REFUSED} the run passed the {limit:g} s run limit and was "
                               f"stopped; nothing was computed. A smaller run fits: fewer "
                               f"sweep points or fewer Monte Carlo paths.", "timeout")
        finally:
            # A timeout, a cancelled call (the client went away) or any other
            # exit: the worker is stopped and reaped before the slot frees.
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        try:
            reply = json.loads(out.decode("utf-8")) if proc.returncode == 0 else None
        except ValueError:
            reply = None
        if not isinstance(reply, dict) or "text" not in reply:
            return Reply(True, "The engine's worker stopped without an answer; nothing was "
                               "computed.", "error")
        return Reply(bool(reply["is_error"]), str(reply["text"]),
                     str(reply.get("outcome") or ("refused" if reply["is_error"] else "ok")))


# --- the not-advice line -------------------------------------------------------------

def _headed(result: Any) -> Any:
    """`result` with the not-advice line heading its first text block."""
    if isinstance(result, CallToolResult):
        result = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    if not isinstance(result, dict) or not isinstance(result.get("content"), list):
        return result
    content = list(result["content"])
    for i, block in enumerate(content):
        if isinstance(block, dict) and block.get("type") == "text":
            content[i] = {**block, "text": f"{NOT_ADVICE}\n\n{block.get('text', '')}"}
            break
    else:
        content.insert(0, {"type": "text", "text": NOT_ADVICE})
    return {**result, "content": content}


async def _head_every_tool_result(ctx: Any, call_next: Any) -> Any:
    """The one place the not-advice line is added: every `tools/call` result,
    refusals included, and the SDK's own argument and unknown-tool errors,
    which no tool function sees."""
    result = await call_next(ctx)
    return _headed(result) if ctx.method == "tools/call" else result


# --- the server ----------------------------------------------------------------------

_COMPARE = (
    "Compare renting, a condo and a house in present value under the user's own numbers. "
    "config is the scenario as a JSON object, keyed as housing_input_contract lists. "
    "sweep (KEY=v1,v2,... or KEY=start:stop:n), break_even (KEY or KEY=lo:hi) and "
    "crash_panel take the hde command line's grammar. Returns, in order: the not-advice line, "
    "the answer flow's lead paragraph, the read-back block (full by default: every default "
    "applied, with its source, and every warning; short on request), then the result "
    "document without " + ", ".join(f'"{key}"' for key in DROP) + ", unless document='full'."
)
_CONTRACT = (
    "The input contract, headed by the intake rules: every config key housing_compare takes, "
    "one line each (whether required, and its schema note's sentences on default, unit and "
    "accepted values). section='house' (or any "
    "block) returns that block's full schema with every rule. Read it before asking the user "
    "for figures."
)
_SOURCE = (
    "One record of the engine's provenance registry by its name (as the assumptions of a "
    "document='full' run name it): the figure, its source, its date and its link."
)


def build_server(settings: Settings, *, clock: Callable[[], float] = time.monotonic
                 ) -> MCPServer:
    from .serialization import anchors_to_dict, engine_version

    # Two budgets, so lookups (the contract, a source) cannot spend the
    # comparisons' and the reverse.
    budgets = {"compare": (RateLimit(settings.calls_per_minute, clock=clock), "comparison"),
               "lookup": (RateLimit(settings.cheap_calls_per_minute, clock=clock), "lookup")}
    gate = Gate(settings)
    server = MCPServer(name="housing-decision-engine", instructions=answer_flow(settings.limits),
                       version=engine_version(), middleware=[_head_every_tool_result])

    async def guarded(name: str, work: Callable[[], Any], budget: str) -> CallToolResult:
        started = time.monotonic()
        outcome = "cancelled"
        limiter, noun = budgets[budget]
        try:
            if not limiter.allow():
                plural = "" if limiter.per_minute == 1 else "s"
                reply = Reply(True, f"{REFUSED} the server takes {limiter.per_minute} {noun}{plural} "
                                    f"a minute in all, and that many came in the last minute. "
                                    f"Try again shortly.", "rate_limited")
            else:
                try:
                    reply = await work()
                except Exception as e:  # noqa: BLE001 - the class is all that is kept
                    reply = Reply(True, f"The connector failed on this call "
                                        f"({type(e).__name__}).", "error")
            outcome = reply.outcome
            return CallToolResult(content=[TextContent(type="text", text=reply.text)],
                                  is_error=reply.is_error)
        finally:
            LOG.info("tool=%s outcome=%s duration_ms=%d", name, outcome,
                     round((time.monotonic() - started) * 1000))

    @server.tool(name="housing_input_contract", description=_CONTRACT, annotations=ANNOTATIONS)
    async def housing_input_contract(
        section: Annotated[Optional[str], Field(
            description="one block's full schema, e.g. 'house'; omit for the compact "
                        "contract of every key")] = None,
    ) -> CallToolResult:
        async def work() -> Reply:
            if section is not None:
                is_error, text = contract_section(section)
                return Reply(is_error, text, "refused" if is_error else "ok")
            head = "\n\n".join([answer_flow_lead(),
                                answer_flow_section("Before calling housing_compare",
                                                    settings.limits),
                                notice_text(settings)])
            return Reply(False, f"{head}\n\n{compact_contract()}", "ok")
        return await guarded("housing_input_contract", work, "lookup")

    @server.tool(name="housing_compare",
                 description=(f"{_COMPARE} One call takes at most "
                              f"{caps_text(settings.limits)}.\n\n{answer_flow_lead()}\n\n"
                              f"{notice_text(settings)}"),
                 annotations=ANNOTATIONS)
    async def housing_compare(
        config: Annotated[Dict[str, Any], Field(
            description="the scenario: the mapping a hde YAML config parses to")],
        sweep: Annotated[Optional[List[str] | str], Field(
            description="one or more sweeps, KEY=v1,v2,... or KEY=start:stop:n")] = None,
        break_even: Annotated[Optional[List[str] | str], Field(
            description="one or more thresholds, KEY or KEY=lo:hi")] = None,
        crash_panel: Annotated[Optional[str], Field(
            description="drop=d1,...;year=y1,...;recovery=r1,...[;jump=j]")] = None,
        read_back: Annotated[Literal["short", "full"], Field(
            description="which read-back block heads the result")] = "full",
        document: Annotated[Literal["short", "full"], Field(
            description="'full' returns the whole result document, assumptions and the "
                        "per-year series included")] = "short",
    ) -> CallToolResult:
        async def work() -> Reply:
            return await gate.compare(config, sweep=sweep, break_even=break_even,
                                      crash_panel=crash_panel, read_back=read_back,
                                      document=document)
        return await guarded("housing_compare", work, "compare")

    @server.tool(name="housing_source", description=_SOURCE, annotations=ANNOTATIONS)
    async def housing_source(
        key: Annotated[str, Field(description="the anchor's name, e.g. "
                                              "rent.investment_return_rate")],
    ) -> CallToolResult:
        async def work() -> Reply:
            records = anchors_to_dict()
            if key in records:
                return Reply(False, json.dumps(records[key], indent=2, ensure_ascii=False),
                             "ok")
            close = difflib.get_close_matches(key, list(records), n=5, cutoff=0.6)
            hint = f" Close names: {', '.join(close)}." if close else ""
            return Reply(True, f"No anchor is named {key!r}.{hint} With document=\"full\", "
                               f"a run's assumptions block names every anchor it applied.",
                         "refused")
        return await guarded("housing_source", work, "lookup")

    return server


def build_app(settings: Settings) -> Any:
    """The ASGI app: stateless streamable HTTP at /mcp, JSON responses, the
    request body capped, the Host and Origin headers checked against the
    environment's lists (localhost only by default)."""
    server = build_server(settings)
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=list(settings.allowed_hosts),
                                         allowed_origins=list(settings.allowed_origins))
    inner = server.streamable_http_app(stateless_http=True, json_response=True,
                                       max_request_body_size=settings.max_body_bytes,
                                       transport_security=security, host=settings.host)
    return _Endpoint(inner)


class _Endpoint:
    """The ASGI app around the SDK's.

    GET on the endpoint is 405: stateless JSON mode never sends from server
    to client outside a POST's response, the streamable-HTTP transport lets a
    server without that stream answer GET with 405, and the SDK would
    otherwise hold an event stream open for each GET.

    A POST whose client disconnects is cancelled: once the body is read, this
    layer alone listens for the disconnect, and on it cancels the request,
    which reaches the tool call and stops its worker (`Gate._run`). The SDK
    does not do this itself: its handler would run on to the run limit."""

    def __init__(self, app: Any, path: str = "/mcp"):
        self.app = app
        self.path = path

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") == self.path:
            if scope["method"] == "GET":
                await send({"type": "http.response.start", "status": 405,
                            "headers": [(b"allow", b"POST"),
                                        (b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"Method Not Allowed"})
                return
            if scope["method"] == "POST":
                await self._cancel_on_disconnect(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def _cancel_on_disconnect(self, scope: Dict[str, Any], receive: Any,
                                    send: Any) -> None:
        body_read = asyncio.Event()
        gone = asyncio.Event()

        async def inner_receive() -> Dict[str, Any]:
            if body_read.is_set():
                # Past the body, only the watcher reads the connection.
                await gone.wait()
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.disconnect":
                gone.set()
            elif not message.get("more_body", False):
                body_read.set()
            return message

        request = asyncio.ensure_future(self.app(scope, inner_receive, send))

        async def watch() -> None:
            await body_read.wait()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    gone.set()
                    request.cancel()
                    return

        watcher = asyncio.ensure_future(watch())
        try:
            await request
        except asyncio.CancelledError:
            if not gone.is_set():
                raise
        finally:
            watcher.cancel()


def __getattr__(name: str) -> Any:
    # `hde.connector:app`, built from the environment when a server asks for
    # it. The log filter goes on the root logger here too, which covers the
    # SDK's records; a server that gives its own loggers their own handlers
    # (uvicorn's default config does) keeps those, access log included.
    if name == "app":
        configure_logging()
        return build_app(Settings.from_env())
    raise AttributeError(name)


# --- logging -------------------------------------------------------------------------

class _OwnRecordsOnly(logging.Filter):
    """Passes this server's own lines; withholds every other library's record,
    whose message or traceback may quote the request (the SDK logs a refused
    Host header, uvicorn a request line). A record at WARNING or above is
    replaced by its level and logger name, so a problem is still visible."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.exc_info, record.exc_text, record.stack_info = None, None, None
        if record.name == LOG.name:
            return True
        if record.levelno < logging.WARNING:
            return False
        record.msg = "%s record from %s withheld (it may quote a request)"
        record.args = (record.levelname, record.name)
        return True


def configure_logging(stream: Any = None) -> logging.Handler:
    """Route every log record through one handler that lets only the server's
    own lines out. Returns the handler."""
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.addFilter(_OwnRecordsOnly())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    # Off, then on: a second call re-routes warnings rather than finding the
    # first call's routing in place and doing nothing.
    logging.captureWarnings(False)
    logging.captureWarnings(True)
    return handler


def _log_unhandled(kind: type) -> None:
    LOG.error("unhandled %s", kind.__name__)


def main() -> None:
    """`hde-connector`: serve on HDE_CONNECTOR_HOST:HDE_CONNECTOR_PORT
    (127.0.0.1:8000 by default)."""
    import uvicorn

    settings = Settings.from_env()
    configure_logging()
    sys.excepthook = lambda kind, value, tb: _log_unhandled(kind)
    threading.excepthook = lambda args: _log_unhandled(args.exc_type)
    app = build_app(settings)
    LOG.info("serving on %s:%d", settings.host, settings.port)
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None,
                access_log=False, server_header=False)
