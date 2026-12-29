"""在同一批穿价成交上逐笔比较四种平保规则。"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.run_fill_exits import run, summarize
from src.exit_engine import AccountConfig
from src.paths import OUTPUT_REPORT_DIR


def compare(fills: pd.DataFrame) -> pd.DataFrame:
    trials = {}
    for rule, trigger in (("off", None), ("0.5R", 0.5), ("1R", 1.0), ("1.5R", 1.5)):
        trades = run(fills, AccountConfig(breakeven_trigger_r=trigger))
        trials[rule] = trades.astype({"be_trigger_price": float})

    # 每次回放与原清单逐行对应，保留不同方案对同一笔成交的归属。
    for rule, trades in trials.items():
        trades.insert(1, "be_rule", rule)
        trades["delta_vs_1r"] = (trades.net_pnl - trials["1R"].net_pnl).round(2)
    return pd.concat(trials.values()).sort_index(kind="stable", ignore_index=True)


if __name__ == "__main__":
    fills = pd.read_csv(OUTPUT_REPORT_DIR / "entry_fills.csv", dtype={"entry_date": str})
    comparison = compare(fills)
    comparison.to_csv(OUTPUT_REPORT_DIR / "breakeven_trades.csv", index=False, encoding="utf-8-sig")
    summary = pd.concat([
        summarize(group).assign(be_rule=rule)
        for rule, group in comparison.groupby("be_rule", sort=False)
    ])
    print(summary.sort_values("scheme", kind="stable").round(4).to_string(index=False))
