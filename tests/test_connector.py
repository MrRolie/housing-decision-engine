"""The connector (`hde.connector`): the engine as a remote MCP server for a
person with no shell. Three read-only tools rendering from `hde.run`, a
not-advice line heading every response, and the hosted guards (rate, time,
concurrency, body size, Host header) that bind a public endpoint.

Literals, not module constants, carry every limit and the not-advice text: a
test that reads the value it checks cannot see the value move."""

import asyncio
import datetime
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx2
import pytest
import uvicorn
import yaml
from mcp import Client

from hde import connector
from hde.input_schema import input_schema
from hde.run import dumps, run_document, run_pipeline
from hde.serialization import anchors_to_dict

REPO = Path(__file__).resolve().parent.parent
FTB = "examples/first_time_buyer_montreal.yaml"
NOT_ADVICE = ("This tool compares housing costs under the numbers given; "
              "it does not give financial advice.")
ANNOTATIONS = {"read_only_hint": True, "destructive_hint": False, "idempotent_hint": True,
               "open_world_hint": False}


def _raw(rel=FTB):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _settings(**kw):
    return connector.Settings.from_env({}).replace(**kw)


def _call(server, name, args):
    async def go():
        async with Client(server) as client:
            return await client.call_tool(name, args)
    return asyncio.run(go())


def _text(result):
    assert len(result.content) == 1
    return result.content[0].text


# --- the tool listing ----------------------------------------------------------------

def _tools(server):
    async def go():
        async with Client(server) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    return asyncio.run(go())


def test_three_tools_each_with_the_four_annotations():
    async def go():
        async with Client(connector.build_server(_settings())) as client:
            return (await client.list_tools()).tools
    tools = asyncio.run(go())
    assert sorted(t.name for t in tools) == ["housing_compare", "housing_input_contract",
                                             "housing_source"]
    for tool in tools:
        ann = tool.annotations
        assert ann is not None, tool.name
        assert {k: getattr(ann, k) for k in ANNOTATIONS} == ANNOTATIONS, tool.name


def test_the_instructions_are_the_answer_flow():
    from hde.connector_work import caps_text
    settings = _settings()
    server = connector.build_server(settings)
    flow = (REPO / "src" / "hde" / "answer_flow.md").read_text(encoding="utf-8")
    assert server.instructions == flow.replace("{caps}", caps_text(settings.limits))


def test_the_caps_are_stated_before_a_call_from_the_settings():
    """The compare description states the caps this server runs with: none
    is a literal. The answer flow, so the instructions and the contract's
    intake head, no longer repeats them (2026-12-07: flow text the engine
    enforces by refusal goes first; an over-cap call is refused naming the
    cap, and the countable ones say to split it)."""
    settings = _settings().replace_limits(num_sims=1234, years=17, sweep_points=7,
                                          break_evens=2, crash_cells=5)
    server = connector.build_server(settings)

    async def go():
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            contract = await client.call_tool("housing_input_contract", {})
            return tools["housing_compare"].description, contract.content[0].text
    desc, contract = asyncio.run(go())
    head = contract[:contract.index("condo and house:")]
    for said in ("1,234 Monte Carlo paths", "17 years", "7 sweep points",
                 "2 break-even keys", "5 crash cells"):
        assert said in desc, said
    assert "Monte Carlo paths" not in server.instructions
    assert "Monte Carlo paths" not in head


def test_the_compare_description_carries_the_intake_gate_and_the_notice():
    async def go():
        async with Client(connector.build_server(_settings())) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    tools = asyncio.run(go())
    desc = tools["housing_compare"].description
    assert "ONE message" in desc and "never invent" in desc
    assert "no name, address, email or account number" in desc
    assert "keeps no copy" in desc


def test_the_compare_description_names_the_response_order():
    """The response opens with the not-advice line and the answer flow's lead
    paragraph, then the read-back, then the document: the description says so."""
    async def go():
        async with Client(connector.build_server(_settings())) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    desc = asyncio.run(go())["housing_compare"].description
    order = [desc.index(p) for p in ("not-advice line", "lead paragraph", "read-back block",
                                     "result document")]
    assert order == sorted(order)


def test_the_notice_pointer_comes_from_the_environment_and_is_silent_unset():
    unset = connector.Settings.from_env({})
    assert unset.notice == ""
    assert connector.notice_text(unset).count("\n") == 0
    with_notice = connector.Settings.from_env({"HDE_CONNECTOR_NOTICE": "Hosted at X; see Y."})
    assert connector.notice_text(with_notice).endswith("Hosted at X; see Y.")


# --- the not-advice line heads every response ----------------------------------------

