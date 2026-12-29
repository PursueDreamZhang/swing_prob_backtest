import zipfile
from collections import defaultdict

import pandas as pd

from src.atr_and_universe import build_daily_meta
from src.paths import load_contract_specs
from src.tick_aggregator import build_bars_for_year


def test_weekly_atr_uses_exact_exchange_and_prior_week_close(tmp_path):
    specs = load_contract_specs()
    # 跨年周从 12 月 29 日开始。下一周周一休市，周二才更新。
    for td, spread in [("20251226", 2), ("20251229", 4), ("20251231", 3),
                       ("20260102", 4), ("20260106", 0.5), ("20260107", 0.5)]:
        rows = []
        for code in ("PP.DCE", "PP2605.DCE", "PL605.ZCE", "PL.ZCE", "PL.DCE",
                     "PL605.DCE", "PP_F.DCE", "PP_FL.DCE"):
            if td == "20260102" and code == "PL.ZCE":
                continue
            wrong = code in {"PL.DCE", "PL605.DCE", "PP_F.DCE", "PP_FL.DCE"}
            rows.append(dict(code=code, date=td, pre_close=100, open=100, low=100,
                             high=999 if wrong else 100 + spread, close=999 if wrong else 100,
                             vol=1000 if wrong else 1, oi=1))
        folder = tmp_path / td[:4]
        folder.mkdir(exist_ok=True)
        pd.DataFrame(rows).to_parquet(folder / f"{td}.parquet")

    main, atr = build_daily_meta([2026], {s: specs[s] for s in ("PP", "PL")},
                                 tmp_path, tmp_path / "meta", atr_period=1)
    assert main.close.eq(100).all()
    assert set(main.prev_main_contract) == {"PP2605", "PL2605"}
    pp = atr[atr.symbol == "PP"]
    assert pp.week_ref_date.tolist() == ["20251226", "20260102", "20260102"]
    assert pp.rel_atr.tolist() == [0.04, 0.005, 0.005]
    assert pp.weekly_rel_atr.tolist() == [0.02, 0.04, 0.04]
    assert pp.stop_pct.tolist() == [0.10, 0.12, 0.12]
    # 郑商所丙烯缺周基准日数据，不能取同名大商所序列或在周中补档。
    pl = atr[atr.symbol == "PL"]
    assert pl.trade_date.tolist() == ["20260106", "20260107"]
    assert pl.weekly_rel_atr.isna().all() and pl.stop_pct.isna().all()


def test_previous_main_remains_available_after_roll(tmp_path):
    folder = tmp_path / "202603"
    folder.mkdir()
    with zipfile.ZipFile(folder / "20260302.zip", "w") as z:
        for contract in ("PL604", "PL605", "PL606", "PL607"):
            z.writestr(f"{contract}_20260302.csv",
                       "UpdateTime,UpdateMillisec,LastPrice,Volume,OpenInterest,UpperLimitPrice,LowerLimitPrice\n"
                       "09:00:00,0,6200,10,10,6500,6000\n")
    main = pd.DataFrame([dict(trade_date="20260302", symbol="PL", prev_main_contract="PL2604",
                              main_contract="PL2605", second_contract="PL2606")])
    build_bars_for_year(2026, load_contract_specs(), {"PL"}, main, workers=1,
                        output_bars_dir=tmp_path, tick_2026_dir=tmp_path)
    for tf in (3, 5, 30, 60):
        bars = pd.read_parquet(tmp_path / f"{tf}m/2026/PL.parquet")
        assert set(bars.instrument_id) == {"PL2604", "PL2605", "PL2606"}


def test_comparison_groups_and_independent_symbols():
    groups = defaultdict(set)
    for sym, spec in load_contract_specs().items():
        groups[spec.sector].add(sym)
    expected = [
        "C CS", "A B M RM", "Y P OI", "CF CY", "RB HC I", "J JM", "SF SM", "NI SS",
        "SC FU LU BU PG", "L PP EB MA BZ PL", "PX TA EG PF PR", "V SH SA FG UR",
        "RU NR BR", "AL AO AD", "PB ZN", "SI LC", "PK", "SR", "AP", "CJ", "JD", "LH", "SP",
    ]
    assert {frozenset(g) for g in groups.values()} == {frozenset(g.split()) for g in expected}
