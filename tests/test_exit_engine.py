from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.exit_engine import AccountConfig, StepAccountTracker, build_trade_plan, simulate_trade
from src.paths import load_contract_specs
from scripts import run_exit_smoke


def _make_bars(rows: list[tuple[str, str, float, float, float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": td,
                "bar_time": bt,
                "is_day": 1,
                "bar_bucket": idx,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "upper_limit": up,
                "lower_limit": dn,
            }
            for idx, (td, bt, o, h, l, c, up, dn) in enumerate(rows)
        ]
    )


def test_build_trade_plan_10w_and_step_tracker():
    specs = load_contract_specs()
    cfg = AccountConfig()
    tracker = StepAccountTracker(cfg)
    assert tracker.current_budget() == 5_000.0

    # 初始 10 万档，权益降到 8 万或回升到 20 万以下都不换档。
    for equity in [80_000] * 5 + [199_999] * 5:
        assert tracker.update_end_of_day(equity) == 100_000
        assert tracker.current_budget() == 5_000
    for _ in range(4):
        assert tracker.update_end_of_day(202_000) == 100_000
    assert tracker.update_end_of_day(200_000) == 200_000
    assert tracker.current_budget() == 10_000

    # 螺纹 3100: 1手保证金 = 3100*10*0.1 = 3100, budget=5000 -> round=2手
    plan = build_trade_plan(specs["RB"], "RB2605", 1, 3100.0, 0.10, 5_000.0, cfg)
    assert plan is not None
    assert plan.lots == 2
    assert plan.used_margin == 6200.0
    # actual_margin模式: risk = 620 -> dist = 620 / 20 = 31点
    assert plan.stop_price == 3069.0
    assert plan.be_trigger_price == 3131.0
    assert plan.tp_price == 3162.0
    assert plan.double_tp_price == 3224.0

    # 沪铝 23000: 1手保证金 = 11500 > 7500 -> 被过滤
    assert build_trade_plan(specs["AL"], "AL2605", 1, 23000.0, 0.10, 5_000.0, cfg) is None


@pytest.mark.parametrize("start,first,second", [(100_000, 200_000, 300_000), (300_000, 200_000, 100_000)])
def test_each_equity_level_needs_its_own_five_closes(start, first, second):
    cfg = AccountConfig(initial_capital=start)
    tracker = StepAccountTracker(cfg)
    closes = [first] * 4 + [second] * 5
    assert [tracker.update_end_of_day(e) for e in closes] == [start] * 4 + [first] * 4 + [second]
    assert tracker.current_budget() == second * 0.05

    tracker = StepAccountTracker(cfg)
    assert [tracker.update_end_of_day(second) for _ in range(5)] == [start] * 4 + [second]


def test_interrupted_streak_and_return_to_initial_level():
    tracker = StepAccountTracker(AccountConfig())
    for equity in [200_000] * 4 + [199_999] + [200_000] * 4:
        assert tracker.update_end_of_day(equity) == 100_000
    assert tracker.update_end_of_day(200_000) == 200_000
    for equity in [100_000] * 4 + [100_001] + [100_000] * 4:
        assert tracker.update_end_of_day(equity) == 200_000
    assert tracker.update_end_of_day(100_000) == 100_000
    assert tracker.current_budget() == 5_000


@pytest.mark.parametrize("budget,limit", [(5_000, 7_500), (10_000, 15_000), (15_000, 22_500)])
def test_dynamic_lot_limit_and_existing_rounding(budget, limit):
    rb = load_contract_specs()["RB"]  # 单手保证金恰好等于合约价格
    cfg = AccountConfig()
    assert build_trade_plan(rb, "RB2605", 1, limit, 0.10, budget, cfg).lots == 1
    assert build_trade_plan(rb, "RB2605", 1, limit + 1, 0.10, budget, cfg) is None
    assert build_trade_plan(rb, "RB2605", 1, budget / 2.5, 0.10, budget, cfg).lots == 2


def test_margin_cap_includes_pending_and_uses_current_equity():
    cfg = AccountConfig()
    assert cfg.allows_open_margin(equity=100_000, position_margin=80_000, pending_margin=4_000, order_margin=6_000)
    assert not cfg.allows_open_margin(equity=100_000, position_margin=80_000, pending_margin=4_000, order_margin=6_000.01)
    assert not cfg.allows_open_margin(equity=90_000, position_margin=80_000, pending_margin=4_000, order_margin=1)


