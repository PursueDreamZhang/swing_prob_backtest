from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.atr_and_universe import (
    _merge_meta_parquet,
    map_rel_atr_to_stop_pct,
    normalize_contract_id,
    select_feasible_symbols,
)
from src.paths import load_contract_specs
from src.tick_aggregator import aggregate_ticks_df_to_bars, build_bars_for_year, load_contract_ticks


def test_normalize_contract_id_3_and_4_digits():
    assert normalize_contract_id("rb2605", "20260105") == "RB2605"
    assert normalize_contract_id("MA605.ZCE", "20260105") == "MA2605"
    assert normalize_contract_id("MA701", "20261201") == "MA2701"
    assert normalize_contract_id("MA505", "20250102") == "MA2505"
    # 跨十年边界：2029年交易001合约 -> 2030年01月
    assert normalize_contract_id("MA001", "20291201") == "MA3001"
    # 连续合约返回 None
    assert normalize_contract_id("RB.SHF", "20260105") is None
    assert normalize_contract_id("RB主力连续", "20260105") is None


def test_map_rel_atr_to_stop_pct():
    assert map_rel_atr_to_stop_pct(0.008) == 0.08
    assert map_rel_atr_to_stop_pct(0.010) == 0.10
    assert map_rel_atr_to_stop_pct(0.025) == 0.10
    assert map_rel_atr_to_stop_pct(0.026) == 0.12


def test_select_feasible_symbols_10w():
    specs = load_contract_specs()
    prices = {"C": 2300.0, "RB": 3100.0, "MA": 2400.0, "SH": 1950.0, "AU": 900.0}
    df = select_feasible_symbols(specs, prices, equity_base=100_000.0)
    syms = set(df["symbol"].tolist())
    assert {"C", "RB", "MA", "SH"}.issubset(syms)
    assert "AU" not in syms
    c_row = df[df["symbol"] == "C"].iloc[0]
    assert c_row["est_lots"] == 3  # 5000 / (2300*10*0.08=1840) = 2.71 -> round = 3

    prices = {"RB": 7_501.0, "MA": 22_500.0}
    assert select_feasible_symbols(specs, prices, equity_base=100_000)["symbol"].empty
    assert select_feasible_symbols(specs, prices, equity_base=200_000)["symbol"].tolist() == ["RB"]
    assert select_feasible_symbols(specs, prices, equity_base=300_000)["symbol"].tolist() == ["RB", "MA"]


def test_aggregate_night_auction_day_and_dirty_snapshots():
    # 模拟 20260106 的 RB（夜盘到 23:00）：包含夜盘竞价、夜盘尾盘23:00:00、日盘竞价、10:15休市、15:17脏行
    rows = [
        ("20:59:00", 500, 3100.0, 100),   # 归入 21:00 首分钟
        ("21:00:01", 0,   3105.0, 150),
        ("21:02:59", 500, 3110.0, 220),   # 第 1 根 3m/5m
        ("23:00:00", 0,   3112.0, 400),   # 收盘整点归入 22:59
        ("08:59:00", 500, 3115.0, 450),   # 日盘竞价归入 09:00
        ("09:00:02", 0,   3120.0, 500),
        ("10:15:00", 0,   3125.0, 700),   # 归入 10:14
        ("10:20:00", 0,   9999.0, 700),   # 非交易时段，应丢弃
        ("15:00:00", 0,   3130.0, 900),   # 归入 14:59
        ("15:17:45", 500, 3999.0, 900),   # 盘后延迟快照，应丢弃
        ("14:00:00", 0,   0.0,    800),   # 零价脏数据，应丢弃
    ]
    df = pd.DataFrame(
        [
            {
                "UpdateTime": t,
                "UpdateMillisec": ms,
                "LastPrice": px,
                "Volume": vol,
                "OpenInterest": 100000.0,
                "UpperLimitPrice": 3300.0,
                "LowerLimitPrice": 2900.0,
            }
            for t, ms, px, vol in rows
        ]
    )
    bars = aggregate_ticks_df_to_bars(df, symbol="RB", instrument_id="RB2605", trade_date="20260106", night_end="23:00")
    b5 = bars[5]
    assert b5["bar_time"].tolist()[0] == "21:00"
    assert (b5["high"] < 3500).all()  # 丢弃了 9999 和 3999
    assert (b5["low"] > 0).all()
    assert (b5["volume"] >= 0).all()
    assert int(b5["volume"].sum()) == 900  # 累计成交量严格守恒
    # 确认夜盘在前(is_day=0)、日盘在后(is_day=1)且 bar_seq 单调递增
    assert b5["is_day"].is_monotonic_increasing
    assert b5["bar_seq"].tolist() == list(range(len(b5)))
    # 21:00 bar 覆盖 20:59 与 21:00~21:02，成交量=220
    assert b5.iloc[0]["open"] == 3100.0
    assert b5.iloc[0]["high"] == 3110.0
    assert b5.iloc[0]["volume"] == 220.0