def test_the_not_advice_line_heads_a_comparison():
    result = _call(connector.build_server(_settings()), "housing_compare",
                   {"config": _raw()})
    assert result.is_error is False
    assert _text(result).startswith(NOT_ADVICE + "\n")


@pytest.mark.parametrize("name,args", [
    ("housing_compare", {"config": {"years": 10, "rent": {"monthly_rent": 2000,
                                                          "monthly_rnet": 1}}}),
    ("housing_compare", {"config": {"years": 10, "market_scenario": {"path": "x"}}}),
    ("housing_compare", {"config": "not a mapping"}),
    ("housing_source", {"key": "no.such.anchor"}),
    ("no_such_tool", {}),
], ids=["engine-refusal", "path-refusal", "argument-validation", "unknown-anchor",
        "unknown-tool"])
def test_the_not_advice_line_heads_a_refusal(name, args):
    result = _call(connector.build_server(_settings()), name, args)
    assert result.is_error is True
    assert _text(result).startswith(NOT_ADVICE + "\n")


def test_the_not_advice_line_heads_the_contract_and_a_source():
    server = connector.build_server(_settings())
    assert _text(_call(server, "housing_input_contract", {})).startswith(NOT_ADVICE + "\n")
    assert _text(_call(server, "housing_source", {"key": "rent.investment_return_rate"})
                 ).startswith(NOT_ADVICE + "\n")


def test_an_engine_refusal_is_the_engines_exact_message():
    result = _call(connector.build_server(_settings()), "housing_compare",
                   {"config": {"years": 10, "rent": {"monthly_rent": 2000, "monthly_rnet": 1}}})
    assert _text(result) == (NOT_ADVICE + "\n\n" + "Configuration error: unknown key "
                             "'rent.monthly_rnet' — did you mean 'monthly_rent'?")


# --- one core ------------------------------------------------------------------------

def test_the_default_result_carries_the_full_read_back():
    """The defaults applied, with their sources, arrive in the first call."""
    result = _call(connector.build_server(_settings()), "housing_compare", {"config": _raw()})
    run = run_pipeline(_raw(), today=datetime.date.today())
    assert "\n".join(run.read_back) in _text(result)
    assert any(l.startswith("defaults applied: ") for l in run.read_back)


def test_the_compare_description_names_the_drop_list():
    from hde.connector_work import DROP
    tools = _tools(connector.build_server(_settings()))
    described = tools["housing_compare"].description
    assert all(f'"{key}"' in described for key in DROP)


def test_an_unknown_anchor_says_where_the_applied_ones_are_named():
    """A run names its anchors in the full document's assumptions block, not in
    the default document, which leaves that block out."""
    result = _call(connector.build_server(_settings()), "housing_source", {"key": "nope"})
    assert result.is_error
    assert 'document="full"' in _text(result)


def test_the_compare_document_is_run_document(monkeypatch):
    """document="full" is run_document's document byte for byte; the default
    is its short cut."""
    from hde.connector_work import short_document
    today = datetime.date.today()
    args = {"config": _raw(), "sweep": ["years=5,10"], "break_even": ["rent.monthly_rent"]}
    expected = run_document(_raw(), today=today, sweeps=["years=5,10"],
                            break_evens=["rent.monthly_rent"])
    for document, want in (("full", expected), ("short", short_document(expected))):
        result = _call(connector.build_server(_settings()), "housing_compare",
                       {**args, "document": document})
        assert result.is_error is False
        text = _text(result)
        assert text[text.index("\n{\n") + 1:] == dumps(want)


def test_what_the_client_receives_is_text_only():
    """The SDK emits structured content only for a typed return; the tools
    return text, so the not-advice line and the read-back are in everything
    the client receives."""
    result = _call(connector.build_server(_settings()), "housing_compare", {"config": _raw()})
    assert result.structured_content is None
    text = _text(result)
    assert text.startswith(NOT_ADVICE)
    assert "READ-BACK — carry these lines into any answer, verbatim:" in text


def test_a_single_sweep_string_is_one_sweep():
    result = _call(connector.build_server(_settings()), "housing_compare",
                   {"config": _raw(), "sweep": "years=5,10"})
    assert result.is_error is False
    text = _text(result)
    assert len(json.loads(text[text.index("\n{\n") + 1:])["sweeps"]) == 1


RESULT_BUDGET = 30_000  # the target for one tool result, in bytes as the client receives it
# The largest result Claude Code was measured delivering whole (49.5 KB; one of
# 50.8 KB was cut to a 2 KB preview). Heavy calls at the caps pass the target and
# are held to this instead; the caps do not bound list lengths, and a config with
# 60 recurring costs measured past it (2026-12-05).
CLIENT_CEILING = 49_500


