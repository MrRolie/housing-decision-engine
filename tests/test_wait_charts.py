"""The answer's two charts (cold trials 2026-12-07): money left each month, and
the savings against what buying needs, drawn to PNG by the skill's runner from
the run's own series, byte-stable, and never typed out as fenced number lists.
The engine side is data only; the drawing needs matplotlib, which the runner
asks for alone and which a run of compare never imports."""
from __future__ import annotations

import datetime
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from hde import connector_work as work
from hde.charts import COLORS, chart_specs
from hde.run import run_document

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 12, 1)
TIGHT = "examples/wait_then_buy_tight.yaml"
COMFORTABLE = "examples/wait_then_buy_comfortable.yaml"
RUNNER = REPO / "scripts" / "claude_skill" / "run.py"


def _raw(rel):
    return yaml.safe_load((REPO / rel).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tight():
    return run_document(_raw(TIGHT), today=TODAY)


# judge10 T6: renting's and buying later's lines are drawn after the saving,
# as the table's cells read, and their labels say so
# judge11 C4 (f): the legend names each path as the table does; the rest is the caption
R, W, N = "Renting", "Saving then buying", "Buying now"
CAPTION = ("Renting and saving then buying are drawn after the saving, in years 1–3. Renting is "
           "dashed in years 1–3, where it is the same as saving then buying. Renting is the same "
           "as buying now in years 1–3. Saving then buying is the same as buying now in years 1–3.")


def _after(left, name):
    return [v - s for v, s in zip(left[name], left["of_which_saving"])]


# --- what each chart draws --------------------------------------------------------------

def test_the_tight_household_gets_both_charts_from_its_own_series(tight):
    specs = chart_specs(tight["series"], "house")
    assert [s["name"] for s in specs] == ["money-left", "savings"]
    money, savings = specs
    left = tight["series"]["money_left"]
    by_label = {line["label"]: line for line in money["lines"]}
    assert by_label[R]["y"] == _after(left, "rent")
    assert by_label[N]["y"] == left["buy_now"]
    assert by_label[N]["color"] == COLORS["house"]
    assert money["caption"] == CAPTION
    assert by_label[W]["y"] == _after(left, "wait")
    assert all(line["x"] == left["years"] for line in money["lines"] if line["label"])
    build = tight["series"]["wait_build"]
    assert [line["y"] for line in savings["lines"]] == [build["pile"], build["target"],
                                                        build["twenty_target"]]
    assert money["ylabel"] == left["units"] and savings["ylabel"] == build["units"]


def test_buying_now_takes_the_colour_of_the_home_it_buys(tight):
    for home in ("condo", "house"):
        (line,) = [line for line in chart_specs(tight["series"], home)[0]["lines"]
                   if (line["label"] or "").startswith("Buying now")]
        assert (line["label"], line["color"]) == (N, COLORS[home])


def test_the_saving_years_draw_what_is_left_to_live_on_after_the_saving(tight):
    left = tight["series"]["money_left"]
    (later,) = [line for line in chart_specs(tight["series"], "house")[0]["lines"]
                if line["label"] == W]
    k = tight["series"]["wait_build"]["years"][-1]
    assert k == 3 and all(left["of_which_saving"][:k]) and not any(left["of_which_saving"][k:])
    assert later["y"][:k] == [w - s for w, s in zip(left["wait"][:k], left["of_which_saving"][:k])]
    assert later["y"][k:] == left["wait"][k:]
    # Year 1 is the figure the lead states for the renting years.
    assert round(later["y"][0]) == tight["series"]["stretch"]["renting"]["left_to_live_on"]


# --- round-2 trials 2026-12-07: what a reader could not see -------------------------------

def test_every_money_left_line_is_drawn_as_steps(tight):
    """Annual figures joined by a slope put the purchase's drop across a
    whole year; with buying later alone stepped, it zigzagged along renting
    in the renting years (round-3 judge, 2026-12-07). Every line steps."""
    lines = chart_specs(tight["series"], "house")[0]["lines"]
    # three lines, and renting's dashed stretch over the years it meets buying later
    assert len(lines) == 4 and all(line["step"] is True for line in lines)


def test_a_line_drawn_under_buying_now_says_it_is_the_same(tight):
    """Under a cost_gap saving, what renting-and-saving leaves to live on is
    buying now's room: a line lay on buying now's. Each names the years."""
    money = chart_specs(tight["series"], "house")[0]
    labels = [line["label"] for line in money["lines"]]
    assert R in labels and W in labels and N in labels
    assert "Saving then buying is the same as buying now in years 1–3." in money["caption"]
    assert "same as buying now." not in money["caption"]


def test_a_stated_saving_meets_no_other_line():
    raw = _raw(TIGHT)
    raw["wait"]["monthly_saving"] = 1_000
    raw["sources"]["wait.monthly_saving"] = "user"
    series = run_document(raw, today=TODAY, monte_carlo=False)["series"]
    money = chart_specs(series, "house")[0]
    assert W in [line["label"] for line in money["lines"]]
    assert "drawn after the saving, in years 1–3." in money["caption"]
    assert "Saving then buying is the same" not in money["caption"]


def test_the_savings_chart_says_when_it_buys_and_what_stays_invested(tight):
    build = tight["series"]["wait_build"]
    purchase = build["purchase"]
    assert purchase["year"] == build["years"][-1] == 3
    assert purchase["stays_invested"] == build["pile"][-1] - build["target"][-1]
    savings = chart_specs(tight["series"], "house")[1]
    # rev-r3: the note printed the four-place figure rounded again to one
    # decimal (0.0885 to 8.8%). Round 4 (lead's correction): one home for a
    # down share, `price_share_percent`, which the financing warnings print;
    # the document carries it and the note prints it as it is, 8.85%.
    assert savings["note"] == ("buys at year 3 with 8.85% down; "
                               f"${purchase['stays_invested']:,} stays invested")
    assert purchase["down_share"] == 0.0885
    assert any("down payment 8.85% of price" in w for w in tight["warnings"])


@pytest.mark.parametrize("share, shown", [(0.0885, "8.85%"), (0.2, "20.00%"), (0.1235, "12.35%"),
                                          (0.0001, "0.01%")])
def test_the_savings_note_prints_the_down_share_without_rounding_it_again(share, shown):
    series = {"wait_build": {"years": [0, 1], "pile": [1, 2], "target": [1, 2],
                             "twenty_target": [1, 2], "units": "today's dollars",
                             "purchase": {"year": 1, "down_share": share, "stays_invested": 0}}}
    assert f"with {shown} down;" in chart_specs(series, "house")[0]["note"]


def test_no_income_draws_the_savings_alone():
    doc = run_document(_raw(COMFORTABLE), today=TODAY)
    assert "money_left" not in doc["series"]
    assert [s["name"] for s in chart_specs(doc["series"], "house")] == ["savings"]


def test_no_series_draws_nothing():
    assert chart_specs(None, "house") == [] and chart_specs({}, "house") == []


def test_the_charts_take_the_compares_figures(tight):
    is_error, text, specs = work.chart(_raw(TIGHT), today=TODAY)
    assert not is_error and text is None
    assert specs == chart_specs(tight["series"], "house")


def test_a_run_with_nothing_to_chart_is_refused_in_one_line():
    is_error, text, specs = work.chart(_raw("examples/basic_config.yaml"), today=TODAY)
    assert is_error and specs == []
    assert text == work.NO_CHART


def test_the_charts_refuse_what_compare_refuses():
    raw = dict(_raw(TIGHT), no_such_key=1)
    is_error, text, specs = work.chart(raw, today=TODAY)
    assert is_error and specs == [] and text
    assert work.compare(raw, today=TODAY)[0] is True
    # A file key is refused before anything runs, word for word as compare does.
    raw = dict(_raw(TIGHT), market_scenario={"path": "x.json"})
    assert work.chart(raw, today=TODAY) == (True, work.compare(raw, today=TODAY)[1], [])


# --- the runner draws them --------------------------------------------------------------

def _chart(tmp_path, rel=TIGHT, name="request.json"):
    request = tmp_path / name
    request.write_text(json.dumps({"config": _raw(rel)}), encoding="utf-8")
    out = subprocess.run([sys.executable, str(RUNNER), "chart", str(request)],
                         capture_output=True, timeout=300, cwd=tmp_path)
    return out, request


def test_the_runner_draws_both_charts_beside_the_request(tmp_path):
    out, request = _chart(tmp_path)
    assert out.returncode == 0, out.stdout[-400:]
    text = out.stdout.decode("utf-8")
    assert text.startswith(work.NOT_ADVICE + "\n\n")
    paths = [Path(p) for p in text.split("\n\n", 1)[1].split("\n")[1:] if p]
    assert paths == [tmp_path / "request-money-left.png", tmp_path / "request-savings.png"]
    for path in paths:
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_two_draws_give_the_same_bytes(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, _ = _chart(tmp_path / "a")
    second, _ = _chart(tmp_path / "b")
    assert first.returncode == second.returncode == 0
    for name in ("request-money-left.png", "request-savings.png"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_a_request_inside_the_skill_folder_is_refused(tmp_path):
    out = subprocess.run([sys.executable, str(RUNNER), "chart", str(RUNNER.parent / "x.json")],
                         capture_output=True, timeout=120)
    assert out.returncode == 2
    assert "outside this folder" in out.stdout.decode("utf-8")
    assert not list(RUNNER.parent.glob("*.png"))


def _skill(tmp_path):
    """A copy of the runner in a folder of its own: the folder it guards."""
    skill = tmp_path / "skill"
    (skill / "engine").mkdir(parents=True)
    (skill / "run.py").write_bytes(RUNNER.read_bytes())
    return skill


def _run(skill, *args, cwd):
    return subprocess.run([sys.executable, str(skill / "run.py"), "chart", *map(str, args)],
                          capture_output=True, timeout=300, cwd=cwd)


def _request_at(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"config": _raw(TIGHT)}), encoding="utf-8")
    return path


def _pngs(folder):
    return sorted(p.relative_to(folder) for p in folder.rglob("*.png"))


@pytest.mark.parametrize("where", ["engine", "link", "out-link"])
def test_nothing_is_written_under_the_skill_folder_by_any_path(tmp_path, where):
    """Review 2026-12-07: a request in <skill>/engine/, and one reached through
    a symlink to the skill folder, both wrote inside it. Real paths decide."""
    skill = _skill(tmp_path)
    (tmp_path / "link").symlink_to(skill, target_is_directory=True)
    if where == "engine":
        out = _run(skill, _request_at(skill / "engine" / "t.json"), cwd=tmp_path)
    elif where == "link":
        out = _run(skill, _request_at(skill / "engine" / "u.json").parent.parent.parent
                   / "link" / "engine" / "u.json", cwd=tmp_path)
    else:
        out = _run(skill, _request_at(tmp_path / "r.json"), "--out", tmp_path / "link",
                   cwd=tmp_path)
    assert out.returncode == 2, out.stdout[-300:]
    assert "outside" in out.stdout.decode("utf-8")
    assert _pngs(skill) == []


def test_a_chart_file_that_is_a_link_into_the_skill_folder_is_refused(tmp_path):
    skill = _skill(tmp_path)
    outdir = tmp_path / "out"
    outdir.mkdir()
    (outdir / "r-savings.png").symlink_to(skill / "planted.png")
    out = _run(skill, _request_at(tmp_path / "r.json"), "--out", outdir, cwd=tmp_path)
    assert out.returncode == 2 and "outside" in out.stdout.decode("utf-8")
    assert not (skill / "planted.png").exists() and _pngs(skill) == []


def test_out_writes_the_charts_to_that_folder_and_prints_their_paths(tmp_path):
    skill = _skill(tmp_path)
    request = _request_at(tmp_path / "req" / "r.json")
    outdir = tmp_path / "shared"
    outdir.mkdir()
    out = _run(skill, request, "--out", outdir, cwd=tmp_path)
    assert out.returncode == 0, out.stdout[-400:]
    paths = [Path(p) for p in out.stdout.decode("utf-8").split("\n\n", 1)[1].split("\n")[1:] if p]
    assert paths == [outdir / "r-money-left.png", outdir / "r-savings.png"]
    assert all(p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for p in paths)
    assert _pngs(request.parent) == []


@pytest.mark.parametrize("args", [["--out"], ["--out", "missing"], ["--to", "."],
                                  ["--out", ".", "--out", "."]])
def test_a_bad_out_is_a_usage_error_and_draws_nothing(tmp_path, args):
    skill = _skill(tmp_path)
    request = _request_at(tmp_path / "r.json")
    out = _run(skill, request, *args, cwd=tmp_path)
    assert out.returncode == 2
    assert _pngs(tmp_path) == []


def test_the_chart_reads_a_request_file_never_stdin(tmp_path):
    out = subprocess.run([sys.executable, str(RUNNER), "chart", "-"], input=b"{}",
                         capture_output=True, timeout=120, cwd=tmp_path)
    assert out.returncode == 2 and "Usage:" in out.stdout.decode("utf-8")
    assert not list(tmp_path.iterdir())


def test_nothing_to_chart_exits_1_with_the_refusal(tmp_path):
    out, _ = _chart(tmp_path, rel="examples/basic_config.yaml")
    assert out.returncode == 1
    assert out.stdout.decode("utf-8").rstrip("\n").endswith(work.NO_CHART)
    assert not list(tmp_path.glob("*.png"))


_NO_MATPLOTLIB = r"""
import runpy, sys
sys.modules["matplotlib"] = None
ns = runpy.run_path(sys.argv[1], run_name="probe")
sys.exit(ns["main"](["chart", sys.argv[2]]))
"""


def test_without_matplotlib_the_chart_exits_4_and_names_the_table(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"config": _raw(TIGHT)}), encoding="utf-8")
    out = subprocess.run([sys.executable, "-c", _NO_MATPLOTLIB, str(RUNNER), str(request)],
                         capture_output=True, timeout=300, cwd=tmp_path)
    assert out.returncode == 4
    assert "matplotlib" in out.stdout.decode("utf-8")
    assert not list(tmp_path.glob("*.png"))


