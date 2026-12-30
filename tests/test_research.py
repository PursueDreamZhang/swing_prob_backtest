"""验证冻结输入、跨研究身份和状态边界。全程不写运行目录。"""

import csv
import json
import re
from copy import deepcopy

import pytest

from research import manage
from research.breakeven import analysis as be
from research.breakeven import audit as be_audit
from research.core import BASE as RESEARCH
from research.core import encode, pack, reconcile, rows
from research.step3_confirmation.analysis import evaluate, panel, retests
from research.step3_confirmation.audit import audit
from research.step3_confirmation.window import windows

S3 = manage.EXPERIMENTS / "E-S3-011-002"
EXIT = manage.EXPERIMENTS / "E-EXIT-001-001"
CFG, META, SOURCE = manage.inputs(S3)


@pytest.fixture(scope="module")
def replay():
    tables = {k: rows(encode(v)) for k, v in evaluate(CFG, SOURCE).items()}
    return SOURCE, tables


def test_reference_by_push(replay):
    """与独立保存的多组对照只对齐 3/3，忽略局部流水号 pid。"""
    source_data, tables = replay
    pushes = source_data["pushes.csv"]
    with (RESEARCH / "step3_confirmation/entries.csv").open(encoding="utf-8-sig") as f:
        reference = [r for r in csv.DictReader(f) if r["pair"] == "3/3"]
    source = {p["push"]: p for p in pushes}
    first = {}
    for r in tables["timeline.csv"]:
        if r["state"] not in {"off", "no_window"}:
            first.setdefault(r["push"], r)

    def clock(stamp):
        return META["slots"][int(stamp[-2:])] if stamp else ""

    expected = [
        (
            r["inst"],
            int(r["sg"]),
            r["b_day"],
            r["b_60m_end"],
            float(r["B"]),
            r["e_day"],
            r["e_30m_end"],
            float(r["E"]),
            r["first_day"],
            r["first_time"],
            r["scope"],
            r["time"],
            r["status"],
            r["confirm_after"],
            r["wait_time"],
            r["ever_day"],
            r["ever_time"],
            int(float(r["ever_nth"] or 0)),
        )
        for r in reference
    ]
    actual = []
    for r in tables["primary.csv"]:
        if not r["first"]:
            continue
        s = source[r["push"]]
        start = r["push"].split("/")[2].split("@")[0]
        slot = int(start[-2:])
        ever = first.get(r["push"], {})
        earliest = ever.get("stamp", "")
        state = r["state"]
        scope = {
            "no_window": "no_first_interval",
            "off": "no_first_interval",
            "outside_sector": "outside_groups",
            "after_end": "after_end",
        }.get(state, "included")
        actual.append(
            (
                s["contract"],
                int(s["side"]),
                start[:8],
                META["slots"][slot + 1 if slot != 10 else 10],
                float(s["B"]),
                s["E_bar"][:8],
                clock(s["E_bar"]),
                float(s["E"]),
                r["first"][:8],
                clock(r["first"]),
                scope,
                clock(r["compare"]),
                {"opening": "first_bar", "fresh": "new_extreme"}.get(state, state) if r["compare"] else "",
                {"later": "later", "immediate": "now", "censored": "none", "": ""}[r["outcome"]],
                clock(r["confirmed_at"]),
                earliest[:8],
                clock(earliest),
                int(ever.get("cycle", 0)),
            )
        )
    reconcile(expected, actual, "3/3 跨研究复核")


def test_sample_boundaries(replay):
    source, tables = replay
    result = audit(CFG, source, tables)
    assert (result["first_interval"], result["all_intervals"]) == (94, 96)
    assert result["outcomes"] == {"immediate": 69, "later": 13, "censored": 12}
    assert {(r["push"].split("/")[0], r["cycle"]) for r in result["extra"]} == {
        ("B2509", "2"),
        ("NI2605", "2"),
    }
    assert result["retests"] == {"immediate": 3, "later": 5, "censored": 18}
    assert result["reset_retests"] == {"censored": 7}
    assert any(
        r["push"].startswith("PL2605/1/20260318") and r["first"] == "20260320.15"
        for r in tables["primary.csv"]
    )


def test_same_count_duplicate_rejected(replay):
    source, tables = replay
    bad = deepcopy(tables)
    bad["primary.csv"][1] = bad["primary.csv"][0]
    with pytest.raises(ValueError, match="缺少.*重复"):
        audit(CFG, source, bad)