@pytest.mark.parametrize("example", sorted(p.name for p in (REPO / "examples").glob("*.yaml")))
def test_a_comparison_of_any_example_fits_the_result_budget(example):
    result = _call(connector.build_server(_settings()), "housing_compare",
                   {"config": _raw(f"examples/{example}")})
    assert len(_text(result).encode("utf-8")) < RESULT_BUDGET


def test_a_heavy_call_at_the_caps_is_delivered_whole():
    """At the default caps, a financed option with uncertainty on, three
    sweeps, three break-evens crossed with them and a crash cell: over the
    per-result target (about 43 KB, 2026-12-05), under the measured ceiling."""
    sys.path.insert(0, str(REPO / "tests"))
    from test_connector_work import HEAVY_ARGS, heavy_config
    args = {"config": heavy_config(), "sweep": HEAVY_ARGS["sweeps"],
            "break_even": HEAVY_ARGS["break_evens"], "crash_panel": HEAVY_ARGS["crash_panel"]}
    result = _call(connector.build_server(_settings()), "housing_compare", args)
    assert result.is_error is False
    assert len(_text(result).encode("utf-8")) < CLIENT_CEILING
    full = _call(connector.build_server(_settings()), "housing_compare",
                 {**args, "document": "full"})
    assert len(_text(full).encode("utf-8")) > CLIENT_CEILING  # the whole document, on request


def _file_blocks():
    """The engine's sections that hold a `path` key read a file: refused here."""
    from hde import config as engine_config
    return {sec for sec, keys in engine_config._SECTION_KEYS.items() if "path" in keys}


def _accepted_keys():
    """Every key the connector accepts, from the sets the engine validates
    against (not from the schema the compact is built from): the sections'
    keys and the top level's, less the blocks that read a file."""
    from hde import config as engine_config
    out = []
    for section, keys in engine_config._SECTION_KEYS.items():
        if section in _file_blocks():
            continue
        out += [(section, key) for key in keys]
    out += [("top_level", key) for key in engine_config._TOP_LEVEL_KEYS
            if key not in engine_config._SECTION_KEYS]
    return out


def _blocks(text):
    """The compact's entry lines under each heading line."""
    blocks, current = {}, None
    for line in text.splitlines():
        if line.startswith("- ") and current is not None:
            blocks[current].append(line)
        elif line.endswith(":") and not line.startswith("- "):
            current = line[:-1]
            blocks[current] = []
        else:
            current = None
    return blocks


def test_the_compact_contract_fits_a_tool_result_budget():
    """A client may keep only part of a large tool result (Claude Code showed a
    2 KB preview of the 50 KB schema): the default contract stays inside the
    per-result target as the client receives it. (The 20 KB aim gave way to
    each note's unit sentence: about 21 KB, 2026-12-05.)"""
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    assert len(text.encode("utf-8")) < RESULT_BUDGET


def test_the_compact_contract_lists_every_accepted_key_once():
    blocks = _blocks(_text(_call(connector.build_server(_settings()),
                                 "housing_input_contract", {})))
    for section, key in _accepted_keys():
        heading = "top level" if section == "top_level" else section
        homes = [heading] + (["condo and house"] if section in ("condo", "house") else [])
        entries = [l for h in homes for l in blocks.get(h, []) if l.startswith(f"- {key}:")]
        assert len(entries) == 1, (section, key)


def _quote(line):
    """An entry's quoted part: after `- key: requirement. `, before ` Fields: `."""
    rest = line.split(". ", 1)[1] if ". " in line else ""
    return "" if rest.startswith("Fields: ") else rest.split(" Fields: ")[0]


def _is_whole_sentences(quote, note):
    """`quote` is a run of the note's own sentences, each whole, in order: every
    piece starts where a sentence of the note starts and ends where one ends."""
    starts = {0} | {i + 2 for i in range(len(note) - 1) if note[i] in ".!?" and note[i + 1] == " "}
    ends = {len(note)} | {i + 1 for i in range(len(note) - 1) if note[i] in ".!?" and note[i + 1] == " "}
    while quote:
        for j in range(len(quote), 0, -1):
            piece = quote[:j]
            at = [i for i in starts if note.startswith(piece, i) and i + j in ends]
            if at and (j == len(quote) or quote[j] == " "):
                quote = quote[j:].lstrip(" ")
                break
        else:
            return False
    return True


def _entries_with_notes(text, schema):
    """Each compact entry with the schema note it quotes; an entry listed once
    for condo and house is held to both blocks' notes."""
    for heading, lines in _blocks(text).items():
        sections = {"top level": ["top_level"],
                    "condo and house": ["condo", "house"]}.get(heading, [heading])
        for line in lines:
            key = line[2:line.index(":")]
            for section in sections:
                yield line, schema[section][key]["note"]