def test_merge_meta_parquet_preserves_other_years(tmp_path):
    p = tmp_path / "daily_atr.parquet"
    df_2026 = pd.DataFrame([{"trade_date": "20260105", "symbol": "RB", "stop_pct": 0.10}])
    df_2026.to_parquet(p, index=False)

    df_2025 = pd.DataFrame([{"trade_date": "20250102", "symbol": "RB", "stop_pct": 0.08}])
    merged = _merge_meta_parquet(df_2025, p, years=[2025])
    assert merged["trade_date"].tolist() == ["20250102", "20260105"]
    assert merged["stop_pct"].tolist() == [0.08, 0.10]


def test_load_contract_ticks_filters_dirty_rows(tmp_path):
    zip_path = tmp_path / "202508(补充缺少的rb).zip"
    csv_text = (
        "TradingDay,InstrumentID,UpdateTime,UpdateMillisec,LastPrice,Volume,OpenInterest,UpperLimitPrice,LowerLimitPrice\n"
        "20250801,rb2510,20:59:00,500,3200.0,10,1000,3400.0,3000.0\n"
        "20250801,rb2510,10:20:00,0,3210.0,10,1000,3400.0,3000.0\n"
        "20250801,rb2510,15:17:00,0,3220.0,20,1000,3400.0,3000.0\n"
        "20250801,rb2510,09:00:01,0,3205.0,15,1001,3400.0,3000.0\n"
    )
    year_dir = tmp_path / "2025"
    year_dir.mkdir()
    with zipfile.ZipFile(year_dir / zip_path.name, "w") as zf:
        zf.writestr("202508/20250801/rb2510_20250801.csv", csv_text.encode("gbk"))

    ticks = load_contract_ticks("20250801", "RB2510", "23:00", tick_2026_dir=tmp_path / "none", tick_archive_dir=tmp_path)
    assert len(ticks) == 2
    assert ticks["LastPrice"].tolist() == [3200.0, 3205.0]
    assert ticks["is_day"].tolist() == [0, 1]


