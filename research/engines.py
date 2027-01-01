"""实验的文件、指标和归档校验。仅读取保存的表，不导入或运行分析代码。"""

from collections import Counter
import csv
from io import StringIO
from operator import itemgetter

from .core import group_rows, require

TIME = ("sector", "day", "ix", "sg")
EXIT = ["src/__init__.py", "src/paths.py", "src/exit_engine.py"]
TURN = "research/step3_confirmation/"


def _confirmation(tables, s):
    primary, timeline, retests = (tables[k] for k in ("primary.csv", "timeline.csv", "retests.csv"))
    outcomes = Counter(r["outcome"] for r in primary if r["outcome"])
    require(len(primary) == s["controls"]["pushes"] and Counter(r["state"] for r in primary) == s["distribution"]
            and outcomes == s["outcomes"] and sum(outcomes.values()) == s["first_interval"],
            "primary.csv 与首轮统计不符")
    comparable = {(r["push"], r["stamp"], r["cycle"]) for r in timeline if r["state"] not in {"off", "no_window"}}
    extra = {(r["push"], r["stamp"], r["cycle"]) for r in s["extra"]}
    require(len(comparable) == s["observations"] and extra <= comparable
            and len({k[0] for k in comparable}) == s["all_intervals"] == s["first_interval"] + len(extra),
            "timeline.csv 与观察时点或跨轮统计不符")
    require(Counter(r["outcome"] for r in retests) == s["retests"], "retests.csv 与回试统计不符")


def _cases(tables, s):
    members, pairs = tables["members.csv"], tables["duels.csv"]
    require(Counter(r["end"] for r in tables["first.csv"]) == s["pool"], "first.csv 与推动统计不符")
    slots = set(map(itemgetter(*TIME), members))
    require(len(slots) == s["slot_count"] and len({r["day"] for r in members}) == s["days"]
            and len(group_rows(members, (*TIME, "pair"))) == s["by_parameter"], "members.csv 时点统计不符")
    require(set(map(itemgetter(*TIME), tables["board.csv"])) == slots, "board.csv 的截面不完整")
    require(len(pairs) == s["unique_pairs"] and set(map(itemgetter(*TIME), pairs)) == slots
            and Counter(r["end"] for r in pairs) == s["mixed"]["end"], "duels.csv 与配对统计不符")
    actual = {f"fills_{status}": Counter(r["exit_reason"] for r in group)
              for (status,), group in group_rows(tables["fills.csv"], ["status"]).items()}
    require(actual == {k: v for k, v in s.items() if k.startswith("fills_")}, "fills.csv 与成交统计不符")


def _exits(tables, s):
    trades = tables["trades.csv"]
    require(s["controls"] == dict(signals=len(group_rows(trades, ["scheme", "fill_id"])),
                                  fills=len({r["fill_id"] for r in trades}), scenarios=len(trades)),
            "trades.csv 与信号、成交或情形总数不符")
    groups = group_rows(trades, ["scheme", "be_rule"])
    require(groups.keys() == {(k, r) for k, rules in s["by_scheme"].items() for r in rules}, "方案范围不符")
    for (scheme, rule), group in groups.items():
        stats = s["by_scheme"][scheme][rule]
        require(len(group) == stats["count"] and round(sum(float(r["net_pnl"]) for r in group), 2) == stats["net_pnl"],
                "trades.csv 与方案汇总不符")


# 每张表声明唯一键和统计所需列。计算特有的逐样本核对仍由各实验负责。
ENGINES = {
    "step3_confirmation": {
        "title": "转向确认 · 第二版",
        "metrics": (("首日首轮", "first_interval"), ("全部轮次", "all_intervals")),
        "tables": {
            "primary.csv": (("push",), ("compare", "state", "outcome", "observed_to", "confirmed_at", "wait_bars")),
            "timeline.csv": (("push", "stamp"), ("cycle", "state")),
            "retests.csv": (("push", "stamp"), ("outcome",)),
        },
        "validate": _confirmation,
        "extra": {
            "calculation": [TURN + "window.py"],
            "presentation": ["research/interactive/meal-retest-window.html"],
            "rebuild": [TURN + "study.py", *EXIT],
            "reference": [TURN + k for k in ("inputs.json", "samples.csv", "entries.csv", "mixed.csv", "signals.csv")],
        },
        "tests": ["tests/test_research.py"],
    },
    "step3_cases": {
        "title": "同板块转向与候选取舍",
        "metrics": (("分歧时点", "slot_count"), ("去重配对", "unique_pairs")),
        "tables": {
            "first.csv": (("pid",), ("inst", "status", "end")),
            "board.csv": ((*TIME, "inst"), ("status", "close")),
            "members.csv": (("pid", "day", "ix"), ("sector", "sg", "pair", "inst")),
            "duels.csv": ((*TIME, "confirmed", "pending"), ("end", "sources")),
            "fills.csv": (("instrument_id", "direction", "entry_date", "entry_time", "entry_price"),
                          ("status", "exit_reason")),
        },
        "validate": _cases,
        "extra": {
            "calculation": [TURN + "analysis.py", TURN + "window.py"],
            "rebuild": [TURN + "build.py", TURN + "study.py", TURN + "inputs.json",
                        "research/datasets/DS-S3-011-002/dataset.json", *EXIT],
        },
        "tests": ["tests/test_step3_cases.py"],
    },
    "breakeven": {
        "title": "推平保时点",
        "metrics": (("去重成交", "fills"), ("情形", "scenarios")),
        "metric_group": "controls",
        "tables": {"trades.csv": (("scheme", "fill_id", "be_rule"), ("net_pnl", "known_by_date"))},
        "validate": _exits,
        "extra": {
            "calculation": EXIT,
            "rebuild": ["scripts/run_fill_exits.py", "output/entry_fills.csv"],
            "reference": ["output/breakeven_trades.csv"],
        },
        "tests": ["tests/test_research.py", "tests/test_exit_engine.py", "tests/test_fill_exits.py",
                  "scripts/compare_breakeven.py"],
    },
}


def verify_details(spec, result, directory):
    engine = ENGINES.get(spec.get("engine"))
    if engine is None:
        return
    tables = {}
    try:
        for name, (key, values) in engine["tables"].items():
            require(name in result["outputs"], f"未登记明细 {name}")
            reader = csv.DictReader(StringIO((directory / name).read_text(encoding="utf-8-sig")), strict=True)
            cols = reader.fieldnames or []
            require(set(key + values) <= set(cols) and len(cols) == len(set(cols)), f"{name} 表头缺列或重复")
            data = tables[name] = list(reader)
            require(all(None not in r and None not in r.values() and all(r[k].strip() for k in key)
                        for r in data), f"{name} 行缺列、越列或键为空")
            require(len(group_rows(data, key)) == len(data), f"{name} 主键重复")
        summary = result["summary"]
        if "controls" in spec:
            require(spec["controls"] == summary["controls"], "摘要与实验控制总数不符")
        engine["validate"](tables, summary)
    except (KeyError, TypeError, AttributeError, csv.Error) as exc:
        raise ValueError(f"明细或摘要结构不完整 · {exc}") from exc