def test_exact_margin_limits_with_fractional_rates_and_amounts():
    cfg = AccountConfig()
    # 碳酸锂 375000 × 14% = 52500，恰好是 70 万档的单手上限。
    plan = build_trade_plan(load_contract_specs()["LC"], "LC2605", 1, 375_000, 0.12, 35_000, cfg)
    assert plan is not None and plan.used_margin == 52_500
    assert cfg.allows_open_margin(equity=100_000.2, position_margin=80_000, pending_margin=4_000.1, order_margin=6_000.08)
    assert not cfg.allows_open_margin(equity=100_000.2, position_margin=80_000, pending_margin=4_000.1, order_margin=6_000.09)


def test_smoke_checks_previous_close_and_margin_before_each_entry(tmp_path, monkeypatch):
    # 12 笔各占 7000 元，第 13 笔将超过 90%。其中一笔平仓后才有额度开下一笔。
    symbols = ["X"] + [f"S{i:02}" for i in range(14)]
    rb = load_contract_specs()["RB"]
    specs = {s: replace(rb, symbol=s, sector=s) for s in symbols}
    td = "20260105"
    folder = tmp_path / "5m" / "2026"
    folder.mkdir(parents=True)
    signals, daily = [], []
    for sym in symbols:
        inst = sym + "2605"
        daily.append(dict(trade_date="20251231", symbol=sym, close=7501 if sym == "X" else 7000))
        daily.append(dict(trade_date=td, symbol=sym, close=7000))
        signals.append(dict(trade_date=td, symbol=sym, instrument_id=inst, is_day=1,
                            bar_bucket=1 if sym == "S13" else 0, direction=1, stop_pct=0.1))
        price = 6930 if sym == "S00" else 7000
        bars = _make_bars([
            (td, "09:55", 7000, 7000, 7000, 7000, 0, 0),
            (td, "11:10", 7000, 7000, price, price, 0, 0),
            (td, "14:10", 7000, 7000, 7000, 7000, 0, 0),
        ])
        bars["instrument_id"] = inst
        bars["bar_bucket"] = [11, 23, 35]
        bars.to_parquet(folder / f"{sym}.parquet")
    pd.DataFrame(daily).to_parquet(tmp_path / "main_contract_map.parquet")
    pd.DataFrame({"trade_date": [td]}).to_parquet(tmp_path / "daily_atr.parquet")
    monkeypatch.setattr(run_exit_smoke, "META_DIR", tmp_path)
    monkeypatch.setattr(run_exit_smoke, "BARS_DIR", tmp_path)
    monkeypatch.setattr(run_exit_smoke, "load_contract_specs", lambda: specs)
    monkeypatch.setattr(run_exit_smoke, "_generate_baseline_signals", lambda *args: signals)

    summary, trades = run_exit_smoke.run_mode(2026, "limit", 100_000.0)
    # X 昨收超限，即使当日已回落也不能用当日收盘价放行。
    assert trades["symbol"].tolist() == [f"S{i:02}" for i in range(12)] + ["S13"]
    assert summary["end_equity"] == round(100_000 + trades["net_pnl"].sum(), 2)


def test_breakeven_and_take_profit_and_manual_stop_wrong():
    specs = load_contract_specs()
    cfg = AccountConfig(slippage_ticks=1)
    plan = build_trade_plan(specs["RB"], "RB2605", 1, 3100.0, 0.10, 5_000.0, cfg)
    assert plan is not None

    # 场景1：触及 1R(3131) 推平保，随后回落打平保价(3100)
    bars_be = _make_bars([
        ("20260105", "09:00", 3095, 3102, 3095, 3100, 3300, 2900),
        ("20260105", "09:05", 3100, 3135, 3100, 3130, 3300, 2900),  # 触发平保
        ("20260105", "09:10", 3128, 3129, 3098, 3105, 3300, 2900),  # 回打成本价
    ])
    res_be = simulate_trade(bars_be, 0, plan, specs["RB"], cfg)
    assert res_be.exit_reason == "breakeven_stop"
    assert res_be.be_activated is True
    assert res_be.exit_price == 3100.0
    assert res_be.gross_pnl == 0.0

    # 场景2：止错（假突破提前离场）
    bars_sw = _make_bars([
        ("20260105", "09:00", 3095, 3102, 3095, 3100, 3300, 2900),
        ("20260105", "09:05", 3100, 3110, 3092, 3095, 3300, 2900),
    ])
    res_sw = simulate_trade(bars_sw, 0, plan, specs["RB"], cfg, manual_exit_idx=1)
    assert res_sw.exit_reason == "manual_stop_wrong"
    assert res_sw.exit_price == 3095.0