def test_roll_warms_up_actual_bars_across_years(tmp_path):
    december = pd.bdate_range(end="2025-12-31", periods=21).strftime("%Y%m%d").tolist()
    dates = december + ["20260105", "20260106"]
    main = pd.DataFrame({
        "trade_date": dates, "symbol": "RB",
        "prev_main_contract": ["RB2601"] * (len(dates) - 1) + ["RB2605"],
        "main_contract": ["RB2601"] * len(december) + ["RB2605"] * 2,
        "second_contract": "RB2603",
    })
    header = "UpdateTime,UpdateMillisec,LastPrice,Volume,OpenInterest,UpperLimitPrice,LowerLimitPrice\n"
    times = ["09:00", "09:03", "09:06", "09:30", "10:00", "11:15", "14:15"]

    def write_ticks(zf, day):
        # 换月日前最后 20 天只有 79 根，必须继续向前读取第 21 天。
        slots = times[:-1] if day == december[5] else times
        for contract, price in [("rb2601", 3100), ("rb2605", 3200), ("rb2610", 3300)]:
            rows = "".join(f"{t}:00,0,{price},{i},100,3500,2900\n" for i, t in enumerate(slots, 1))
            zf.writestr(f"{contract}_{day}.csv", header + rows)

    (tmp_path / "2025").mkdir()
    with zipfile.ZipFile(tmp_path / "2025/202512.zip", "w") as zf:
        for day in december:
            write_ticks(zf, day)
    (tmp_path / "202601").mkdir()
    for day in dates[-2:]:
        with zipfile.ZipFile(tmp_path / f"202601/{day}.zip", "w") as zf:
            write_ticks(zf, day)

    output = tmp_path / "bars"
    raw = load_contract_ticks(december[0], "RB2601", "23:00", tick_archive_dir=tmp_path)
    old = aggregate_ticks_df_to_bars(raw, "RB", "RB2601", december[0], "23:00")
    for tf, frame in old.items():
        folder = output / f"{tf}m/2025"
        folder.mkdir(parents=True)
        frame.to_parquet(folder / "RB.parquet", index=False)

    for _ in range(2):
        build_bars_for_year(2026, load_contract_specs(), {"RB"}, main, workers=1,
                            output_bars_dir=output, tick_2026_dir=tmp_path, tick_archive_dir=tmp_path)
        for tf, bars_per_day in [(3, 7), (5, 6), (30, 5), (60, 4)]:
            past, current = [pd.read_parquet(output / f"{tf}m/{year}/RB.parquet") for year in (2025, 2026)]
            assert past.trade_date.str.startswith("2025").all()
            assert current.trade_date.str.startswith("2026").all()
            kept = past[past.instrument_id == "RB2601"].reset_index(drop=True)
            pd.testing.assert_frame_equal(kept, old[tf])
            bars = pd.concat([past, current])
            assert set(bars.instrument_id) == {"RB2601", "RB2605"}
            assert not bars.duplicated(["trade_date", "instrument_id", "is_day", "bar_bucket"]).any()
            new = bars[bars.instrument_id == "RB2605"]
            assert new.close.eq(3200).all()
            assert set(new.trade_date) == set(dates[1:])
            assert (new.trade_date < "20260106").sum() == 21 * bars_per_day - 1

    # 单独重建上年度也必须保留次年年初换月所需的历史。
    build_bars_for_year(2025, load_contract_specs(), {"RB"}, main, workers=1,
                        output_bars_dir=output, tick_2026_dir=tmp_path, tick_archive_dir=tmp_path,
                        daily_dir=tmp_path)
    past = pd.read_parquet(output / "60m/2025/RB.parquet")
    assert set(past.loc[past.instrument_id == "RB2605", "trade_date"]) == set(december[1:])


def test_first_day_roll_stops_at_missing_tick_day(tmp_path):
    # 只构建 2026。上年最后一天盘前取 12/30 的主力，1/5 盘前取 12/31 的主力。
    daily = tmp_path / "daily/2025"
    daily.mkdir(parents=True)
    for day in ("20251229", "20251230", "20251231"):
        pd.DataFrame({"code": ["JD2602.DCE", "JD2603.DCE"], "oi": [20, 10],
                      "vol": [20, 30 if day == "20251231" else 20]}).to_parquet(daily / f"{day}.parquet")
    main = pd.DataFrame([dict(trade_date="20260105", symbol="JD", prev_main_contract="JD2603",
                              main_contract="JD2603", second_contract="JD2602")])
    csv = ("UpdateTime,UpdateMillisec,LastPrice,Volume,OpenInterest,UpperLimitPrice,LowerLimitPrice\n"
           "09:00:00,0,3200,10,50,3500,2900\n")
    (tmp_path / "2025").mkdir()
    with zipfile.ZipFile(tmp_path / "2025/202512.zip", "w") as zf:
        for day in ("20251229", "20251231"):
            zf.writestr(f"jd2603_{day}.csv", csv)
    (tmp_path / "202601").mkdir()
    with zipfile.ZipFile(tmp_path / "202601/20260105.zip", "w") as zf:
        zf.writestr("jd2603_20260105.csv", csv)

    with pytest.warns(UserWarning, match="20260105 换月到 JD2603，盘前连续 60m 仅 1 根"):
        build_bars_for_year(2026, load_contract_specs(), {"JD"}, main, workers=1,
                            output_bars_dir=tmp_path, tick_2026_dir=tmp_path, tick_archive_dir=tmp_path,
                            daily_dir=tmp_path / "daily")
    past = pd.read_parquet(tmp_path / "60m/2025/JD.parquet")
    assert past.trade_date.tolist() == ["20251231"]
