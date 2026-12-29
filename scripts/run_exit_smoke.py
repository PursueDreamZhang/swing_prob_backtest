"""CLI：使用极简零指标裸K基准信号跑通机械出场引擎并对比过线回破 vs 普通限价。"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.atr_and_universe import previous_main_closes, select_feasible_symbols
from src.exit_engine import AccountConfig, StepAccountTracker, TradeResult, build_trade_plan, calc_side_fee, simulate_trade
from src.paths import BARS_DIR, META_DIR, OUTPUT_REPORT_DIR, load_contract_specs
from src.tick_aggregator import load_contract_ticks


def _build_tick_loader(specs):
    cache: dict[tuple[str, str], pd.DataFrame] = {}

    def loader(trade_date: str, instrument_id: str, is_day: int, bar_bucket: int) -> pd.DataFrame:
        key = (trade_date, instrument_id)
        if key not in cache:
            sym = "".join(ch for ch in instrument_id if ch.isalpha()).upper()
            night_end = specs[sym].night_end if sym in specs else None
            cache[key] = load_contract_ticks(trade_date, instrument_id, night_end)
        day_ticks = cache[key]
        if day_ticks.empty:
            return day_ticks
        return day_ticks[(day_ticks["is_day"] == is_day) & (day_ticks["sess_idx"] // 5 == bar_bucket)]

    return loader


def _generate_baseline_signals(
    year: int,
    atr_df: pd.DataFrame,
    main_map_df: pd.DataFrame,
    specs: dict,
) -> list[dict]:
    """极简零指标裸K基准信号：日线位于近20日高低中轴同侧 + 60m回调后突破前3根高/低点。"""
    signals: list[dict] = []
    # 日线近20日中轴判断大势
    atr_sorted = atr_df.sort_values(["symbol", "trade_date"]).copy()
    atr_sorted["hi20"] = atr_sorted.groupby("symbol")["high"].transform(lambda s: s.rolling(20, min_periods=10).max().shift(1))
    atr_sorted["lo20"] = atr_sorted.groupby("symbol")["low"].transform(lambda s: s.rolling(20, min_periods=10).min().shift(1))
    atr_sorted["mid20"] = (atr_sorted["hi20"] + atr_sorted["lo20"]) / 2.0
    atr_sorted["prev_close"] = atr_sorted.groupby("symbol")["close"].shift(1)
    atr_lookup = {
        (r.trade_date, r.symbol): (r.prev_close, r.mid20, r.stop_pct)
        for r in atr_sorted.itertuples(index=False)
    }
    main_lookup = {
        (r.trade_date, r.symbol): r.prev_main_contract
        for r in main_map_df.itertuples(index=False)
    }

    dir_60m = BARS_DIR / "60m" / str(year)
    for pq in sorted(dir_60m.glob("*.parquet")):
        sym = pq.stem.upper()
        if sym not in specs:
            continue
        df60 = pd.read_parquet(pq)
        # 使用盘前锁定的真实合约和当周止损档位。
        for td, grp in df60.groupby("trade_date", sort=False):
            main_c = main_lookup.get((td, sym))
            atr_info = atr_lookup.get((td, sym))
            if not main_c or not atr_info:
                continue
            prev_c, mid20, stop_pct = atr_info
            if np.isnan(prev_c) or np.isnan(mid20) or np.isnan(stop_pct):
                continue
            trend_dir = 1 if prev_c > mid20 else -1
            sub = grp[grp["instrument_id"] == main_c].reset_index(drop=True)
            if len(sub) < 4:
                continue
            # 找当日第一个60m顺势回转突破（前面回踩低点抬高或高点下移后突破前3根）
            for i in range(3, len(sub)):
                prev3 = sub.iloc[i - 3 : i]
                cur = sub.iloc[i]
                if trend_dir == 1 and cur["close"] > prev3["high"].max() and prev3["low"].iloc[-1] >= prev3["low"].iloc[0]:
                    signals.append({"trade_date": td, "bar_time": cur["bar_time"], "is_day": int(cur["is_day"]), "bar_bucket": int(cur["bar_bucket"]), "symbol": sym, "instrument_id": main_c, "direction": 1, "stop_pct": float(stop_pct)})
                    break
                if trend_dir == -1 and cur["close"] < prev3["low"].min() and prev3["high"].iloc[-1] <= prev3["high"].iloc[0]:
                    signals.append({"trade_date": td, "bar_time": cur["bar_time"], "is_day": int(cur["is_day"]), "bar_bucket": int(cur["bar_bucket"]), "symbol": sym, "instrument_id": main_c, "direction": -1, "stop_pct": float(stop_pct)})
                    break

    signals.sort(key=lambda x: (x["trade_date"], x["is_day"], x["bar_bucket"], x["symbol"]))
    return signals


def run_mode(year: int, tp_gap_mode: str, capital: float) -> tuple[dict, pd.DataFrame]:
    specs = load_contract_specs()
    atr_df = pd.read_parquet(META_DIR / "daily_atr.parquet")
    main_map_df = pd.read_parquet(META_DIR / "main_contract_map.parquet")
    atr_df = atr_df[atr_df["trade_date"].str.startswith(str(year))].copy()
    prev_closes = previous_main_closes(main_map_df).reindex(sorted(atr_df["trade_date"].unique()))
    main_map_df = main_map_df[main_map_df["trade_date"].str.startswith(str(year))].copy()

    signals_by_date: dict[str, list[dict]] = defaultdict(list)
    for sig in _generate_baseline_signals(year, atr_df, main_map_df, specs):
        signals_by_date[sig["trade_date"]].append(sig)
    cfg = AccountConfig(initial_capital=capital, tp_gap_mode=tp_gap_mode)
    tracker = StepAccountTracker(cfg)
    tick_loader = _build_tick_loader(specs)

    bars5_cache: dict[tuple[str, str], pd.DataFrame] = {}
    for pq in sorted((BARS_DIR / "5m" / str(year)).glob("*.parquet")):
        sym = pq.stem.upper()
        df5 = pd.read_parquet(pq)
        for inst, sub in df5.groupby("instrument_id", sort=False):
            bars5_cache[(sym, inst)] = sub.set_index(["trade_date", "is_day", "bar_bucket"], drop=False).sort_index()

    active: dict[str, tuple[TradeResult, int]] = {}
    results: list[TradeResult] = []
    realized = capital
    peak_live = capital
    max_dd_pct = 0.0

    def account_at(cutoff: tuple) -> tuple[float, float]:
        """按已收盘的 5m 行情估算权益和保证金。到平仓时才结转整笔净盈亏。"""
        nonlocal realized
        floating = position_margin = 0.0
        for sym, (trade, exit_idx) in list(active.items()):
            bars = bars5_cache[(sym, trade.instrument_id)]
            idx = bars.index.get_slice_bound(cutoff, "right") - 1
            if idx >= exit_idx:
                realized += trade.net_pnl
                del active[sym]
                continue
            spec = specs[sym]
            price = float(bars["close"].iat[idx])
            units = trade.lots * spec.multiplier
            floating += (price - trade.entry_price) * trade.direction * units
            floating -= calc_side_fee(spec, trade.entry_price, trade.lots) + cfg.slippage_ticks * spec.tick_size * units
            position_margin += spec.margin_per_lot(price) * trade.lots
        return round(realized + floating, 2), position_margin

    for td, prices in prev_closes.iterrows():
        budget = tracker.current_budget()
        eligible = select_feasible_symbols(specs, prices.to_dict(), tracker.equity_base, cfg.per_symbol_ratio)
        eligible_symbols = set(eligible["symbol"])
        for sig in signals_by_date[td]:
            sym, inst, direction = sig["symbol"], sig["instrument_id"], sig["direction"]
            inst_bars = bars5_cache.get((sym, inst))
            if sym not in eligible_symbols or inst_bars is None:
                continue
            # 同一交易日先夜盘再日盘，60m 信号只使用对应时段内最后一根 5m 收盘价。
            first = sig["bar_bucket"] * 12
            cutoff = (td, sig["is_day"], first + 11)
            start, end = inst_bars.index.slice_locs((td, sig["is_day"], first), cutoff)
            if start == end or end == len(inst_bars):
                continue
            entry_idx = end - 1
            spec = specs[sym]
            equity, used = account_at(cutoff)
            if sym in active or any(
                specs[s].sector == spec.sector and trade.direction == direction
                for s, (trade, _) in active.items()
            ):
                continue
            entry_price = float(inst_bars["close"].iat[entry_idx])
            plan = build_trade_plan(spec, inst, direction, entry_price, sig["stop_pct"], budget, cfg)
            # 占位信号按收盘价立即成交，没有待成交开仓单。
            if plan is None or not cfg.allows_open_margin(
                equity=equity, position_margin=used, pending_margin=0.0, order_margin=plan.used_margin
            ):
                continue
            res = simulate_trade(inst_bars, entry_idx, plan, spec, cfg, tick_loader=tick_loader)
            results.append(res)
            active[sym] = (res, entry_idx + res.bars_held)

        equity, _ = account_at((td,))
        peak_live = max(peak_live, equity)
        max_dd_pct = max(max_dd_pct, (peak_live - equity) / peak_live if peak_live > 0 else 0.0)
        tracker.update_end_of_day(equity)

    res_df = pd.DataFrame([r.__dict__ for r in results])
    if res_df.empty:
        return {"mode": tp_gap_mode, "trades": 0}, res_df

    n = len(res_df)
    wins = int((res_df["net_pnl"] > 0).sum())
    be_stops = int((res_df["exit_reason"] == "breakeven_stop").sum())
    tps = int(res_df["exit_reason"].isin(["take_profit", "take_profit_gap", "tp_gap_pullback", "tp_double"]).sum())
    losses = int(res_df["exit_reason"].isin(["stop_loss", "stop_loss_gap"]).sum())
    summary = {
        "mode": tp_gap_mode,
        "trades": n,
        "win_rate_pct": round(wins / n * 100, 2),
        "tp_pct": round(tps / n * 100, 2),
        "be_stop_pct": round(be_stops / n * 100, 2),
        "loss_pct": round(losses / n * 100, 2),
        "avg_r": round(float(res_df["r_multiple"].mean()), 4),
        "avg_net_pnl": round(float(res_df["net_pnl"].mean()), 2),
        "total_net_pnl": round(float(res_df["net_pnl"].sum()), 2),
        "total_fee": round(float(res_df["fee"].sum()), 2),
        "total_slippage": round(float(res_df["slippage_cost"].sum()), 2),
        "max_drawdown_pct": round(max_dd_pct * 100, 2),
        "end_equity": round(equity, 2),
        "tick_adjudications": int(res_df["used_tick_adjudication"].sum()),
    }
    return summary, res_df


def main() -> None:
    parser = argparse.ArgumentParser(description="运行机械出场底座冒烟回测")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--capital", type=float, default=100_000.0)
    args = parser.parse_args()

    OUTPUT_REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summaries = []
    for mode in ("cross_pullback", "limit"):
        s, df = run_mode(args.year, mode, args.capital)
        summaries.append(s)
        out_csv = OUTPUT_REPORT_DIR / f"smoke_trades_{args.year}_{mode}.csv"
        df.to_csv(out_csv, index=False, encoding="utf-8-sig")
        print(f"明细已保存: {out_csv} ({len(df)} 笔)")

    print("\n=== 机械出场底座冒烟对比 (零指标裸K基准信号) ===")
    print(pd.DataFrame(summaries).to_string(index=False))


if __name__ == "__main__":
    main()