def test_exit_4_is_stated_and_sends_the_reader_to_the_table():
    exits = runpy.run_path(str(RUNNER), run_name="probe")["EXITS"]
    assert exits[4] == "the charts cannot be drawn here (matplotlib is missing): give the table rule 7 names instead."


# --- the answer asks for them -----------------------------------------------------------

def test_the_answer_draws_the_charts_by_running_them_and_falls_back_to_the_table():
    item = next(line for line in work.answer_flow_section("The answer").splitlines()
                if line.startswith("7. "))   # part 7 since 2026-12-09
    assert "run the chart command on the same request" in item
    assert "show inline each chart it made" in item and "both" not in item
    assert "if it fails" in item
    assert "a table of years 1, wait.years, series.stretch.wait.year and the last" in item
    assert "No fenced number lists." in item


def test_the_skill_writes_the_charts_where_the_chat_shows_them(tmp_path):
    """Round-2 trials 2026-12-07: charts written beside the request never
    reached the user. The skill's chart command names --out, the folder
    Claude.ai shares with the user."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "build_claude_skill", REPO / "scripts" / "build_claude_skill.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    head = module.skill_md().split("## The rules", 1)[0]
    (row,) = [line for line in head.splitlines() if line.startswith("| the chart command")]
    assert "`python3 run.py chart REQUEST.json --out /mnt/user-data/outputs`" in row


def test_the_runner_draws_the_step_and_the_note(tmp_path, monkeypatch):
    """What the specs ask for reaches the figure: the step's drawstyle and
    the purchase note under the savings chart's title."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    seen = {}
    real_savefig = plt.Figure.savefig

    def capture(fig, path, *a, **kw):
        ax = fig.axes[0]
        legend = ax.get_legend()
        renderer = fig.canvas.get_renderer()
        seen[Path(path).name + ".texts"] = " ".join(t.get_text() for t in ax.texts)
        seen[Path(path).name] = (ax.get_title(),
                                 {l.get_label(): l.get_drawstyle() for l in ax.get_lines()},
                                 legend.get_window_extent(renderer).overlaps(
                                     ax.get_window_extent(renderer)))
        return real_savefig(fig, path, *a, **kw)
    monkeypatch.setattr(plt.Figure, "savefig", capture)
    ns = runpy.run_path(str(RUNNER), run_name="probe")
    specs = work.chart(_raw(TIGHT), today=TODAY)[2]
    ns["_draw"](specs, [str(tmp_path / "m.png"), str(tmp_path / "s.png")])
    money_title, money_lines, money_legend_on_plot = seen["m.png"]
    assert money_lines[W] == "steps-mid" and money_lines[R] == "steps-mid"
    assert money_title == "Money left each month after housing"
    # judge11 C4: the caption is drawn, under the legend, every word of it
    assert seen["m.png.texts"].split() == specs[0]["caption"].split()
    savings_title, _, savings_legend_on_plot = seen["s.png"]
    assert savings_title == f"Savings against what buying needs\n{specs[1]['note']}"
    # the legend sits off the plotting area, over no line (round-3 judge)
    assert not money_legend_on_plot and not savings_legend_on_plot


