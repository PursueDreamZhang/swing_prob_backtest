"""从冻结穿价余段重放正式出场引擎。"""

import io
from dataclasses import asdict

import pandas as pd

from research.core import encode, reconcile, require
from src.exit_engine import AccountConfig, build_trade_plan, simulate_trade
from src.paths import ContractSpec


def identity(row):
    return f"{row.instrument_id}/{row.direction}/{row.entry_date}/{row.entry_time}/{row.entry_price:g}"


def plan_for(selection, fill, spec, trigger):
    keys = (
        "initial_capital",
        "per_symbol_ratio",
        "stop_base_mode",
        "tp_gap_mode",
        "tp_ratio",
        "slippage_ticks",
    )
    cfg = AccountConfig(**{k: selection[k] for k in keys}, breakeven_trigger_r=trigger)
    plan = build_trade_plan(
        spec,
        fill.instrument_id,
        int(fill.direction),
        float(fill.entry_price),
        float(fill.stop_pct),
        cfg.initial_capital * cfg.per_symbol_ratio,
        cfg,
    )
    if plan is None:
        raise ValueError(f"无法建立计划 {fill.fill_id}")
    return cfg, plan


def frame(data, name):
    return pd.read_csv(
        io.BytesIO(encode(data[name])), dtype={"entry_date": str, "trade_date": str}, keep_default_na=False
    )


def contracts(data):
    return {
        x["symbol"]: ContractSpec(**{**x, "night_end": x["night_end"] or None})
        for x in frame(data, "specs.csv").to_dict("records")
    }


def missing_ticks(*args):
    raise ValueError(f"冻结集缺少歧义 K 线所需的 Tick {args}")


def evaluate(spec, data):
    selection = spec["selection"]
    fills = frame(data, "signals.csv")
    specs = contracts(data)
    paths = frame(data, "paths.csv").groupby("fill_id")
    reconcile(set(fills.fill_id), paths.groups.keys(), "穿价行情")
    results = {}
    for f in fills.drop_duplicates("fill_id").itertuples(index=False):
        part = paths.get_group(f.fill_id)
        clock = list(zip(part.trade_date, part.is_day, part.bar_bucket))
        require(
            clock == sorted(set(clock))
            and (part.trade_date.iloc[0], part.bar_time.iloc[0]) == (f.entry_date, f.entry_time)
            and part.open.iloc[0] == f.cross_price
            and (f.entry_price - f.cross_price) * f.direction > 0,
            f"穿价余段或顺序异常 {f.fill_id}",
        )
        # 引擎在入场行之后开始检查。首根为已截去穿价前成交的余段。
        bars = pd.concat([part.iloc[:1], part], ignore_index=True)
        contract = specs[f.symbol]
        for rule, trigger in selection["rules"].items():
            cfg, plan = plan_for(selection, f, contract, trigger)
            trade = simulate_trade(bars, 0, plan, contract, cfg, tick_loader=missing_ticks)
            require(trade.exit_reason != "contract_expiry", f"冻结区间不足 {f.fill_id} {rule}")
            row = asdict(trade)
            row["exit_bar_time"] = row.pop("exit_time")
            results[f.fill_id, rule] = dict(
                row,
                stop_price=plan.stop_price,
                be_trigger_price=plan.be_trigger_price,
                tp_price=plan.tp_price,
                known_by_date=trade.exit_date,
            )
    scenarios = []
    for f in fills.itertuples(index=False):
        require(identity(f) == f.fill_id, f"成交主键 {f.fill_id}")
        base = results[f.fill_id, spec["baseline"]]
        for rule in selection["rules"]:
            row = results[f.fill_id, rule]
            scenarios.append(
                {
                    **f._asdict(),
                    "be_rule": rule,
                    **row,
                    "delta_vs_1r": round(row["net_pnl"] - base["net_pnl"], 2),
                }
            )
    return {"trades.csv": scenarios}
