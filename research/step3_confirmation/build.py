"""用完整 25 组计算核实旧档，再按物理样本主键核实试点切片。只读。"""

import io
import itertools

import pandas as pd

from research.core import read, require
from src.paths import BARS_DIR, META_DIR, load_contract_specs

from . import study


def upstream():
    files = [META_DIR / "main_contract_map.parquet", META_DIR / "daily_atr.parquet"]
    files.extend(
        BARS_DIR / f"{tf}m" / str(y) / f"{s}.parquet"
        for tf in (30, 60)
        for y in (2025, 2026)
        for s in sorted(load_contract_specs())
    )
    return study.fingerprint(files)


def rebuild(cfg, data):
    sel = cfg["selection"]
    old = read(study.ROOT / "inputs.json")
    require(
        (sel["start"], sel["last_signal"], sel["last_observation"]) == (study.START, study.END, study.LAST),
        "交易日范围与原研究不同",
    )
    require(
        (
            sel["history_start"],
            sel["daily_lookback"],
            sel["hourly_lookback"],
            sel["selection_atr_width"],
            sel["ticks"],
            sel["reference"],
        )
        == ("20250102", 60, 80, 0.20, "positive_volume", "previous_15:00"),
        "冻结选样条件与原 25 组研究不同",
    )
    require(
        sorted(sorted(g) for g in sel["groups"].values()) == sorted(study.groups_of(load_contract_specs())),
        "板块成员与原研究不同",
    )
    daily = pd.read_parquet(META_DIR / "daily_atr.parquet", columns=["trade_date"])
    days = sorted(x for x in daily.trade_date.unique() if sel["history_start"] <= x <= study.LAST)
    expected = {
        d: int(len(pd.bdate_range(prev, d)) == 2) for prev, d in itertools.pairwise(days) if d >= study.START
    }
    sessions = {r["date"]: int(r["night"]) for r in data["calendar.csv"]}
    require(sessions == expected, "冻结夜盘安排和日线交易日历不符")
    before = upstream()
    trace, version, tables = study.generate(sel, sessions)
    require(before == version["parquet_digest"] == upstream(), "执行期间上游行情变化")
    for k in ("zip_digest_by_date_contract_crc_size", "main", "mixed_times", "mixed_dates"):
        require(old[k] == version[k], f"25 组上游复核差异 {k}")
    for name, table in tables.items():
        # 两列 prior_* 来自旧手册，仅作历史参照，不能进入选样。
        previous = pd.read_csv(study.ROOT / f"{name}.csv", dtype=str, keep_default_na=False)
        if name == "samples":
            previous = previous.drop(columns=["prior_push", "prior_pool"])
        current = pd.read_csv(
            io.StringIO(table.to_csv(index=False, float_format="%.10g")), dtype=str, keep_default_na=False
        )
        pd.testing.assert_frame_equal(previous, current)
    for name, key in (
        ("bars", "bars"),
        ("membership", "membership"),
        ("pushes", "pushes"),
        ("cycles", "ends"),
    ):
        fixed = data[name + ".csv"]
        generated = pd.DataFrame(trace[key], columns=list(fixed[0])).to_csv(
            index=False, float_format="%.10g", lineterminator="\n"
        )
        records = pd.read_csv(io.StringIO(generated), dtype=str, keep_default_na=False)
        require(
            sorted(map(tuple, records.values)) == sorted(tuple(r.values()) for r in fixed),
            f"重建和冻结数据不同 {name}",
        )
    return {
        "pairs": len(tables["samples"]),
        "entries": len(tables["entries"]),
        "slices": {k: len(v) for k, v in data.items()},
        "parquet_version_matched": before == old["parquet_digest"],
    }