def test_a_line_equal_in_some_years_only_is_not_the_same(tight):
    import copy as _copy
    series = _copy.deepcopy(tight["series"])
    series["money_left"]["buy_now"][1] += 50      # year 2 differs, years 1 and 3 still meet
    caption = chart_specs(series, "house")[0]["caption"]
    assert "Saving then buying is the same as buying now in year 1." in caption


# --- judge round 7 (J11): what the money-left chart hid or misnamed ------------------------

FAMILY = "examples/living_with_family.yaml"


def _money(series, buy_now="house", **kw):
    return {line["label"]: line for line in chart_specs(series, buy_now, **kw)[0]["lines"]}


def test_renting_under_buying_later_is_dashed_drawn_after_it_and_says_so(tight):
    """Through the renting years buying later's line is renting's: renting,
    drawn first, sat under it unseen. Renting is drawn solid under the
    others, a dashed stretch of it over just the years they meet is drawn
    after buying later, and renting's label names those years (rev-r9 L6:
    dashed for every year while the legend named the first few)."""
    lines = chart_specs(tight["series"], "house")[0]["lines"]
    labels = [line["label"] for line in lines]
    assert R in labels
    (solid,) = [line for line in lines if line["label"] == R]
    after = _after(tight["series"]["money_left"], "rent")
    assert solid["dashed"] is False and solid["y"] == after
    assert labels.index(R) < labels.index(W)
    (dash,) = [line for line in lines if line["label"] is None]
    assert dash["dashed"] is True and dash["x"] == [1, 2, 3]
    assert dash["y"] == after[:3]
    assert lines.index(dash) > labels.index(W)
    assert solid["color"] == dash["color"] == COLORS["rent"]