def test_every_entry_quotes_its_note_verbatim_and_keeps_every_default():
    """One home for defaults, units and accepted values: the schema's note.
    An entry quotes whole sentences of it, and none that states a default
    (by that word, or as what an omitted or absent key means) is dropped."""
    import re
    schema = input_schema()
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    seen = 0
    for line, note in _entries_with_notes(text, schema):
        quote = _quote(line)
        assert _is_whole_sentences(quote, note), line
        for said in ("default", r"\bomit(ted)?\b", r"\babsent\b"):  # how a note states one
            assert (len(re.findall(said, quote, re.I))
                    == len(re.findall(said, note, re.I))), (said, line)
        seen += 1
    assert seen > 60


def test_an_entry_keeps_its_notes_unit_sentence():
    """A note that opens by stating a unit keeps that sentence beside its
    defaults: mortgage_renewal_years is a length in years, not the amortization."""
    import re
    unit = re.compile(r"\$|%|\bdecimal|\bfraction|\byears?\b|\bmonths?\b|DOLLARS|\bannual\b"
                      r"|\bvol\b|\bpaths\b", re.I)
    schema = input_schema()
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    seen = 0
    for line, note in _entries_with_notes(text, schema):
        first = re.split(r"(?<=[.!?])\s+(?=[A-Z`'\"(])", note)[0]
        if unit.search(first):
            assert _quote(line).startswith(first), line
            seen += 1
    assert seen > 30
    renewal = next(l for l in text.splitlines() if l.startswith("- mortgage_renewal_years:"))
    assert "the RATE contract's length in years" in renewal


def test_the_compact_moves_with_the_schema():
    """Built from a changed schema, the compact states the change: nothing
    about a default, unit or accepted value is written anywhere else."""
    import copy
    from hde import connector_work as work
    schema = copy.deepcopy(input_schema())
    econ = schema["economic"]["inflation_rate"]
    econ["note"] = econ["note"].replace("DEFAULT in real mode 0.021", "DEFAULT in real mode 0.023")
    income = schema["income"]["income_growth_rate"]
    income["note"] = income["note"].replace("DEFAULT 0.01 real", "DEFAULT 0.01")
    province = schema["top_level"]["province"]
    province["note"] = province["note"].replace("QC | ON | other", "QC | ON | BC | other")
    before, after = work.compact_contract(), work.compact_contract(schema)
    assert "DEFAULT in real mode 0.023" in after and "0.023" not in before
    line = next(l for l in after.splitlines() if l.startswith("- income_growth_rate:"))
    assert "DEFAULT 0.01 real" not in line and "DEFAULT 0.01" in line
    assert "QC | ON | BC | other" in after and "BC" not in before


@pytest.mark.parametrize("parent,fields", [
    ("price_shock", "_PRICE_SHOCK_KEYS"), ("renter_capital", "_RENTER_CAPITAL_KEYS"),
    ("fhsa", "_FHSA_KEYS"), ("events", "_EVENT_KEYS"),
    ("other_recurring_costs", "_RECURRING_COST_KEYS"),
    ("pay_drop_events", "_PAY_DROP_EVENT_KEYS"), ("maintenance_curve", "_MAINTENANCE_CURVE_KEYS"),
])
def test_a_nested_keys_line_names_every_field_the_engine_accepts(parent, fields):
    """One level down, the keys come from the sets the engine validates
    against, not from the notes (which elide some with '...')."""
    import re
    from hde import config as engine_config
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    entries = [l for l in text.splitlines() if l.startswith(f"- {parent}:")]
    assert entries
    for line in entries:
        for field in getattr(engine_config, fields):
            assert re.search(rf"\b{field}\b", line), (parent, field, line)


def test_the_path_keys_are_named_once_as_refused():
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    lines = text.splitlines()
    assert not any(l.startswith(("- path:", "- geography:")) for l in lines)
    refused = [l for l in lines if "read local files" in l]
    assert len(refused) == 1
    for block in _file_blocks():
        assert block in refused[0]
    assert all(block not in _blocks(text) for block in _file_blocks())


def test_a_compact_entry_carries_requirement_and_the_notes_words():
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    lines = text.splitlines()
    assert any(l.startswith("- monthly_rent: required. $/month; 0 for a household living "
                            "with family") for l in lines)
    assert any(l.startswith("- selling_cost_rate: optional. ") and "DEFAULT 0.05" in l
               for l in lines)


