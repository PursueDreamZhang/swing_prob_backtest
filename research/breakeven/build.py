"""按原穿价取入场余段及四个方案需要的 5m 行情，截止时间由引擎确定。"""

from dataclasses import asdict

import pandas as pd

from research.core import require, rows
from scripts.run_fill_exits import _holding_bars, prepare_fill
from src.exit_engine import simulate_trade
from src.paths import META_DIR, PROJECT_ROOT, load_contract_specs

from .analysis import identity, plan_for

COLUMNS = [
    "trade_date",
    "bar_time",
    "is_day",
    "bar_bucket",
    "open",
    "high",
    "low",
    "close",
    "upper_limit",
    "lower_limit",
]


def extract(selection):
    source = pd.read_csv(PROJECT_ROOT / selection["source"], dtype={"entry_date": str})
    atr = pd.read_parquet(META_DIR / "daily_atr.parquet")
    days = pd.Index(sorted(atr.trade_date.unique()))
    source["fill_id"] = [identity(x) for x in source.itertuples()]
    stop = atr.set_index(["trade_date", "symbol"]).stop_pct
    source["stop_pct"] = [stop.at[r.entry_date, r.symbol] for r in source.itertuples()]
    specs = load_contract_specs()
    paths = []
    for r in source.drop_duplicates("fill_id").itertuples():
        spec = specs[r.symbol]
        plans = [plan_for(selection, r, spec, t) for t in selection["rules"].values()]
        for bars in _holding_bars(spec, r.instrument_id, days[days >= r.entry_date]):
            frame, ticks = prepare_fill(bars, plans[0][1], spec, r.entry_date, r.entry_time, r.cross_price)
            trades = [simulate_trade(frame, 0, p, spec, c, tick_loader=ticks) for c, p in plans]
            if any(x.exit_reason == "contract_expiry" for x in trades):
                continue
            if any(x.used_tick_adjudication for x in trades):
                raise ValueError(f"{r.fill_id} 需要另行冻结歧义成交证据")
            part = frame.loc[1 : max(x.bars_held for x in trades), COLUMNS].copy()
            part.insert(0, "fill_id", r.fill_id)
            paths.append(part)
            break
        else:
            raise ValueError(f"行情未覆盖全部方案 {r.fill_id}")
    spec_frame = pd.DataFrame([asdict(specs[s]) for s in sorted(source.symbol.unique())])
    return {
        name: data.to_csv(index=False, float_format="%.12g", lineterminator="\n").encode()
        for name, data in [
            ("signals.csv", source),
            ("paths.csv", pd.concat(paths)),
            ("specs.csv", spec_frame),
        ]
    }


def rebuild(cfg, data):
    source = extract(cfg["selection"])
    for k, content in source.items():
        require(rows(content) == data[k], f"重建和冻结数据不同 {k}")
    return {k: len(v) for k, v in data.items()}