def test_one_year_in_common_names_that_year(tight):
    import copy as _copy
    series = _copy.deepcopy(tight["series"])
    series["money_left"]["rent"][1] += 50
    assert ("Renting is dashed in year 1, where it is the same as saving then buying."
            in chart_specs(series, "house")[0]["caption"])


def test_renting_that_never_meets_buying_later_stays_solid_and_plain(tight):
    import copy as _copy
    series = _copy.deepcopy(tight["series"])
    series["money_left"]["rent"][0] += 50       # year 1 differs: no run of years in common
    lines = _money(series)
    assert lines[R]["dashed"] is False and None not in lines
    assert "dashed" not in chart_specs(series, "house")[0]["caption"]


def test_a_dollar_apart_is_the_same_two_dollars_is_not(tight):
    import copy as _copy
    for delta, meets in ((1, True), (2, False)):
        series = _copy.deepcopy(tight["series"])
        series["money_left"]["rent"] = [r + delta for r in series["money_left"]["rent"]]
        caption = chart_specs(series, "house")[0]["caption"]
        assert ("Renting is dashed in" in caption) is meets


def test_the_at_home_years_are_named_at_home():
    doc = run_document(_raw(FAMILY), today=TODAY, monte_carlo=False)
    lines = _money(doc["series"], "condo", at_home_until=2)
    caption = chart_specs(doc["series"], "condo", at_home_until=2)[0]["caption"]
    assert "Moving out later and renting" in lines and W in lines
    assert caption.startswith("Moving out later and renting: at home to year 2, then renting. "
                              "Moving out later and renting and saving then buying are drawn "
                              "after the saving, in years 1–2. Moving out later and renting is "
                              "dashed in years 1–2, where it is the same as saving then buying.")
    # rev-r9 L6: dashed over those two years only, solid for the rest
    assert lines[None]["x"] == [1, 2] and lines[None]["dashed"] is True
    left = doc["series"]["money_left"]
    assert lines[None]["y"] == _after(left, "rent")[:2] and len(left["years"]) > 2