def test_tp_gap_cross_pullback_vs_limit_and_limit_lock():
    specs = load_contract_specs()
    cfg_cp = AccountConfig(tp_gap_mode="cross_pullback", slippage_ticks=1)
    cfg_lim = AccountConfig(tp_gap_mode="limit", slippage_ticks=1)
    plan = build_trade_plan(specs["RB"], "RB2605", 1, 3100.0, 0.10, 5_000.0, cfg_cp)
    assert plan is not None  # tp=3162, double_tp=3224

    # 高开 3180 跳过 3162 未回破，随后直接拉到双倍止赢 3224
    bars_gap = _make_bars([
        ("20260105", "09:00", 3095, 3102, 3095, 3100, 3300, 2900),
        ("20260106", "09:00", 3180, 3210, 3175, 3205, 3400, 2900),  # 过线未回破
        ("20260106", "09:05", 3205, 3230, 3200, 3228, 3400, 2900),  # 触发双倍止赢 3224
    ])
    res_cp = simulate_trade(bars_gap, 0, plan, specs["RB"], cfg_cp)
    assert res_cp.tp_gap_passed is True
    assert res_cp.exit_reason == "tp_double"
    assert res_cp.exit_price == 3224.0

    res_lim = simulate_trade(bars_gap, 0, plan, specs["RB"], cfg_lim)
    assert res_lim.exit_reason == "take_profit_gap"
    assert res_lim.exit_price == 3180.0

    # 跌停封板无法平多：2950 跌停直到下一根开板 2940 成交
    bars_lock = _make_bars([
        ("20260105", "09:00", 3095, 3102, 3095, 3100, 3300, 2950),
        ("20260106", "09:00", 2950, 2950, 2950, 2950, 3200, 2950),  # 一字跌停无法平仓
        ("20260107", "09:00", 2940, 2980, 2930, 2960, 3200, 2800),  # 开板以开盘价强平
    ])
    res_lock = simulate_trade(bars_lock, 0, plan, specs["RB"], cfg_cp)
    assert res_lock.exit_reason == "stop_loss_gap"
    assert res_lock.exit_date == "20260107"
    assert res_lock.exit_price == 2940.0


def test_ambiguous_bar_tick_adjudication():
    specs = load_contract_specs()
    cfg = AccountConfig(slippage_ticks=1)
    plan = build_trade_plan(specs["RB"], "RB2605", 1, 3100.0, 0.10, 5_000.0, cfg)
    assert plan is not None  # stop=3069, tp=3162

    # 同一根 bar 既到过 3165 又到过 3065
    bars = _make_bars([
        ("20260105", "09:00", 3095, 3102, 3095, 3100, 3300, 2900),
        ("20260105", "09:05", 3100, 3165, 3065, 3120, 3300, 2900),
    ])
    # 无 tick_loader 时保守先止损
    res_cons = simulate_trade(bars, 0, plan, specs["RB"], cfg, tick_loader=None)
    assert res_cons.exit_reason == "stop_loss"
    assert res_cons.used_tick_adjudication is False

    # 有 tick_loader 且 Tick 先冲到 3163 后才跌 -> 裁决为止赢
    def fake_loader(td, inst, is_day, bucket):
        return pd.DataFrame({
            "LastPrice": [3110.0, 3163.0, 3065.0],
            "UpperLimitPrice": [3300.0, 3300.0, 3300.0],
            "LowerLimitPrice": [2900.0, 2900.0, 2900.0],
        })

    res_tick = simulate_trade(bars, 0, plan, specs["RB"], cfg, tick_loader=fake_loader)
    assert res_tick.used_tick_adjudication is True
    assert res_tick.exit_reason == "take_profit"
    assert res_tick.exit_price == 3162.0