def test_the_compact_contract_says_how_to_ask_for_a_section():
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract", {}))
    hint = [l for l in text.splitlines() if "section=" in l]
    assert len(hint) == 1
    for section in input_schema():
        assert section in hint[0]
    head = text[:text.index("condo and house:")]
    assert "ONE message" in head and "never invent" in head
    assert "no name, address, email or account number" in head


@pytest.mark.parametrize("section", list(input_schema()))
def test_a_section_is_print_schemas_section(section):
    """The block as --print-schema prints it; a block that reads a file adds
    one line saying its path is refused here."""
    text = _text(_call(connector.build_server(_settings()), "housing_input_contract",
                       {"section": section}))
    start = text.index("\n{\n") + 1
    end = text.index("\n}", start) + 2
    expected = json.dumps({section: input_schema()[section]}, indent=2)
    assert text[start:end] == expected
    after = text[end:].strip("\n")
    if section in _file_blocks():
        assert len(after.splitlines()) == 1 and "path" in after and "refused" in after
    else:
        assert after == ""


def test_an_unknown_section_names_the_sections():
    result = _call(connector.build_server(_settings()), "housing_input_contract",
                   {"section": "garage"})
    assert result.is_error is True
    assert "condo" in _text(result) and "top_level" in _text(result)


def test_a_source_is_the_print_anchors_record():
    text = _text(_call(connector.build_server(_settings()), "housing_source",
                       {"key": "rent.investment_return_rate"}))
    record = text[text.index("\n{\n") + 1:]
    assert json.loads(record) == anchors_to_dict()["rent.investment_return_rate"]


def test_an_unknown_source_names_close_matches():
    result = _call(connector.build_server(_settings()), "housing_source",
                   {"key": "rent.investment_return"})
    assert result.is_error is True
    assert "rent.investment_return_rate" in _text(result)


# --- settings ------------------------------------------------------------------------

def test_the_defaults():
    s = connector.Settings.from_env({})
    assert (s.host, s.port) == ("127.0.0.1", 8000)
    assert s.timeout_seconds == 30
    assert s.queue_seconds == 30
    assert s.max_concurrent == 2
    assert s.calls_per_minute == 60
    assert s.cheap_calls_per_minute == 60
    assert s.max_body_bytes == 65536
    assert s.allowed_hosts == ("127.0.0.1:*", "localhost:*", "[::1]:*")
    assert (s.limits.num_sims, s.limits.years, s.limits.sweep_points,
            s.limits.break_evens, s.limits.crash_cells) == (10000, 40, 3, 5, 1)


def test_every_setting_comes_from_the_environment():
    s = connector.Settings.from_env({
        "HDE_CONNECTOR_HOST": "0.0.0.0", "HDE_CONNECTOR_PORT": "9000",
        "HDE_CONNECTOR_TIMEOUT_SECONDS": "5", "HDE_CONNECTOR_MAX_CONCURRENT": "3",
        "HDE_CONNECTOR_QUEUE_SECONDS": "7", "HDE_CONNECTOR_CHEAP_CALLS_PER_MINUTE": "11",
        "HDE_CONNECTOR_CALLS_PER_MINUTE": "10", "HDE_CONNECTOR_MAX_BODY_BYTES": "1000",
        "HDE_CONNECTOR_ALLOWED_HOSTS": "a.example, b.example:*",
        "HDE_CONNECTOR_ALLOWED_ORIGINS": "https://a.example",
        "HDE_CONNECTOR_MAX_SIMS": "100", "HDE_CONNECTOR_MAX_YEARS": "20",
        "HDE_CONNECTOR_MAX_SWEEP_POINTS": "5", "HDE_CONNECTOR_MAX_BREAK_EVENS": "1",
        "HDE_CONNECTOR_MAX_CRASH_CELLS": "4", "HDE_CONNECTOR_MAX_BREAK_EVEN_SOLVES": "9"})
    assert (s.host, s.port, s.timeout_seconds, s.max_concurrent, s.calls_per_minute,
            s.max_body_bytes, s.queue_seconds, s.cheap_calls_per_minute
            ) == ("0.0.0.0", 9000, 5, 3, 10, 1000, 7, 11)
    assert s.allowed_hosts == ("a.example", "b.example:*")
    assert s.allowed_origins == ("https://a.example",)
    assert (s.limits.num_sims, s.limits.years, s.limits.sweep_points,
            s.limits.break_evens, s.limits.crash_cells, s.limits.break_even_solves
            ) == (100, 20, 5, 1, 4, 9)


def test_a_bad_setting_names_its_variable():
    with pytest.raises(ValueError, match="HDE_CONNECTOR_PORT"):
        connector.Settings.from_env({"HDE_CONNECTOR_PORT": "eighty"})


