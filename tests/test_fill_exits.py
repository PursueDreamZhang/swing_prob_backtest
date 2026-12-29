from __future__ import annotations

import pandas as pd
import pytest

from scripts import run_fill_exits as exits
from scripts.compare_breakeven import compare
from src.exit_engine import AccountConfig, build_trade_plan
from src.paths import load_contract_specs


def _ticks(prices):
    return pd.DataFrame({
        "UpdateTime": [f"09:00:{i:02d}" for i in range(len(prices))],
        "UpdateMillisec": 500, "LastPrice": prices, "Volume": range(1, len(prices) + 1),
        "is_day": 1, "sess_idx": 0, "UpperLimitPrice": 3400, "LowerLimitPrice": 2800,
        "OpenInterest": 100,
    })


def _bars(ticks):
    return exits.aggregate_ticks_df_to_bars(ticks, "RB", "RB2605", "20260105", "23:00", (5,))[5]


def test_fill_bar_only_replays_trades_from_cross(monkeypatch):
    # 穿价前曾到过 2R。穿价后先推平保，再回到开仓价，最后才到初始止损。
    ticks = _ticks([3162, 3099, 3069, 3131, 3100, 3069])
    ticks.loc[2, "Volume"] = 2  # 未增量快照
    monkeypatch.setattr(exits, "load_contract_ticks", lambda *args: ticks)
    spec = load_contract_specs()["RB"]
    cfg = AccountConfig()
    plan = build_trade_plan(spec, "RB2605", 1, 3100, 0.10, 5000, cfg)
    trade = exits.replay_fill(_bars(ticks), plan, spec, cfg, "20260105", "09:00:01.500", 3099)
    assert trade.used_tick_adjudication and trade.bars_held == 1
    assert trade.exit_reason == "breakeven_stop" and trade.exit_price == 3100
    assert trade.net_pnl < 0


def test_short_cross_can_stop_immediately_but_touch_cannot_fill(monkeypatch):
    ticks = _ticks([3100, 3135])
    monkeypatch.setattr(exits, "load_contract_ticks", lambda *args: ticks)
    spec = load_contract_specs()["RB"]
    cfg = AccountConfig()
    plan = build_trade_plan(spec, "RB2605", -1, 3100, 0.10, 5000, cfg)
    bars = _bars(ticks)
    with pytest.raises(ValueError, match="无对应穿价成交"):
        exits.replay_fill(bars, plan, spec, cfg, "20260105", "09:00:00.500", 3100)
    trade = exits.replay_fill(bars, plan, spec, cfg, "20260105", "09:00:01.500", 3135)
    assert trade.exit_reason == "stop_loss_gap" and trade.exit_price == 3135


def test_holding_outlives_cached_contract(monkeypatch, tmp_path):
    monkeypatch.setattr(exits, "BARS_DIR", tmp_path)
    monkeypatch.setattr(exits, "META_DIR", tmp_path)
    days = ["20260105", "20260106"]
    ticks = {days[0]: _ticks([3099, 3131]), days[1]: _ticks([3120, 3100])}
    path = tmp_path / "5m" / "2026"
    path.mkdir(parents=True)
    _bars(ticks[days[0]]).to_parquet(path / "RB.parquet")
    pd.DataFrame({"trade_date": days, "symbol": "RB", "stop_pct": 0.10}).to_parquet(
        tmp_path / "daily_atr.parquet"
    )

    def load_ticks(day, contract, night_end):
        assert contract == "RB2605"
        return ticks[day]

    monkeypatch.setattr(exits, "load_contract_ticks", load_ticks)
    trades = exits.run(pd.DataFrame([{
        "symbol": "RB", "instrument_id": "RB2605", "direction": 1, "entry_price": 3100,
        "entry_date": days[0], "entry_time": "09:00:00.500", "cross_price": 3099,
    }]))
    trade = trades.iloc[0]
    assert trade.exit_date == days[1] and trade.exit_reason == "breakeven_stop"
    assert trade.gross_pnl == 0 and trade.net_pnl < 0


def test_summary_uses_net_earnings_per_trade():
    trades = pd.DataFrame({"scheme": "B", "net_pnl": [500, -180, -20, 0], "risk_amount": 250})
    stats = exits.summarize(trades).iloc[0]
    assert stats.win_pct == 25 and stats.net_pnl == 300
    assert stats.payoff_ratio == 5 and stats.avg_net_r == pytest.approx(0.3)


def test_compare_breakeven_on_same_bar_and_distinct_entries(monkeypatch, tmp_path):
    # 先触及 1R 再回到成本，随后到达 2R，最后才跌到初始止损。
    ticks = _ticks([3099, 3116, 3131, 3100, 3162, 3069])
    monkeypatch.setattr(exits, "load_contract_ticks", lambda *args: ticks)
    monkeypatch.setattr(exits, "_holding_bars", lambda *args: iter([_bars(ticks)]))
    monkeypatch.setattr(exits, "META_DIR", tmp_path)
    pd.DataFrame([{"trade_date": "20260105", "symbol": "RB", "stop_pct": 0.10}]).to_parquet(
        tmp_path / "daily_atr.parquet"
    )
    fills = pd.DataFrame({
        "scheme": ["A", "B"], "symbol": "RB", "instrument_id": "RB2605",
        "direction": [1, -1], "entry_price": 3100, "entry_date": "20260105",
        "entry_time": ["09:00:00.500", "09:00:01.500"], "cross_price": [3099, 3116],
    })
    results = compare(fills).set_index(["scheme", "be_rule"])
    long = results.loc["A"]
    short = results.loc["B"]
    assert len(results) == 8
    assert pd.isna(long.at["off", "be_trigger_price"])
    assert not long.at["off", "be_activated"] and long.at["off", "used_tick_adjudication"]
    assert long.at["off", "exit_price"] == long.at["1.5R", "exit_price"] == 3162
    assert long.at["0.5R", "exit_price"] == long.at["1R", "exit_price"] == 3100
    assert long.at["off", "delta_vs_1r"] == pytest.approx(long.at["off", "net_pnl"] - long.at["1R", "net_pnl"])
    assert short.at["0.5R", "be_trigger_price"] == 3084
    assert short.at["1.5R", "be_trigger_price"] == 3054
    assert short.exit_price.eq(3131).all() and short.delta_vs_1r.eq(0).all()
