"""The connector's work, without the MCP layer (`hde.connector_work`): the
hosted-safety refusals a stranger's config meets before any run, and the
response a comparison returns. Everything here runs inside the worker process
the server kills at its time limit, so none of it imports `mcp`.

The caps are written here as literals, never read from the module: a test that
imports the cap it checks stays green when the cap moves."""

import copy
import datetime
import json
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.run import RunRefused, run_document, run_pipeline
from hde.serialization import READ_BACK_HEADER

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
FTB = "examples/first_time_buyer_montreal.yaml"
MORTGAGE = "examples/mortgage_house_vs_rent.yaml"


def _raw(rel=MORTGAGE):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


def _dumps(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False)


def _document_of(text):
    """The --json document is the last block of a comparison's text: it starts
    at the first line that is exactly '{'."""
    return text[text.index("\n{\n") + 1:]


# --- no file reads -------------------------------------------------------------------

@pytest.mark.parametrize("where", [
    lambda raw: raw.setdefault("market_scenario", {}).update(path="prior.json"),
    lambda raw: raw.setdefault("renewal_rates", {}).update(path="rates.json"),
    lambda raw: raw.update(path="anything.yaml"),
    lambda raw: raw["house"].update(path="x"),
    lambda raw: raw["house"].setdefault("other_recurring_costs", []).append(
        {"name": "tax", "annual_amount": 1, "path": "x"}),
], ids=["market_scenario.path", "renewal_rates.path", "top-level", "nested-block",
        "nested-list-entry"])
def test_a_path_key_is_refused_before_the_run(where, monkeypatch):
    raw = _raw()
    where(raw)

    def no_run(*a, **k):
        raise AssertionError("the run started on a config carrying a path key")

    monkeypatch.setattr(work, "run_pipeline", no_run)
    monkeypatch.setattr(work, "load_config_dict", no_run)
    is_error, text = work.compare(raw, today=TODAY)
    assert is_error
    assert text.startswith("Refused by this connector:")
    assert "reads no files" in text


@pytest.mark.parametrize("rel", sorted(
    str(p.relative_to(REPO)) for p in (REPO / "examples").glob("*.yaml")
    if "path:" not in p.read_text(encoding="utf-8")))
def test_no_other_key_is_refused_as_a_path(rel):
    """Every shipped example without a file key passes the refusal: widening it
    to any key an example carries turns this red."""
    assert work.path_key_refusal(_raw(rel)) is None


def _every_schema_key():
    from hde.input_schema import input_schema
    for section, block in input_schema().items():
        for key in block:
            yield ("" if section == "top_level" else section), key


_NOT_PATH = [sk for sk in _every_schema_key() if sk[1] != "path"]


@pytest.mark.parametrize("section,key", _NOT_PATH,
                         ids=[f"{s or 'top_level'}.{k}" for s, k in _NOT_PATH])
def test_no_schema_key_but_path_is_refused_as_a_path(section, key):
    """Every key the input contract lists, at its own place and at the top
    level, passes the refusal: widening it to any key but 'path' turns red."""
    assert work.path_key_refusal({key: 1}) is None
    if section:
        assert work.path_key_refusal({section: {key: 1}}) is None


def test_the_one_example_with_a_file_key_is_refused():
    assert work.path_key_refusal(_raw("examples/showcase_demographic_prior.yaml")) is not None


# --- bounded work: every cap refused at cap + 1, accepted at the cap -------------------

def _caps(raw, **kw):
    return work.cap_refusal(raw, sweeps=kw.get("sweeps", ()),
                            break_evens=kw.get("break_evens", ()),
                            crash_panel=kw.get("crash_panel"), limits=work.Limits())


def test_num_sims_cap():
    raw = _raw()
    raw["simulation"]["num_sims"] = 10000
    assert _caps(raw) is None
    raw["simulation"]["num_sims"] = 10001
    refusal = _caps(raw)
    assert refusal is not None and "simulation.num_sims" in refusal and "10,000" in refusal


def test_years_cap():
    raw = _raw()
    raw["years"] = 40
    assert _caps(raw) is None
    raw["years"] = 41
    refusal = _caps(raw)
    assert refusal is not None and "years" in refusal and "40" in refusal


