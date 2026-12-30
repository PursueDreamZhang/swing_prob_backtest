"""从全量入池和成交快照重建待确认及同板块分歧的板块日。"""

import io

import pandas as pd

from research.core import BASE, encode, read, require, rows
from research.step3_confirmation import study
from research.step3_confirmation.build import upstream
from src.paths import META_DIR, load_contract_specs


def extract(sel, data):
    parent = read(BASE / "datasets/DS-S3-011-002/dataset.json")["selection"]
    parent.pop("fractal_k")
    require(
        sel == dict(parent, daily_k=list(range(1, 6)), hourly_k=list(range(1, 6))),
        "行情、窗口或分形选择变化，需重新选样",
    )
    old = read(study.ROOT / "inputs.json")
    before = upstream()
    require(before == old["parquet_digest"], "聚合版本已变")
    calendar = {r["date"]: int(r["night"]) for r in data["calendar.csv"]}
    specs = load_contract_specs()
    main = pd.read_parquet(META_DIR / "main_contract_map.parquet")
    atr = pd.read_parquet(META_DIR / "daily_atr.parquet")
    ticks, digest = study.transactions(main, specs)
    require(digest == old["zip_digest_by_date_contract_crc_size"], "成交快照来源变化")
    pending = [
        r for r in data["entries.csv"] if r["representative"] == "True" and r["confirmed"] == "False"
    ]
    required = {(r["day"], specs[r["sym"]].sector) for r in pending + data["mixed.csv"]}
    # 只存关联板块日。入池、窗口与分歧仍从全市场重算后与原表逐行比较。
    trace = {"pair": None, "slots": sel["night_slots"], "required": required, "bars": []}
    pool, _ = study.admissions(main, atr, specs, ticks, trace)
    board = study.compare_market(main, atr, specs, ticks, calendar, trace)
    universe = {s for group in sel["groups"].values() for s in group}
    first, mixed = study.study(pool, board, ticks, universe)
    triggers = study.check_signals(board, pool, universe)
    for file, df in [("entries.csv", first), ("mixed.csv", mixed), ("signals.csv", triggers)]:
        ref = pd.read_csv(io.BytesIO(encode(data[file])), dtype=str, keep_default_na=False)
        new = pd.read_csv(
            io.StringIO(df.to_csv(index=False, float_format="%.10g")), dtype=str, keep_default_na=False
        )
        pd.testing.assert_frame_equal(ref[list(new)], new)
    cols = ["date", "sector", "symbol", "contract", "slot", "reference", "open", "high", "low", "close"]
    prices = pd.DataFrame(trace["bars"], columns=cols)
    rates = atr.set_index(["trade_date", "symbol"]).weekly_rel_atr
    prices["rel"] = [rates.at[r.date, r.symbol] for r in prices.itertuples()]
    slots = prices[["date", "contract", "slot"]].set_axis(["day", "inst", "ix"], axis=1)
    live = pool.merge(slots, validate="many_to_one")[["pid", "day", "ix", "nth", "extreme2", "turn2"]]
    require(before == upstream(), "重建过程中聚合行情变化")
    return {
        name: rows(df.to_csv(index=False, float_format="%.15g", lineterminator="\n").encode())
        for name, df in [("quotes.csv", prices), ("live.csv", live)]
    }


def rebuild(cfg, data):
    rebuilt = extract(cfg["selection"], data)
    for name, table in rebuilt.items():
        require(table == data[name], f"重建差异 {name}")
    return {name: len(table) for name, table in rebuilt.items()}