def test_a_cap_from_the_environment_reaches_the_run():
    raw = _raw()
    raw["years"] = 21
    result = _call(connector.build_server(_settings().replace_limits(years=20)),
                   "housing_compare", {"config": raw})
    assert result.is_error is True and "20" in _text(result)


# --- rate, concurrency, time ---------------------------------------------------------

class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_rate_limit_is_global_and_refused_with_the_line():
    clock = _Clock()
    server = connector.build_server(_settings(cheap_calls_per_minute=3), clock=clock)

    async def go():
        async with Client(server) as client:
            out = []
            for _ in range(4):
                out.append(await client.call_tool("housing_source",
                                                  {"key": "rent.investment_return_rate"}))
            clock.now += 60.5
            out.append(await client.call_tool("housing_source",
                                              {"key": "rent.investment_return_rate"}))
            return out
    results = asyncio.run(go())
    assert [r.is_error for r in results] == [False, False, False, True, False]
    assert _text(results[3]).startswith(NOT_ADVICE + "\n")
    assert "3 lookups a minute" in _text(results[3])


def test_cheap_calls_cannot_lock_out_a_comparison():
    """The contract and source lookups have their own budget: spending all of
    it leaves housing_compare's untouched, and the reverse."""
    clock = _Clock()
    server = connector.build_server(_settings(), clock=clock)

    async def go():
        async with Client(server) as client:
            cheap = [await client.call_tool("housing_source",
                                            {"key": "rent.investment_return_rate"})
                     for _ in range(61)]
            cheap.append(await client.call_tool("housing_input_contract", {}))
            compare = await client.call_tool("housing_compare", {"config": _raw()})
            return cheap, compare
    cheap, compare = asyncio.run(go())
    assert [r.is_error for r in cheap] == [False] * 60 + [True, True]
    assert compare.is_error is False


def test_the_comparison_budget_is_its_own():
    clock = _Clock()
    server = connector.build_server(_settings(calls_per_minute=1), clock=clock)

    async def go():
        async with Client(server) as client:
            first = await client.call_tool("housing_compare", {"config": _raw()})
            second = await client.call_tool("housing_compare", {"config": _raw()})
            source = await client.call_tool("housing_source",
                                            {"key": "rent.investment_return_rate"})
            return first, second, source
    first, second, source = asyncio.run(go())
    assert (first.is_error, second.is_error, source.is_error) == (False, True, False)
    assert "1 comparison a minute" in _text(second)


def test_the_rate_window_is_a_full_minute():
    clock = _Clock()
    limiter = connector.RateLimit(2, clock=clock)
    assert limiter.allow() and limiter.allow()
    clock.now += 59.9
    assert not limiter.allow()
    clock.now += 0.2
    assert limiter.allow()


def test_the_default_rate_limit_is_sixty_a_minute():
    limiter = connector.RateLimit(60, clock=_Clock())
    assert all(limiter.allow() for _ in range(60))
    assert not limiter.allow()


def _worker_children():
    """The worker processes this test process has running now: pid -> argv."""
    me = os.getpid()
    found = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            cmd = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        ppid = int(stat.rsplit(")", 1)[1].split()[1])
        if ppid == me and b"hde.connector_work" in cmd:
            found[int(entry.name)] = cmd
    return found


def _roomy(**kw):
    """Settings whose caps admit the heavy config: these tests are about
    stopping a run, not about the caps, which refuse it by default."""
    return _settings(**kw).replace_limits(num_sims=20000, sweep_points=25)