def test_sweep_points_cap_counts_every_sweep():
    raw = _raw()
    assert _caps(raw, sweeps=["rent.monthly_rent=1000:3000:2", "discount_rate=0.02"]) is None
    refusal = _caps(raw, sweeps=["rent.monthly_rent=1000:3000:3", "discount_rate=0.02"])
    assert refusal is not None and "3 in total" in refusal and "4 points" in refusal


def test_a_huge_range_sweep_is_refused_before_it_is_expanded(monkeypatch):
    """`start:stop:n` would build n points before any count; the count is read first."""
    def no_parse(*a, **k):
        raise AssertionError("the sweep was expanded")

    monkeypatch.setattr(work, "parse_sweep", no_parse)
    assert _caps(_raw(), sweeps=["rent.monthly_rent=0:1:1000000000"]) is not None


def test_break_even_keys_cap():
    raw = _raw()
    three = ["rent.monthly_rent", "house.initial_value", "discount_rate=0.01:0.06"]
    assert _caps(raw, break_evens=three) is None
    refusal = _caps(raw, break_evens=three + ["house.mortgage_rate"])
    assert refusal is not None and "3" in refusal and "4" in refusal


def test_crash_panel_cells_cap():
    raw = _raw()
    # 1 drop x 1 year x 1 recovery = 1 cell
    at_cap = "drop=0.2;year=3;recovery=permanent"
    assert _caps(raw, crash_panel=at_cap) is None
    over = "drop=0.1,0.2;year=1,2,3;recovery=permanent"  # 6
    refusal = _caps(raw, crash_panel=over)
    assert refusal is not None and "cap here is 1" in refusal and "6 cells" in refusal
    over_by_one = "drop=0.2;year=1,2;recovery=permanent"  # 2
    assert _caps(raw, crash_panel=over_by_one) is not None


def test_a_sweep_point_over_a_cap_is_refused():
    raw = _raw()
    raw["years"] = 10
    refusal = _caps(raw, sweeps=["years=5,80"])
    assert refusal is not None and "80" in refusal
    assert _caps(raw, sweeps=["years=5,40"]) is None
    assert _caps(raw, sweeps=["simulation.num_sims=100,10000"]) is None
    assert _caps(raw, sweeps=["simulation.num_sims=100,10001"]) is not None


def test_a_break_even_bracket_past_a_cap_is_refused():
    raw = _raw()
    assert _caps(raw, break_evens=["years=5:41"]) is not None
    assert _caps(raw, break_evens=["years=5:40"]) is None


def test_caps_read_after_defaults():
    """A config that omits num_sims gets the engine default, which is under the
    cap, and runs at it."""
    raw = _raw(FTB)
    raw["simulation"].pop("num_sims")
    raw.get("sources", {}).pop("simulation.num_sims", None)
    assert _caps(raw) is None
    is_error, text = work.compare(raw, today=TODAY, document="full")
    assert not is_error, text
    doc = json.loads(_document_of(text))
    assert doc["monte_carlo"] is not None
    assert doc == run_document(copy.deepcopy(raw), today=TODAY)


def test_a_cap_refusal_happens_before_the_run(monkeypatch):
    raw = _raw()
    raw["years"] = 41

    def no_run(*a, **k):
        raise AssertionError("the run started over a cap")

    monkeypatch.setattr(work, "run_pipeline", no_run)
    is_error, text = work.compare(raw, today=TODAY)
    assert is_error and text.startswith("Refused by this connector:")


def test_a_config_the_loader_refuses_reaches_the_engine_refusal():
    """The caps never pre-empt the engine's own message: a config the loader
    refuses is refused with the CLI's exact line."""
    raw = {"years": 10, "rent": {"monthly_rent": 2000, "monthly_rnet": 1}}
    is_error, text = work.compare(raw, today=TODAY)
    assert is_error
    assert text == ("Configuration error: unknown key 'rent.monthly_rnet' — did you mean "
                    "'monthly_rent'?")


# --- one core ------------------------------------------------------------------------

def test_the_full_document_is_run_document_byte_for_byte():
    raw = _raw()
    kept = copy.deepcopy(raw)
    is_error, text = work.compare(raw, today=TODAY, sweeps=["years=5,10"],
                                  break_evens=["rent.monthly_rent"],
                                  crash_panel="drop=0.10;year=3;recovery=permanent",
                                  document="full")
    assert not is_error
    assert raw == kept
    expected = run_document(kept, today=TODAY, sweeps=["years=5,10"],
                            break_evens=["rent.monthly_rent"],
                            crash_panel="drop=0.10;year=3;recovery=permanent")
    assert _document_of(text) == _dumps(expected)