def test_reentry_cannot_be_used_in_first_interval(replay):
    source, tables = replay
    bad = deepcopy(tables)
    row = next(
        r for r in bad["primary.csv"] if r["first"] == "20260304.19" and r["push"].startswith("NI2605/")
    )
    row.update(compare="20260305.13", outcome="immediate")
    with pytest.raises(ValueError, match="超范围"):
        audit(CFG, source, bad)


def test_incomplete_sector_rejected(replay):
    source, _ = replay
    bars = source["bars.csv"]
    with pytest.raises(ValueError, match="成员"):
        panel(CFG["selection"], bars[1:], {r["date"]: int(r["night"]) for r in source["calendar.csv"]})


@pytest.mark.parametrize("sign", [1, -1])
def test_equal_extreme_retains_level_and_close_must_be_strict(sign):
    frames = {}
    for t, (l, h, c) in enumerate([(90, 100, 95), (90, 105, 100), (91, 102, 101), (89, 112, 110)], 12):
        frames[t] = {
            s: {
                "reference": sign * 102,
                "low": min(sign * l, sign * h),
                "high": max(sign * l, sign * h),
                "close": sign * c,
            }
            for s in ("a", "b")
        }
    states = [r["state"] for _, s, r in windows(frames, ["a", "b"], sign) if s == "a"]
    assert states == ["opening", "unconfirmed", "confirmed", "fresh"]


def test_equal_old_level_survives_but_recross_does_not_restore():
    sample = {"push": "p", "date": "D", "cycle": "1", "old": 10, "side": "1", "state": "unconfirmed"}
    seq = [
        dict(sample, stamp=str(i), price=p, advantage=int(i == 0), retest=int(i == 0))
        for i, p in enumerate([11, 10, 9, 11])
    ]
    seq[-1]["state"] = "confirmed"
    (event,) = retests(seq)
    assert (event["last_valid"], event["end"], event["outcome"]) == ("1", "broken", "censored")


def test_meal_chart_matches_quotes():
    page = (RESEARCH / "interactive/meal-retest-window.html").read_text()
    chart = json.loads(re.search(r"const rows = (\[.*?\]);", page, re.DOTALL)[1])
    expected = [
        [META["slots"][int(r["slot"])], *[float(r[k]) for k in ("open", "high", "low", "close")]]
        for r in SOURCE["bars.csv"]
        if r["contract"] == "RM2509" and r["date"] == "20250521" and int(r["slot"]) >= 12
    ]
    assert len(chart) == 7 and chart == expected


@pytest.mark.parametrize(
    "name,value",
    [
        ("fractal_k", 5),
        ("daily_lookback", 90),
        ("hourly_lookback", 60),
        ("start", "20260105"),
        ("selection_atr_width", 0.3),
    ],
)
def test_selection_must_match_dataset(name, value, tmp_path):
    directory = tmp_path / S3.name
    directory.mkdir()
    spec = deepcopy(CFG)
    spec["selection"][name] = value
    (directory / "experiment.json").write_bytes(pack(spec))
    with pytest.raises(ValueError, match="选样条件"):
        manage.run(directory, "test")
    assert not (directory / "runs").exists()


@pytest.mark.parametrize("whole_day", [False, True])
def test_missing_night_or_day_rejected(whole_day):
    data = SOURCE.copy()
    data["bars.csv"] = [
        r
        for r in data["bars.csv"]
        if not (r["date"] == "20250604" and r["sector"] == "black" and (whole_day or int(r["slot"]) < 12))
    ]
    if not whole_day:
        assert len(SOURCE["bars.csv"]) - len(data["bars.csv"]) == 12
    with pytest.raises(ValueError, match="收盘|板块交易日"):
        evaluate(CFG, data)


@pytest.mark.parametrize("field,value", [("cycle", "99"), ("turn", "-123"), ("price", "1")])
def test_timeline_consistency(replay, field, value):
    source, tables = replay
    bad = deepcopy(tables)
    next(x for x in bad["timeline.csv"] if x["turn"])[field] = value
    with pytest.raises(ValueError, match="在池身份|窗口字段"):
        audit(CFG, source, bad)


def test_event_cannot_confirm_before_retest(replay):
    source, tables = replay
    bad = deepcopy(tables)
    next(x for x in bad["retests.csv"] if x["confirmed_at"])["confirmed_at"] = "20240101.01"
    with pytest.raises(ValueError, match="回试时序"):
        audit(CFG, source, bad)


