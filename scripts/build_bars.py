"""CLI：生成每日主力/ATR元数据与 3m/5m/30m/60m 分钟 K 线 Parquet。"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.atr_and_universe import build_daily_meta, previous_main_closes, select_feasible_symbols
from src.paths import BARS_DIR, META_DIR, load_contract_specs
from src.tick_aggregator import build_bars_for_year


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="聚合期货 Tick 为多周期分钟 K 线与每日元数据")
    parser.add_argument("--years", default="2026", help="逗号分隔年份，例如 2026 或 2025,2026")
    parser.add_argument(
        "--symbols",
        default="ALL",
        help="品种选择：FEASIBLE_10W | ALL | 逗号分隔列表(如 RB,MA,FG)",
    )
    parser.add_argument("--capital", type=float, default=100_000.0, help="用于 FEASIBLE_10W 筛选的资金规模")
    parser.add_argument("--workers", type=int, default=6, help="并发进程数")
    parser.add_argument("--all-contracts", action="store_true", help="聚合全部活跃月度合约（默认保留昨主力、当日主力和次主力，并补齐换月前历史）")
    return parser.parse_args()


def main() -> None:
    t0 = time.time()
    args = parse_args()
    years = [int(y.strip()) for y in args.years.split(",") if y.strip()]
    specs = load_contract_specs()

    print(f"[1/3] 构建 {years} 每日主力合约映射与文华26周期相对ATR -> {META_DIR}")
    main_map_df, atr_df = build_daily_meta(years=years, specs=specs)
    print(f"      main_contract_map: {len(main_map_df)} 行 | daily_atr: {len(atr_df)} 行")

    if args.symbols.upper() == "ALL":
        target_symbols = set(specs.keys())
    elif args.symbols.upper() == "FEASIBLE_10W":
        # 仅用于缩小聚合范围。给定档位下用最低有效昨收取各日准入名单的并集。
        prices = previous_main_closes(main_map_df)
        prices = prices[prices.index.str[:4].astype(int).isin(years)]
        min_prices = prices.where(prices > 0).min().to_dict()
        feasible = select_feasible_symbols(specs, min_prices, equity_base=args.capital)
        target_symbols = set(feasible["symbol"].tolist())
        print(f"[2/3] {args.capital:,.0f} 元档位下至少有一天通过资金准入的品种共 {len(target_symbols)} 个:")
        print("      " + ", ".join(sorted(target_symbols)))
    else:
        target_symbols = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}

    for year in years:
        t_y = time.time()
        print(f"[3/3] 聚合 {year} 年 Tick -> 3m/5m/30m/60m Parquet ({BARS_DIR}) ...")
        counts = build_bars_for_year(
            year=year,
            specs=specs,
            target_symbols=target_symbols,
            main_map_df=main_map_df,
            only_main_and_second=not args.all_contracts,
            workers=args.workers,
        )
        total_5m = sum(counts.values())
        print(f"      {year} 完成: {len(counts)} 个品种落盘, 5m K线共 {total_5m:,} 根, 耗时 {time.time() - t_y:.1f}s")

    print(f"全部完成，总耗时 {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