# The heaviest call the default caps admit, from a shipped example: a financed
# option, uncertainty on, 40 years, three one-point sweeps on three keys,
# three break-evens (one bracketed) crossed with them, one crash cell.
HEAVY_ARGS = dict(sweeps=["condo.value_growth_rate=0.03", "condo.monthly_fee=450",
                          "rent.rent_escalation_rate=0.04"],
                  break_evens=["condo.value_growth_rate", "rent.monthly_rent",
                               "condo.mortgage_rate=0.02:0.10"],
                  crash_panel="drop=0.2;year=3;recovery=permanent")


def heavy_config(num_sims=2000):
    raw = _raw(FTB)
    raw["years"] = 40
    raw["simulation"].update(num_sims=num_sims, condo_fee_vol=0.05, rent_escalation_vol=0.01,
                             investment_return_vol=0.1, value_growth_vol=0.08)
    return raw


def _top_level_blocks(body):
    """Each top-level key's lines of an indent-2 document, as printed."""
    blocks, key = {}, None
    for line in body.splitlines()[1:-1]:
        if line.startswith('  "') and not line.startswith("   "):
            key = line[3:line.index('"', 3)]
            blocks[key] = []
        blocks[key].append(line.rstrip(","))
    return {k: "\n".join(v) for k, v in blocks.items()}


def _is_within(part, whole):
    """`part` is `whole` with some dict keys left out, in whole's order;
    every value that is kept is equal, lists keep every item."""
    if isinstance(part, dict):
        return (isinstance(whole, dict) and set(part) <= set(whole)
                and list(part) == [k for k in whole if k in part]
                and all(_is_within(part[k], whole[k]) for k in part))
    if isinstance(part, list):
        return (isinstance(whole, list) and len(part) == len(whole)
                and all(_is_within(a, b) for a, b in zip(part, whole)))
    return part == whole and type(part) is type(whole)


def test_the_default_document_is_run_documents_own_parts():
    """Without `assumptions` and `warnings` (the read-back carries each
    warning), without any per-year affordability series, and with each sweep
    and break-even point cut to what its read-back line quotes; every part it
    keeps is run_document's own, and every block it keeps whole is printed
    byte for byte as run_document prints it."""
    is_error, text = work.compare(heavy_config(), today=TODAY, **HEAVY_ARGS)
    assert not is_error
    full_body = _dumps(run_document(heavy_config(), today=TODAY, **HEAVY_ARGS))
    short, full = json.loads(_document_of(text)), json.loads(full_body)
    assert set(short) == set(full) - {"assumptions", "warnings"}
    assert _is_within(short, full)
    head = text[:text.index("\n{\n")]
    for warning in full["warnings"]:  # the read-back carries every one
        assert f"[warning] {warning}" in head
    body = _document_of(text)
    for series in ('"annual_incomes"', '"ratios"', '"years_exceeding"'):
        assert series not in body and series in full_body
    short_blocks, full_blocks = _top_level_blocks(_document_of(text)), _top_level_blocks(full_body)
    for key in short:
        if key not in ("sweeps", "break_evens", "deterministic", "crash_panel"):
            assert short_blocks[key] == full_blocks[key], key
    for sweep in short["sweeps"]:
        for row in sweep["rows"]:
            assert set(row) == {"value", "sentence", "reason"} & set(row) and "value" in row
    for be in short["break_evens"]:
        for across in be["across"]:
            for row in across["rows"]:
                assert set(row) == {"value", "break_evens"}
                assert all(set(x) <= {"sentence", "value"} and "sentence" in x
                           for x in row["break_evens"])


def test_the_default_document_says_what_it_leaves_out():
    is_error, text = work.compare(_raw(), today=TODAY, sweeps=["years=5,10"])
    note = text[:text.index("\n{\n")].splitlines()[-1]
    assert "assumptions" in note and 'document="full"' in note
    is_error, text = work.compare(_raw(), today=TODAY, document="full")
    assert 'document="full"' not in text


def test_an_unknown_document_is_refused():
    is_error, text = work.compare(_raw(), today=TODAY, document="long")
    assert is_error and "document" in text