def test_the_connector_chart_names_the_at_home_years():
    is_error, _, specs = work.chart(_raw(FAMILY), today=TODAY)
    assert not is_error
    assert "Moving out later and renting" in [line["label"] for line in specs[0]["lines"]]
    assert "at home to year 2, then renting" in specs[0]["caption"]


def test_no_move_out_year_keeps_renting(tight):
    assert R in _money(tight["series"], at_home_until=None)
    assert "at home" not in chart_specs(tight["series"], "house")[0]["caption"]


# --- judge round 8 (item 8): the after-saving line, and what it lay on -------------------

def test_both_saving_lines_say_they_are_after_the_saving(tight):
    """Keep renting saves what buying later saves (the table's rows say so):
    both lines are drawn after the saving and say so, whether or not they
    meet (judge10 T6)."""
    import copy as _copy
    labels = [line["label"] for line in chart_specs(tight["series"], "house")[0]["lines"]]
    assert R in labels and W in labels
    series = _copy.deepcopy(tight["series"])
    series["money_left"]["rent"][2] += 50       # year 3 of the saving differs
    assert ("Renting and saving then buying are drawn after the saving, in years 1–3."
            in chart_specs(series, "house")[0]["caption"])


def test_a_dashed_line_over_another_is_drawn_thinner_so_both_show(tight):
    """A dashed line drawn over another is thinner than the solid lines, so
    the one beneath shows on both sides of it; a solid line keeps the full
    width."""
    lines = chart_specs(tight["series"], "house")[0]["lines"]
    dashed = [line for line in lines if line["dashed"]]
    solid = [line for line in lines if not line["dashed"]]
    assert len(dashed) == 1 and len(solid) == 3
    assert {line["width"] for line in solid} == {2.0}
    assert {line["width"] for line in dashed} == {1.0}


