"""逐笔校验交易身份、出场、费用与相对基准的差额。"""

import io

import pandas as pd

from research.core import ROOT, encode, group_rows, reconcile, require
from src.exit_engine import calc_side_fee

from .analysis import contracts, frame, plan_for


def audit(spec, data, tables):
    trades = tables["trades.csv"]
    selection = spec["selection"]
    rules = selection["rules"]
    base = spec["baseline"]
    require(base == "1R" and rules[base] == 1, "1R 基准不符")
    signals = {(x.scheme, x.fill_id): x for x in frame(data, "signals.csv").itertuples(index=False)}
    reconcile(signals.keys(), ((x["scheme"], x["fill_id"]) for x in data["signals.csv"]), "方案成交")
    reconcile(
        ((s, f, r) for s, f in signals for r in rules),
        ((x["scheme"], x["fill_id"], x["be_rule"]) for x in trades),
        "方案成交和规则",
    )
    controls = {"signals": len(signals), "fills": len({f for s, f in signals}), "scenarios": len(trades)}
    require(controls == spec["controls"], f"样本覆盖异常 {controls}")
    paths = group_rows(data["paths.csv"], ["fill_id"])
    contracts_by_symbol = contracts(data)
    results = {}
    for x in trades:
        s, key, rule = x["scheme"], x["fill_id"], x["be_rule"]
        fill = signals[s, key]
        for field, value in fill._asdict().items():
            actual = x[field] if isinstance(value, str) else float(x[field])
            require(actual == value, f"信号字段 {field} {key}")
        contract = contracts_by_symbol[fill.symbol]
        config, plan = plan_for(selection, fill, contract, rules[rule])
        for field in ("lots", "stop_price", "be_trigger_price", "tp_price", "used_margin", "risk_amount"):
            value = getattr(plan, field)
            require((float(x[field]) if x[field] else None) == value, f"计划字段 {field} {key}")
        i = int(x["bars_held"])
        require(0 < i <= len(paths[key,]), f"持仓长度 {key}")
        bar = paths[key,][i - 1]
        price = float(x["exit_price"])
        require(
            x["exit_date"] == bar["trade_date"] == x["known_by_date"] >= fill.entry_date
            and x["exit_bar_time"] == bar["bar_time"]
            and float(bar["low"]) <= price <= float(bar["high"]),
            f"出场时价 {key}",
        )
        reason = x["exit_reason"]
        active = x["be_activated"] == "True"
        require(
            x["be_activated"] in {"True", "False"}
            and not (active and rules[rule] is None)
            and x["used_tick_adjudication"] == x["tp_gap_passed"] == "False",
            f"触发状态 {key}",
        )
        require(
            (reason == "stop_loss" and not active and price == plan.stop_price)
            or (reason == "take_profit" and price == plan.tp_price)
            or (reason == "breakeven_stop" and active and price in (plan.entry_price, float(bar["open"]))),
            f"出场原因 {key}",
        )
        gross = (price - plan.entry_price) * plan.direction * plan.lots * contract.multiplier
        fee = calc_side_fee(contract, plan.entry_price, plan.lots) + calc_side_fee(contract, price, plan.lots)
        slip = (
            config.slippage_ticks
            * (1 if reason == "take_profit" else 2)
            * contract.tick_size
            * contract.multiplier
            * plan.lots
        )
        net = gross - fee - slip
        require(
            [float(x[f]) for f in ("gross_pnl", "fee", "slippage_cost", "net_pnl", "r_multiple")]
            == [
                round(gross, 2),
                round(fee, 2),
                round(slip, 2),
                round(net, 2),
                round(net / plan.risk_amount, 4),
            ],
            f"逐笔盈亏 {key}",
        )
        results[s, key, rule] = x
    unique = {}
    for (s, f, r), x in results.items():
        reference = results[s, f, base]
        require(
            round(float(x["net_pnl"]) - float(reference["net_pnl"]), 2) == float(x["delta_vs_1r"]),
            f"基准差额 {f}",
        )
        values = {
            k: v
            for k, v in x.items()
            if k not in {"scheme", "period", "micro_k", "point", "signal_time", "source_pairs"}
        }
        require(unique.setdefault((f, r), values) == values, f"同一成交结果不同 {f}")

    def stats(group):
        return {
            "count": len(group),
            "net_pnl": round(sum(float(x["net_pnl"]) for x in group), 2),
            "delta_vs_1r": round(sum(float(x["delta_vs_1r"]) for x in group), 2),
            "cross_day": sum(x["entry_date"] != x["exit_date"] for x in group),
        }

    schemes = group_rows(trades, ["scheme", "be_rule"])
    return {
        "controls": controls,
        "by_scheme": {s: {r: stats(schemes[s, r]) for r in rules} for s in sorted({s for s, f in signals})},
        "unique": {r: stats([x for (f, k), x in unique.items() if k == r]) for r in rules},
        "latest_outcome": max(x["known_by_date"] for x in trades),
        "signals_with_different_exit_dates": sum(
            len({results[s, f, r]["exit_date"] for r in rules}) > 1 for s, f in signals
        ),
        "fills_with_different_exit_dates": sum(
            len({unique[f, r]["exit_date"] for r in rules}) > 1 for f in {f for s, f in signals}
        ),
    }


def verify_reference(tables):
    """按真实成交主键独立比较两张已有表的每个历史字段。"""
    current = pd.read_csv(io.BytesIO(encode(tables["trades.csv"])))
    keys = ["scheme", "instrument_id", "direction", "entry_date", "entry_time", "entry_price"]
    counts = {}
    for name in ("breakeven_trades", "fill_trades"):
        previous = pd.read_csv(ROOT / f"output/{name}.csv")
        combined = name == "breakeven_trades"
        new = current if combined else current[current.be_rule == "1R"]
        by = keys + ["be_rule"] if combined else keys
        omit = {"known_by_date", "fill_id"}
        if not combined:
            omit.update({"be_rule", "delta_vs_1r"})
        reconcile(set(new.columns) - omit, previous.columns, "原表字段")

        def indexed(df, columns=previous.columns, keys=by):
            return df[columns].set_index(keys, verify_integrity=True).sort_index()

        pd.testing.assert_frame_equal(indexed(previous), indexed(new), check_dtype=False, check_exact=True)
        counts[name] = len(new)
    return counts
