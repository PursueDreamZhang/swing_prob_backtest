"""Step 3 同向真实入池组合、无前视及观察截止。"""

from copy import deepcopy

import pytest

from research import manage
from research.core import encode, rows
from research.step3_cases import analysis, audit, report

CFG, META, DATA = manage.inputs(manage.EXPERIMENTS / "E-S3-011-003")


@pytest.fixture(scope="module")
def tables():
    return {k: rows(encode(v)) for k, v in analysis.evaluate(CFG, DATA).items()}


def test_by_parameter_not_by_union(tables):
    scenes = report.cases(tables)
    oil = [s for s in scenes if s["day"] == "20251204" and s["time"] == "10:00"]
    assert {tuple(sorted(s["outcomes"])) for s in oil} == {
        ("BU2601", "FU2601"),
        ("FU2601", "LU2602"),
        ("FU2601", "LU2602", "SC2601"),
    }
    assert all(len(s["board"]) == 5 for s in oil)
    assert len({(s["day"], s["ix"], s["sign"], s["board"][0]["sector"]) for s in scenes}) == 30
    summary = audit.audit(CFG, DATA, tables)
    assert sum(summary["pool"].values()) == 430
    assert summary["unique_pairs"] == 32


def test_no_forward_input_at_choice(tables):
    d, slot, sector = "20251204", 15, "BU/FU/LU/PG/SC"
    states, tape, _ = analysis.history(CFG, DATA)
    short = {k: {i: q for i, q in s.items() if i <= slot} for k, s in tape.items() if k[0] == d}
    frames = {
        i: {inst[:-4]: q[i] for (day, inst), q in short.items() if inst[:-4] in sector.split("/")}
        for i in [0, 1, 2, 3, 12, 13, 14, 15]
    }
    from research.step3_confirmation.window import windows

    for t, s, state in windows(frames, sector.split("/"), -1):
        inst = frames[t][s]["contract"]
        assert state == states[d, t, inst, -1]
    visible = analysis.visible([(sector, d, str(slot), "-1")], states, short)
    assert rows(encode(visible)) == [
        r for r in tables["board.csv"] if r["day"] == d and r["ix"] == str(slot)
    ]
    assert all("next_close" not in r and "end_time" not in r for r in visible)


def test_same_round_precedes_confirmation(tables):
    outcomes = {r["pid"]: r for r in tables["first.csv"]}
    assert outcomes["5143"]["end"] == "left" and outcomes["5143"]["end_time"] == "10:45"
    assert outcomes["7394"]["end_time"] == "14:45" and outcomes["7394"]["bars"] == "3"
    assert outcomes["2884"]["end_time"] == "10:45"
    states, tape, live = analysis.history(CFG, deepcopy(DATA))
    cotton = next(r for r in DATA["entries.csv"] if r["pid"] == "2884")
    # 同时已属新轮次时，即使此根确认也不得算回旧轮。
    live["2884", "20260106", 14]["nth"] = "2"
    result = analysis.observe(cotton, states, tape, live)
    assert result["end"] == "left"
    fuel = next(r for r in tables["duels.csv"] if r["pending"] == "FU2601" and r["time"] == "11:15")
    assert (fuel["end"], fuel["lost_at"]) == ("day_end", "13:45")
    assert all(not r["ahead_2"] for r in tables["duels.csv"] if r["time"] in {"14:15", "14:45"})


def test_missing_pair_rejected(tables):
    bad = deepcopy(tables)
    bad["duels.csv"].pop()
    with pytest.raises(ValueError, match="同参数配对"):
        audit.audit(CFG, DATA, bad)


def test_full_board_required():
    data = {**DATA, "quotes.csv": DATA["quotes.csv"][1:]}
    with pytest.raises(ValueError, match="成员"):
        analysis.history(CFG, data)