def test_exclusions_are_not_interchangeable(replay):
    source, tables = replay
    bad = deepcopy(tables)
    x, y = [next(r for r in bad["primary.csv"] if r["state"] == state) for state in ("off", "no_window")]
    x["state"], y["state"] = y["state"], x["state"]
    with pytest.raises(ValueError, match="超范围"):
        audit(CFG, source, bad)


def test_censoring_and_concentration(replay):
    source, tables = replay
    summary = audit(CFG, source, tables)
    assert summary["censored_by_reason"] == {"day_end": 5, "band": 2, "refresh": 4, "E": 1}
    assert (summary["mixed"], summary["mixed_days"], summary["mixed_push_sets"]) == (11, 3, 2)
    br = next(x for x in tables["primary.csv"] if x["push"].startswith("BR2605/1/20260325"))
    assert (br["observed_to"], br["known_at"], br["end_reason"]) == ("20260330.12", "20260330.13", "refresh")


@pytest.fixture(scope="module")
def exits():
    spec, _, data = manage.inputs(EXIT)
    return spec, data, {k: rows(encode(v)) for k, v in be.evaluate(spec, data).items()}


def test_frozen_exits_match_both_historical_files(exits):
    spec, data, tables = exits
    result = be_audit.audit(spec, data, tables)
    assert result["unique"]["1R"]["count"] == 28
    assert result["unique"]["1R"]["cross_day"] == 26
    assert result["signals_with_different_exit_dates"] == 22
    assert result["fills_with_different_exit_dates"] == 13
    assert be_audit.verify_reference(tables) == {"breakeven_trades": 172, "fill_trades": 43}
    off = [x for x in tables["trades.csv"] if x["be_rule"] == "off" and x["instrument_id"] != "BU2601"]
    assert [round(sum(float(x["delta_vs_1r"]) for x in off if x["scheme"] == s), 2) for s in "ABC"] == [
        -370.04,
        -135.04,
        -705.05,
    ]


@pytest.mark.parametrize("change", ["duplicate", "delta_vs_1r", "exit_price", "known_by_date", "fee"])
def test_exits_reject_corruption(exits, change):
    spec, data, tables = exits
    bad = deepcopy(tables)
    trades = bad["trades.csv"]
    if change == "duplicate":
        trades[0] = trades[1]
    else:
        trades[0][change] = "-1"
    with pytest.raises(ValueError):
        be_audit.audit(spec, data, bad)


def test_check_survives_display_change_and_detects_damage(tmp_path, monkeypatch):
    directory = tmp_path / S3.name
    directory.mkdir()
    (directory / "experiment.json").write_bytes(pack(CFG))
    reference = manage.run(directory, "test")["run"]
    run_path = directory / "runs" / reference
    saved = (run_path / "result.json").read_bytes()
    report = manage.module(CFG, "report")
    render = report.render
    monkeypatch.setattr(report, "render", lambda *a: render(*a) + "\n")
    result = manage.run(directory, "test", reference)
    assert result["matched"] == {"calculation": True, "presentation": False}
    assert len(manage.check(directory)["runs"]) == 2
    assert (run_path / "result.json").read_bytes() == saved
    (run_path / "primary.csv").write_bytes(b"bad data")
    with pytest.raises(ValueError, match="归档输出损坏"):
        manage.check(directory)


def test_version_drift_separates_artifacts_from_current_sources(tmp_path, monkeypatch):
    directory = tmp_path / S3.name
    directory.mkdir()
    (directory / "experiment.json").write_bytes(pack(CFG))
    run = manage.run(directory, "test")["run"]
    versions = manage.versions

    def drift(groups):
        current = versions(groups)
        for k in ("rebuild", "presentation", "reference", "tests", "dataset"):
            current[k][next(iter(current[k]))] = None
        return current

    monkeypatch.setattr(manage, "versions", drift)
    assert manage.check(directory)["runs"] == [run]
    assert set(manage.status(directory)[run]) == {"rebuild", "presentation", "reference", "tests", "dataset"}
    path = directory / "runs" / run / "result.json"
    path.write_text(path.read_text().replace('"mixed": 11', '"mixed": 10'))
    with pytest.raises(ValueError, match="档案记录损坏"):
        manage.check(directory)


def test_wrong_summary_cannot_match():
    before = {
        "dataset_sha256": "abc",
        "summary": {"count": 10},
        "outputs": {"samples.csv": "1", "comparison.html": "2"},
    }
    with pytest.raises(ValueError, match="统计"):
        manage.compare_results(before, before["outputs"], {"count": 11}, "abc")
    with pytest.raises(ValueError, match="明细"):
        manage.compare_results(before, {"samples.csv": "3"}, before["summary"], "abc")