@pytest.mark.parametrize("which", ["short", "full"])
def test_the_read_back_comes_before_the_document(which):
    raw = _raw(FTB)
    is_error, text = work.compare(raw, today=TODAY, read_back=which)
    assert not is_error
    run = run_pipeline(_raw(FTB), today=TODAY)
    lines = run.read_back_short if which == "short" else run.read_back
    block = "\n".join([READ_BACK_HEADER, *lines])
    head = text[:text.index("\n{\n")]
    assert head.endswith(block + "\n\n" + work.SHORT_DOCUMENT_NOTE + "\n")
    # every warning rides the block
    for warning in run.warnings:
        assert f"[warning] {warning}" in block
    # the answer flow's lead heads it
    assert head.startswith(work.answer_flow_lead())


def test_an_unknown_read_back_is_refused():
    is_error, text = work.compare(_raw(), today=TODAY, read_back="long")
    assert is_error and "read_back" in text


def test_a_refusal_carries_the_engine_line_and_the_warnings_before_it():
    raw = _raw()
    with pytest.raises(RunRefused) as caught:
        run_pipeline(copy.deepcopy(raw), today=TODAY, sweeps=["years"])
    is_error, text = work.compare(raw, today=TODAY, sweeps=["years"])
    assert is_error
    expected = [f"[warning] {w}" for w in caught.value.warnings] + [str(caught.value)]
    assert text == "\n".join(expected)
    assert text.endswith("Error: --sweep expects KEY=v1,v2,... or KEY=start:stop:n, got 'years'")


# --- the worker entry point ----------------------------------------------------------

def test_handle_never_returns_an_exception_message(monkeypatch):
    sentinel = "SENTINEL-7d1f"

    def boom(*a, **k):
        raise RuntimeError(sentinel)

    monkeypatch.setattr(work, "run_pipeline", boom)
    out = work.handle({"op": "compare", "config": _raw(), "today": TODAY.isoformat(),
                       "limits": {}})
    assert out["is_error"] is True
    assert sentinel not in out["text"]
    assert "RuntimeError" in out["text"]


def test_handle_runs_a_compare_from_its_payload():
    out = work.handle({"op": "compare", "config": _raw(FTB), "today": TODAY.isoformat(),
                       "sweep": None, "break_even": None, "crash_panel": None,
                       "read_back": "short", "limits": {"num_sims": 20000}})
    assert out["is_error"] is False
    whole = run_document(_raw(FTB), today=TODAY)
    assert json.loads(_document_of(out["text"])) == work.short_document(whole)
    out = work.handle({"op": "compare", "config": _raw(FTB), "today": TODAY.isoformat(),
                       "document": "full"})
    assert json.loads(_document_of(out["text"])) == whole


def test_handle_reads_the_limits_it_is_sent():
    raw = _raw()
    raw["years"] = 30
    out = work.handle({"op": "compare", "config": raw, "today": TODAY.isoformat(),
                       "limits": {"years": 29}})
    assert out["is_error"] is True and "29" in out["text"]


# --- the answer flow -----------------------------------------------------------------

def test_the_answer_flow_lead_stands_alone_in_512_characters():
    flow = work.answer_flow()
    lead = work.answer_flow_lead()
    assert flow.startswith(lead)
    assert len(lead) <= 512
    for must in ("ONE message", "never invent", "read-back", "[warning]",
                 "never a recommendation"):
        assert must in lead, must


def test_the_answer_flow_carries_the_rules_an_answer_depends_on():
    flow = work.answer_flow()
    for must in ("ONE message", "never invent", "the user's own figure", "anchor",
                 "estimate", "[warning]", "never a recommendation", "Québec", "Ontario"):
        assert must in flow, must
    assert len(flow.split()) < 600


def test_no_connector_text_tells_anyone_what_to_do():
    """The engine's strings avoid 'you should' and 'recommend'; the connector's
    own text meets the same bar ('never a recommendation' is a prohibition)."""
    text = (REPO / "src" / "hde" / "answer_flow.md").read_text(encoding="utf-8")
    text += (REPO / "src" / "hde" / "connector_work.py").read_text(encoding="utf-8")
    text += (REPO / "src" / "hde" / "connector.py").read_text(encoding="utf-8")
    lowered = text.lower().replace("never a recommendation", "")
    assert "you should" not in lowered
    assert "recommend" not in lowered


@pytest.mark.parametrize("rel", sorted(
    str(p.relative_to(REPO)) for p in (REPO / "examples").glob("*.yaml")))