def _heavy_config():
    """Inside every cap and far past any test's limit: the mortgage example
    has uncertainty on, so each of the 25 sweep points prices the full Monte
    Carlo at 20,000 paths over 40 years (about a minute in process)."""
    raw = _raw("examples/mortgage_house_vs_rent.yaml")
    raw["years"] = 40
    raw.setdefault("simulation", {})["num_sims"] = 20000
    return raw, ["house.value_growth_rate=0:0.04:25"]


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="reads /proc to see the worker")
@pytest.mark.serial
def test_a_run_past_the_time_limit_is_stopped_and_refused():
    raw, sweeps = _heavy_config()
    server = connector.build_server(_roomy(timeout_seconds=1.5))
    seen = {}

    async def go():
        async def watch():
            while True:
                seen.update(_worker_children())
                await asyncio.sleep(0.05)
        watcher = asyncio.create_task(watch())
        try:
            t0 = time.monotonic()
            async with Client(server) as client:
                result = await client.call_tool("housing_compare",
                                                {"config": raw, "sweep": sweeps})
            return result, time.monotonic() - t0
        finally:
            watcher.cancel()
    result, elapsed = asyncio.run(go())
    assert result.is_error is True
    text = _text(result)
    assert text.startswith(NOT_ADVICE + "\n")
    assert "1.5 s run limit" in text and "stopped" in text
    assert elapsed < 5
    assert seen, "no worker process was ever seen running"
    for pid in seen:
        assert not Path(f"/proc/{pid}").exists(), f"worker {pid} still exists"


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="reads /proc to see the worker")
def test_a_cancelled_call_stops_its_worker():
    raw, sweeps = _heavy_config()
    settings = _roomy(timeout_seconds=30)
    gate = connector.Gate(settings)
    seen = {}

    async def go():
        task = asyncio.create_task(gate.compare(raw, sweep=sweeps, break_even=None,
                                                crash_panel=None, read_back="short"))
        for _ in range(100):
            await asyncio.sleep(0.05)
            seen.update(_worker_children())
            if seen:
                break
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return gate.running
    running = asyncio.run(go())
    assert seen
    assert running == 0
    for pid in seen:
        assert not Path(f"/proc/{pid}").exists(), f"worker {pid} still exists"


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="reads /proc to see the worker")
def test_at_most_the_concurrent_cap_of_runs_at_once():
    settings = _settings(max_concurrent=2, timeout_seconds=30)
    gate = connector.Gate(settings)
    raw = _raw()
    peak = 0

    async def go():
        nonlocal peak
        tasks = [asyncio.create_task(gate.compare(raw, sweep=["years=5,10,15"],
                                                  break_even=None, crash_panel=None,
                                                  read_back="short")) for _ in range(5)]
        while not all(t.done() for t in tasks):
            peak = max(peak, len(_worker_children()))
            await asyncio.sleep(0.02)
        return [t.result() for t in tasks]
    results = asyncio.run(go())
    assert all(not r.is_error for r in results)
    assert 1 <= peak <= 2


def test_a_call_that_waits_past_the_queue_limit_is_refused_as_busy():
    """The wait for a slot has its own limit, and its refusal names its cause:
    the server is busy. It never claims the run overran."""
    settings = _roomy(max_concurrent=1, queue_seconds=0.5, timeout_seconds=30)
    gate = connector.Gate(settings)
    raw, sweeps = _heavy_config()

    async def go():
        first = asyncio.create_task(gate.compare(raw, sweep=sweeps, break_even=None,
                                                 crash_panel=None, read_back="short"))
        await asyncio.sleep(0.2)
        second = await gate.compare(_raw(), sweep=None, break_even=None, crash_panel=None,
                                    read_back="short")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        return second
    reply = asyncio.run(go())
    assert reply.is_error and reply.outcome == "busy"
    assert "busy" in reply.text and "Try again shortly" in reply.text
    assert "0.5 s" in reply.text
    assert "runs 1 comparison at once" in reply.text
    assert "passed the" not in reply.text and "sweep points" not in reply.text


def test_a_run_that_overruns_is_refused_as_an_overrun():
    settings = _roomy(queue_seconds=30, timeout_seconds=1.5)
    raw, sweeps = _heavy_config()
    reply = asyncio.run(connector.Gate(settings).compare(
        raw, sweep=sweeps, break_even=None, crash_panel=None, read_back="short"))
    assert reply.is_error and reply.outcome == "timeout"
    assert "passed the 1.5 s run limit" in reply.text
    assert "fewer sweep points or fewer Monte Carlo paths" in reply.text
    assert "busy" not in reply.text


@pytest.mark.serial
def test_the_run_gets_the_full_run_limit_after_waiting(monkeypatch):
    """Two one-second runs through one slot: the second waits about a second,
    then runs its second inside a 1.6 s run limit. A shared budget would
    leave it about half a second and stop it."""
    monkeypatch.setattr(connector, "WORKER_ARGV", (
        sys.executable, "-c",
        "import sys, time; sys.stdin.read(); time.sleep(1.0); "
        "sys.stdout.write('{\"is_error\": false, \"outcome\": \"ok\", \"text\": \"x\"}')"))
    gate = connector.Gate(_settings(max_concurrent=1, queue_seconds=10, timeout_seconds=1.6))

    async def go():
        calls = [gate.compare(_raw(), sweep=None, break_even=None, crash_panel=None,
                              read_back="short") for _ in range(2)]
        return await asyncio.gather(*calls)
    replies = asyncio.run(go())
    assert [r.outcome for r in replies] == ["ok", "ok"]


