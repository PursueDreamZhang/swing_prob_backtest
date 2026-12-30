"""把已确认穿价的限价单逐笔接入机械出场，按入场方案比较净盈亏。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.exit_engine import (
    AccountConfig,
    TickLoader,
    TradePlan,
    TradeResult,
    build_trade_plan,
    simulate_trade,
)
from src.paths import (
    BARS_DIR,
    META_DIR,
    OUTPUT_REPORT_DIR,
    ContractSpec,
    load_contract_specs,
)
from src.tick_aggregator import aggregate_ticks_df_to_bars, load_contract_ticks


def _traded_ticks(day: str, contract: str, spec: ContractSpec) -> pd.DataFrame:
    ticks = load_contract_ticks(day, contract, spec.night_end)
    if not ticks.empty:
        ticks = ticks[ticks.Volume.gt(ticks.Volume.shift(fill_value=0))]
    if ticks.empty:
        raise ValueError(f"{contract} {day} 缺少增量成交 Tick")
    return ticks


def _holding_bars(spec: ContractSpec, contract: str, days: pd.Index) -> Iterator[pd.DataFrame]:
    """先回放已有的连续行情。若仍持仓，按交易日从原合约 Tick 补到下一次出场判断。"""
    cached = pd.concat(
        pd.read_parquet(path, filters=[("instrument_id", "=", contract), ("trade_date", ">=", days[0])])
        for path in (BARS_DIR / "5m").glob(f"*/{spec.symbol}.parquet") if path.parent.name >= days[0][:4]
    ).sort_values(["trade_date", "is_day", "bar_bucket"])
    daily = {td: group for td, group in cached.groupby("trade_date")}
    parts = []
    for day in days:
        if day in daily:
            parts.append(daily[day])
            continue
        # 退出主力、次主力后，已聚合的 5m 行情可能早于合约结束。
        if parts:
            yield pd.concat(parts, ignore_index=True)
        ticks = _traded_ticks(day, contract, spec)
        bars = aggregate_ticks_df_to_bars(ticks, spec.symbol, contract, day, spec.night_end, (5,))
        parts.append(bars[5])
    yield pd.concat(parts, ignore_index=True)


def prepare_fill(
    bars: pd.DataFrame, plan: TradePlan, spec: ContractSpec,
    day: str, time: str, cross_price: float,
) -> tuple[pd.DataFrame, TickLoader]:
    """从穿价成交这一笔开始检查风险，后续统一用同合约的 5m 行情。"""
    ticks = _traded_ticks(day, plan.instrument_id, spec)
    clock, ms = time.split(".")
    hits = ticks[
        (ticks.UpdateTime == clock) & (ticks.UpdateMillisec == int(ms)) & (ticks.LastPrice == cross_price)
    ]
    if hits.empty or (plan.entry_price - cross_price) * plan.direction <= 0:
        raise ValueError(f"{plan.instrument_id} {day} {time} 无对应穿价成交")
    # 同一毫秒可能有多条同价成交，按原始顺序取第一条。
    hit = hits.iloc[0]
    session, bucket = int(hit.is_day), int(hit.sess_idx) // 5
    tail = ticks[(ticks.index >= hit.name) & (ticks.is_day == session) & (ticks.sess_idx // 5 == bucket)]
    start = bars.index[
        (bars.trade_date == day) & (bars.is_day == session) & (bars.bar_bucket == bucket)
    ].item()

    # 引擎从入场行的下一行检查出场。将成交当根拆为入场时刻和穿价后的剩余行情。
    frame = bars.loc[start:].copy()
    prices = tail.LastPrice
    frame.loc[start, ["open", "high", "low", "close"]] = [
        prices.iloc[0], prices.max(), prices.min(), prices.iloc[-1]
    ]
    frame.loc[start, "bar_time"] = time
    entry = pd.DataFrame([{"trade_date": day, "bar_time": time}])
    frame = pd.concat([entry, frame], ignore_index=True)

    def load_bar(td: str, contract: str, is_day: int, bar_bucket: int) -> pd.DataFrame:
        if (td, is_day, bar_bucket) == (day, session, bucket):
            return tail
        raw = ticks if td == day else _traded_ticks(td, contract, spec)
        part = raw[(raw.is_day == is_day) & (raw.sess_idx // 5 == bar_bucket)]
        if part.empty:
            raise ValueError(f"{contract} {td} {is_day}/{bar_bucket} 缺少歧义 K 线成交")
        return part

    return frame, load_bar


def replay_fill(
    bars: pd.DataFrame, plan: TradePlan, spec: ContractSpec, cfg: AccountConfig,
    day: str, time: str, cross_price: float,
) -> TradeResult:
    frame, load_bar = prepare_fill(bars, plan, spec, day, time, cross_price)
    return simulate_trade(frame, 0, plan, spec, cfg, tick_loader=load_bar)


def run(fills: pd.DataFrame, cfg: AccountConfig | None = None) -> pd.DataFrame:
    if cfg is None:
        cfg = AccountConfig()
    budget = cfg.initial_capital * cfg.per_symbol_ratio
    specs = load_contract_specs()
    atr = pd.read_parquet(META_DIR / "daily_atr.parquet")
    calendar = pd.Index(atr.trade_date.unique()).sort_values()
    stop = atr.set_index(["trade_date", "symbol"]).stop_pct
    rows = []
    for fill in fills.itertuples(index=False):
        day, symbol, contract = fill.entry_date, fill.symbol, fill.instrument_id
        spec = specs[symbol]
        plan = build_trade_plan(
            spec, contract, fill.direction, fill.entry_price, stop.at[(day, symbol)], budget, cfg
        )
        if plan is None:
            raise ValueError(f"{contract} {day} 无法建立交易计划")
        for bars in _holding_bars(spec, contract, calendar[calendar >= day]):
            result = replay_fill(bars, plan, spec, cfg, day, fill.entry_time, fill.cross_price)
            if result.exit_reason != "contract_expiry":
                break
        else:
            raise ValueError(f"{contract} {day} 行情结束时未触发机械出场")
        rows.append({
            **fill._asdict(), "stop_pct": plan.stop_pct, "stop_price": plan.stop_price,
            "be_trigger_price": plan.be_trigger_price, "tp_price": plan.tp_price, **asdict(result),
        })
    return pd.DataFrame(rows).rename(columns={"exit_time": "exit_bar_time"})


def summarize(trades: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for scheme, group in trades.groupby("scheme"):
        pnl = group.net_pnl
        wins, losses = pnl[pnl > 0], pnl[pnl < 0]
        rows.append({
            "scheme": scheme, "trades": len(group), "wins": len(wins),
            "win_pct": 100 * len(wins) / len(group), "net_pnl": pnl.sum(),
            "avg_pnl": pnl.mean(), "payoff_ratio": wins.mean() / -losses.mean(),
            "avg_net_r": (pnl / group.risk_amount).mean(),
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    fills = pd.read_csv(OUTPUT_REPORT_DIR / "entry_fills.csv", dtype={"entry_date": str})
    trades = run(fills)
    trades.to_csv(OUTPUT_REPORT_DIR / "fill_trades.csv", index=False, encoding="utf-8-sig")
    print(summarize(trades).round(4).to_string(index=False))