def test_every_example_is_the_same_mapping_as_json(rel):
    """The connector takes the mapping a YAML config parses to, as a JSON
    object: a YAML date or a non-string key would not survive the trip."""
    raw = _raw(rel)
    assert json.loads(json.dumps(raw)) == raw


def test_the_answer_flow_states_no_default_the_engine_lacks():
    """mortgage_term_years has no default (a mortgage requires it), so no
    amortization is offered as one."""
    assert "25-year" not in work.answer_flow()


def test_every_flag_an_engine_line_names_maps_to_a_tool():
    flow = work.answer_flow()
    mapping = flow[flow.index("Where an engine line names"):].split("\n\n", 1)[0]
    for flag, tool in (("--read-back full", 'read_back="full"'), ("--sweep", "sweep"),
                       ("--break-even", "break_even"), ("--crash-panel", "crash_panel"),
                       ("--print-anchors", "housing_source"),
                       ("--print-schema", "housing_input_contract")):
        assert flag in mapping and tool in mapping, flag


def test_the_intake_runs_a_mortgage_in_nominal_mode():
    """The skill's gate 3 (2026-09-02): a mortgage means economic.mode: nominal,
    rates as quoted; the intake says so, and why, before the first run."""
    intake = work.answer_flow_section("Before calling housing_compare")
    line = next(l for l in intake.splitlines() if "economic.mode: nominal" in l)
    assert "mortgage" in line and "as quoted" in line and "overstate" in line


def test_the_reason_given_for_nominal_is_the_engines_own_warning():
    raw = _raw()
    raw.setdefault("economic", {})["mode"] = "real"
    run = run_pipeline(raw, today=TODAY)
    said = [w for w in run.warnings if "mode: nominal" in w]
    assert said and all("overstated" in w for w in said)


@pytest.mark.parametrize("kw,split", [
    (dict(sweeps=["rent.monthly_rent=1000:3000:4"]), True),
    (dict(sweeps=["rent.monthly_rent=1000,1500,2000,2500"]), True),
    (dict(break_evens=["rent.monthly_rent", "house.initial_value", "discount_rate",
                       "house.mortgage_rate"]), True),
    (dict(crash_panel="drop=0.1,0.2;year=1;recovery=permanent"), True),
    (dict(years=41), False),
    (dict(num_sims=10_001), False),
])
def test_a_countable_cap_refusal_says_to_split_the_call(kw, split):
    """Sweep points, break-even keys and crash cells add up across calls; a
    path count or a horizon does not, so only the first three say split."""
    raw = _raw()
    if "years" in kw:
        raw["years"] = kw.pop("years")
    if "num_sims" in kw:
        raw["simulation"]["num_sims"] = kw.pop("num_sims")
    refusal = _caps(raw, **kw)
    assert refusal is not None
    assert ("Split it across calls" in refusal) is split


def test_the_intake_names_the_inflation_anchor_a_nominal_run_needs():
    """In nominal mode at 0 inflation the engine warns and names the planning
    figure; the intake points at its anchor (never a figure of its own), and
    the anchor's value is the one the warning suggests."""
    from hde.serialization import anchors_to_dict
    intake = work.answer_flow_section("Before calling housing_compare")
    line = next(l for l in intake.splitlines() if "economic.mode: nominal" in l)
    assert "economic.inflation_rate.nominal_planning" in line
    anchor = anchors_to_dict()["economic.inflation_rate.nominal_planning"]["value"]
    raw = _raw()
    raw["economic"] = {"mode": "nominal", "inflation_rate": 0.0}
    said = [w for w in run_pipeline(raw, today=TODAY).warnings
            if w.startswith("nominal mode with inflation_rate=0")]
    assert said and f"{anchor:.1%}" in said[0]


def test_the_intake_names_the_anchors_of_the_defaults_it_offers():
    """The defaults the intake states are named by their anchors, which
    housing_source returns; no figure of the intake's own stands for them."""
    import re
    from hde.serialization import anchors_to_dict
    intake = work.answer_flow_section("Before calling housing_compare")
    line = next(l for l in intake.splitlines() if "state every modelling default" in l)
    for anchor in ("simulation.discount_rate", "condo.house.selling_cost_rate"):
        assert anchor in line and anchor in anchors_to_dict(), anchor
    assert not re.search(r"\d\s*%", line), line