def test_a_worker_that_dies_is_an_error_without_its_output(monkeypatch):
    sentinel = "SENTINEL-crash-4b2e"
    monkeypatch.setattr(connector, "WORKER_ARGV", (
        sys.executable, "-c",
        f"import sys; sys.stdin.read(); sys.stderr.write('{sentinel}'); "
        f"sys.stdout.write('{sentinel}'); sys.exit(3)"))
    gate = connector.Gate(_settings())
    reply = asyncio.run(gate.compare(_raw(), sweep=None, break_even=None,
                                     crash_panel=None, read_back="short"))
    assert reply.is_error and reply.outcome == "error"
    assert sentinel not in reply.text


# --- HTTP: body size and Host header -------------------------------------------------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server():
    started = []

    def start(settings):
        port = _free_port()
        app = connector.build_app(settings)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                               log_config=None, access_log=False))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.025)
        started.append((server, thread))
        return f"http://127.0.0.1:{port}/mcp"

    yield start
    for server, thread in started:
        server.should_exit = True
        thread.join(timeout=10)


def _rpc(name, args):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args}}


HEADERS = {"accept": "application/json, text/event-stream"}


def test_a_body_over_the_cap_is_refused(http_server):
    url = http_server(_settings())

    def body_of(size):
        bare = json.dumps(_rpc("housing_source", {"key": "rent.investment_return_rate"}))
        body = bare.replace('return_rate"', 'return_rate' + " " * (size - len(bare)) + '"')
        assert len(body.encode()) == size
        return body.encode()

    headers = {**HEADERS, "content-type": "application/json"}
    with httpx2.Client() as h:
        assert h.post(url, content=body_of(65536), headers=headers).status_code == 200
        assert h.post(url, content=body_of(65537), headers=headers).status_code == 413


def test_a_foreign_host_header_is_refused(http_server):
    url = http_server(_settings())
    body = _rpc("housing_source", {"key": "rent.investment_return_rate"})
    with httpx2.Client() as h:
        assert h.post(url, json=body, headers=HEADERS).status_code == 200
        foreign = h.post(url, json=body, headers={**HEADERS, "host": "evil.example"})
        assert foreign.status_code == 421


def test_the_allowed_hosts_come_from_the_environment(http_server):
    url = http_server(_settings(allowed_hosts=("hde.example",)))
    body = _rpc("housing_source", {"key": "rent.investment_return_rate"})
    with httpx2.Client() as h:
        assert h.post(url, json=body, headers={**HEADERS, "host": "hde.example"}).status_code == 200
        assert h.post(url, json=body, headers=HEADERS).status_code == 421


def test_get_on_the_endpoint_is_405(http_server):
    """Stateless JSON mode never needs a server-to-client stream, and the
    streamable-HTTP transport lets a server answer GET with 405 Method Not
    Allowed; the SDK would otherwise hold an event stream open per GET."""
    url = http_server(_settings())
    with httpx2.Client(timeout=5) as h:
        r = h.get(url, headers=HEADERS)
    assert r.status_code == 405
    assert "POST" in r.headers.get("allow", "")


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="reads /proc to see the worker")
def test_a_client_that_disconnects_stops_its_worker(http_server):
    """Over HTTP: the client gives up mid-run and closes the connection; the
    worker is stopped, not left to run out its limit."""
    url = http_server(_roomy(timeout_seconds=60))
    raw, sweeps = _heavy_config()
    body = _rpc("housing_compare", {"config": raw, "sweep": sweeps})
    seen = {}
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            seen.update(_worker_children())
            time.sleep(0.05)
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    with httpx2.Client(timeout=2.0) as h:
        with pytest.raises(httpx2.ReadTimeout):
            h.post(url, json=body, headers=HEADERS)
    stop.set()
    watcher.join()
    assert seen, "no worker process was ever seen running"
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and any(Path(f"/proc/{p}").exists() for p in seen):
        time.sleep(0.05)
    for pid in seen:
        assert not Path(f"/proc/{pid}").exists(), f"worker {pid} still runs after the disconnect"


def test_the_server_is_stateless(http_server):
    """No initialize, no session id: a bare tools/call is answered, and the
    response carries no session header."""
    url = http_server(_settings())
    with httpx2.Client() as h:
        r = h.post(url, json=_rpc("housing_source", {"key": "rent.investment_return_rate"}),
                   headers=HEADERS)
    assert r.status_code == 200
    assert "mcp-session-id" not in {k.lower() for k in r.headers}
    assert r.json()["result"]["content"][0]["text"].startswith(NOT_ADVICE)


def test_the_entry_point_is_registered():
    out = subprocess.run([sys.executable, "-c",
                          "from importlib.metadata import entry_points;"
                          "print([e.value for e in entry_points(group='console_scripts')"
                          " if e.name == 'hde-connector'])"],
                         capture_output=True, text=True, check=True)
    assert "hde.connector:main" in out.stdout