def test_the_runner_draws_each_line_at_its_width(tmp_path, monkeypatch):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    seen = {}
    real_savefig = plt.Figure.savefig

    def capture(fig, path, *a, **kw):
        seen[Path(path).name] = sorted((l.get_linestyle(), l.get_linewidth())
                                       for l in fig.axes[0].get_lines()
                                       if l.get_color() != "#999999")
        return real_savefig(fig, path, *a, **kw)
    monkeypatch.setattr(plt.Figure, "savefig", capture)
    ns = runpy.run_path(str(RUNNER), run_name="probe")
    specs = work.chart(_raw(TIGHT), today=TODAY)[2]
    ns["_draw"](specs, [str(tmp_path / "m.png"), str(tmp_path / "s.png")])
    assert seen["m.png"] == [("-", 2.0)] * 3 + [("--", 1.0)]


def test_the_after_saving_stops_at_the_purchase_when_twenty_down_buys_later():
    """Trial A's shape: the 20%-down plan buys a year after buying later, so
    the savings run-up (wait_build.years) reaches k' = 4 while the purchase
    is in year 3. The saving, and the label's years, end at the purchase."""
    raw = _raw(TIGHT)
    for path in (("house", "cash_available"), ("rent", "invested_down_payment")):
        raw[path[0]][path[1]] = 60_000
    raw["tax"]["renter_capital"] = {"tfsa": 60_000}
    series = run_document(raw, today=TODAY)["series"]
    build = series["wait_build"]
    assert build["years"][-1] == 4 and build["purchase"]["year"] == 3      # k' > k
    assert ("drawn after the saving, in years 1–3."
            in chart_specs(series, "house")[0]["caption"])
