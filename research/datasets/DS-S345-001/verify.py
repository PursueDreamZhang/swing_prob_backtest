"""从两套历史明细复核跨阶段关联。只读项目 CSV，不读取行情。"""

import csv
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BOARD = ROOT / "research/step3_confirmation"
PUSH = "inst sg b_day b_60m_end B e_day e_30m_end E"
SIGNAL = "instrument_id direction entry_date signal_time entry_price"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def key(row, fields):
    return tuple(row[k] for k in fields.split())


def clock(value):
    h, m = map(int, value[:5].split(":"))
    return (h + 4) % 24 * 60 + m


def windows(entries):
    eligible = sorted(
        (x for x in entries if x["scope"] == "included"),
        key=lambda x: (x["day"], int(x["ix"]), x["pair"]),
    )
    first = {}
    for x in eligible:
        first.setdefault(key(x, PUSH), x["pid"])
    assert len(eligible) == 1997 and len(first) == 430
    selected = {x["pid"] for x in entries if x["representative"] == "True"}
    assert selected == set(first.values())
    assert all(x["pid"] in selected for x in entries if x["alt_representative"] == "True")
    fields = (
        f"pid pair {PUSH} first_time sector day time status confirm_after wait_time "
        "second_ix move_2 break_own_2 break_E_2 alt_representative alt_time alt_status "
        "alt_wait_time alt_move_2 alt_break_own_2 edge extreme2 close room early_cross trade_price limit"
    )
    return [{k: x[k] for k in fields.split()} for x in entries if x["pid"] in selected]


def sources(entries):
    pool = defaultdict(list)
    for x in entries:
        pool[key(x, "pair inst sg first_day")].append(x)
    signals = rows(HERE.parent / "DS-EXIT-001-001/signals.csv")
    states = rows(BOARD / "signals.csv")
    for x in states:
        x["scheme"] = x["micro_scheme"]
    by_id = {key(x, "scheme " + SIGNAL): x for x in states}
    assert len(by_id) == len(states) == len(signals) == 43
    assert set(by_id) == {key(a, "scheme " + SIGNAL) for a in signals}
    for a in signals:
        state = by_id[key(a, "scheme " + SIGNAL)]
        assert key(a, "entry_time source_pairs") == key(state, "entry_time source_pairs")
        assert int(a["direction"]) * (Decimal(a["entry_price"]) - Decimal(a["cross_price"])) > 0
        for pair in a["source_pairs"].split("|"):
            (x,) = pool[(pair, *key(a, "instrument_id direction entry_date"))]
            assert clock(x["first_time"]) <= clock(a["signal_time"])
            if not x["time"]:
                when = "范围外"
                assert x["scope"] == state["status"] == "outside_groups"
            elif clock(x["time"]) > clock(a["signal_time"]):
                when = "信号后才可比"
                assert state["status"] == "no_window"
            else:
                when = "信号时已有窗口"
                assert clock(x["time"]) <= clock(state["time"]) <= clock(a["signal_time"])
            yield {
                **{
                    k: a[k] for k in ("scheme period micro_k point " + SIGNAL + " entry_time fill_id").split()
                },
                "pair": pair,
                **{
                    k: x[k]
                    for k in [
                        "pid",
                        "b_day",
                        "b_60m_end",
                        "B",
                        "e_day",
                        "e_30m_end",
                        "E",
                        "first_time",
                        "scope",
                    ]
                },
                "first_comparable": x["time"],
                "at_signal": when,
                "last_window": state["time"],
                "signal_status": state["status"],
            }


def check():
    entries = rows(BOARD / "entries.csv")
    assert len(entries) == len({x["pid"] for x in entries}) == 3025
    current = windows(entries)
    assert current == rows(HERE / "windows.csv")
    assert Counter(x["room"] for x in current) == {"margin": 171, "no_room": 166, "room": 93}
    early = [x for x in current if x["early_cross"]]
    assert len(early) == 13 and len({key(x, "inst sg day early_cross limit") for x in early}) == 12
    inputs = rows(ROOT / "output/entry_fills.csv")
    frozen = rows(HERE.parent / "DS-EXIT-001-001/signals.csv")
    trades = rows(ROOT / "output/fill_trades.csv")
    rules = rows(ROOT / "output/breakeven_trades.csv")
    assert len(rules) == 172
    for a, b, c in zip(inputs, frozen, trades, strict=True):
        for k, v in a.items():
            assert v == c[k]
            if k in {"cross_price", "entry_price"}:
                assert Decimal(v) == Decimal(b[k])
            else:
                assert v == b[k]
        assert b["stop_pct"] == c["stop_pct"]
        versions = [x for x in rules if key(x, "scheme " + SIGNAL) == key(a, "scheme " + SIGNAL)]
        assert len(versions) == 4 and {x["be_rule"] for x in versions} == {"off", "0.5R", "1R", "1.5R"}
        baseline = next(x for x in versions if x["be_rule"] == "1R")
        assert all(baseline[k] == v for k, v in c.items())
    links = list(sources(entries))
    assert links == rows(HERE / "sources.csv")
    assert Counter(x["at_signal"] for x in links) == {"范围外": 42, "信号后才可比": 30, "信号时已有窗口": 101}
    assert len({key(x, SIGNAL) for x in links}) == 31 and len({x["fill_id"] for x in links}) == 28
    print("430 段首次可比，173 条候选关联，31 个信号，28 笔去重模拟成交")


if __name__ == "__main__":
    check()
