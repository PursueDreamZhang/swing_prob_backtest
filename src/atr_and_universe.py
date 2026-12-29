"""日线主力合约映射、文华 26 周期相对 ATR 与单品种资金准入筛选。"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import ContractSpec, DAILY_1D_DIR, META_DIR

CONTRACT_CODE_RE = re.compile(r"^([A-Za-z]+)(\d{3,4})$")
TREASURY_SYMBOLS = {"T", "TF", "TL", "TS"}
DAILY_EXCHANGE = {"DCE": "DCE", "CZCE": "ZCE", "SHFE": "SHF", "INE": "INE", "GFEX": "GFE"}


def normalize_contract_id(raw_code: str, trade_date: str | int) -> str | None:
    """将合约代码标准化为无交易所后缀的 4 位年份大写合约名（如 MA605 -> MA2605）。"""
    base = str(raw_code).strip().split(".")[0]
    match = CONTRACT_CODE_RE.match(base)
    if not match:
        return None
    sym, digits = match.group(1).upper(), match.group(2)
    if len(digits) == 4:
        return f"{sym}{digits}"

    # 郑商所 3 位年月（如 MA605）按最接近当前交易日所属年代补齐两位年份
    trade_year_2d = int(str(trade_date)[2:4])
    decade = (trade_year_2d // 10) * 10
    year_2d = decade + int(digits[0])
    if year_2d - trade_year_2d < -2:
        year_2d += 10
    elif year_2d - trade_year_2d > 7:
        year_2d -= 10
    return f"{sym}{year_2d:02d}{digits[1:]}"


def map_rel_atr_to_stop_pct(rel_atr: float) -> float:
    """老雕相对 ATR 分档规则：<1%->8%，1%~2.5%->10%，>2.5%->12%。"""
    if np.isnan(rel_atr):
        return np.nan
    if rel_atr < 0.01:
        return 0.08
    if rel_atr <= 0.025:
        return 0.10
    return 0.12


def _collect_daily_files(years: list[int], daily_dir: Path, warmup_files: int = 60) -> list[Path]:
    target_files: list[Path] = []
    for year in sorted(set(years)):
        if year - 1 not in years:
            prev_files = sorted((daily_dir / str(year - 1)).glob("*.parquet"))
            target_files.extend(prev_files[-warmup_files:])
        year_dir = daily_dir / str(year)
        if year_dir.exists():
            target_files.extend(sorted(year_dir.glob("*.parquet")))
    return target_files


def _merge_meta_parquet(new_df: pd.DataFrame, target_path: Path, years: list[int]) -> pd.DataFrame:
    """增量合并已落盘的元数据表，保留非本次目标年份的数据并按日期与品种去重。"""
    if not target_path.exists():
        return new_df
    old_df = pd.read_parquet(target_path)
    if old_df.empty:
        return new_df
    year_strs = {str(y) for y in years}
    keep_old = old_df[~old_df["trade_date"].astype(str).str.slice(0, 4).isin(year_strs)]
    if keep_old.empty:
        return new_df
    merged = pd.concat([keep_old, new_df], ignore_index=True)
    return (
        merged.sort_values(["trade_date", "symbol"])
        .drop_duplicates(["trade_date", "symbol"], keep="last")
        .reset_index(drop=True)
    )


def _rank_daily_contracts(raw: pd.DataFrame, specs: dict[str, ContractSpec]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """按品种所属交易所分开真实合约与连续日线，真实合约按成交量、持仓量降序排列。"""
    exchanges = {s: DAILY_EXCHANGE[spec.exchange] for s, spec in specs.items() if s not in TREASURY_SYMBOLS}
    parts = raw["code"].str.upper().str.extract(r"^([A-Z]+)(\d{3,4})?\.([A-Z]+)$")
    raw = raw[parts[2].eq(parts[0].map(exchanges))].copy()
    raw["symbol"] = parts.loc[raw.index, 0]
    is_real = parts.loc[raw.index, 1].notna()
    real = raw[is_real].copy()
    real["instrument_id"] = [
        normalize_contract_id(c, d) for c, d in zip(real["code"], real["trade_date"])
    ]
    ranked = real.dropna(subset=["instrument_id"]).sort_values(
        ["trade_date", "symbol", "vol", "oi"], ascending=[True, True, False, False]
    )
    return ranked, raw[~is_real]


def prior_roll_calendar(
    first_date: str, specs: dict[str, ContractSpec], daily_dir: Path = DAILY_1D_DIR
) -> tuple[list[str], dict[str, str]]:
    """首年没有上年映射时，取上年交易日历和最后一个交易日盘前已锁定的合约。"""
    year = int(first_date[:4])
    if any(f.stem < first_date for f in (daily_dir / str(year)).glob("*.parquet")):
        return [], {}
    files = sorted((daily_dir / str(year - 1)).glob("*.parquet"))
    dates = [f.stem for f in files]
    if len(files) < 2:
        return dates, {}
    # 最后一个交易日盘前锁定的是倒数第二个交易日的主力。
    raw = pd.read_parquet(files[-2], columns=["code", "vol", "oi"])
    raw["trade_date"] = dates[-2]
    ranked, _ = _rank_daily_contracts(raw, specs)
    return dates, ranked.drop_duplicates("symbol").set_index("symbol")["instrument_id"].to_dict()


def build_daily_meta(
    years: list[int],
    specs: dict[str, ContractSpec],
    daily_dir: Path = DAILY_1D_DIR,
    output_meta_dir: Path = META_DIR,
    atr_period: int = 26,
    merge_existing: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """生成每日主力合约映射表与文华 26 周期相对 ATR 表，并落盘 Parquet。"""
    files = _collect_daily_files(years, daily_dir)
    if not files:
        raise FileNotFoundError(f"未找到日线 Parquet 文件: {daily_dir} (years={years})")

    frames = [
        pd.read_parquet(
            f,
            columns=["code", "date", "pre_close", "open", "high", "low", "close", "vol", "oi"],
        )
        for f in files
    ]
    raw = pd.concat(frames, ignore_index=True)
    raw["trade_date"] = raw["date"].astype(str)
    raw["year"] = raw["trade_date"].str.slice(0, 4).astype(int)
    # 先按全市场交易日历确定 W−1，避免新品种上市或缺行情时把周中当作周首。
    dates = pd.Index(sorted(raw["trade_date"].unique()))
    week = pd.to_datetime(dates, format="%Y%m%d").to_period("W-SUN")
    previous = dates.to_series().shift()
    week_ref = dates.to_series().groupby(week).transform("min").map(previous)

    # 1. 真实月度合约 -> 主力 & 次主力映射
    real_df, cont_df = _rank_daily_contracts(raw, specs)
    main_by_day = real_df.drop_duplicates(["trade_date", "symbol"]).set_index(
        ["trade_date", "symbol"]
    )["instrument_id"].to_dict()
    main_rows = []
    target = real_df[real_df["year"].isin(years)]
    for (td, sym), grp in target.groupby(["trade_date", "symbol"], sort=True):
        top = grp.iloc[0]
        second_inst = grp.iloc[1]["instrument_id"] if len(grp) > 1 else None
        main_rows.append(
            {
                "trade_date": td,
                "symbol": sym,
                "prev_main_contract": main_by_day.get((previous.at[td], sym)),
                "main_contract": top["instrument_id"],
                "second_contract": second_inst,
                "close": float(top["close"]),
                "vol": float(top["vol"]),
                "oi": float(top["oi"]),
            }
        )
    main_map_df = pd.DataFrame(main_rows)

    # 2. 连续主力日线 -> 文华 26 周期相对 ATR
    atr_parts = []
    for sym, grp in cont_df.groupby("symbol", sort=True):
        g = grp.set_index("trade_date", drop=False).reindex(dates)
        prev_c = g["pre_close"].where(g["pre_close"] > 0, g["close"].shift(1))
        tr = np.maximum(
            g["high"] - g["low"],
            np.maximum((g["high"] - prev_c).abs(), (g["low"] - prev_c).abs()),
        )
        g["atr26"] = tr.rolling(atr_period, min_periods=atr_period).mean()
        g["rel_atr"] = g["atr26"] / g["close"].replace(0, np.nan)
        g["week_ref_date"] = week_ref
        g["weekly_rel_atr"] = week_ref.map(g["rel_atr"])
        g["stop_pct"] = g["weekly_rel_atr"].map(map_rel_atr_to_stop_pct)
        atr_parts.append(
            g[g["year"].isin(years)][
                ["trade_date", "symbol", "open", "high", "low", "close", "vol",
                 "atr26", "rel_atr", "week_ref_date", "weekly_rel_atr", "stop_pct"]
            ]
        )
    atr_df = pd.concat(atr_parts, ignore_index=True) if atr_parts else pd.DataFrame()

    output_meta_dir.mkdir(parents=True, exist_ok=True)
    map_path = output_meta_dir / "main_contract_map.parquet"
    atr_path = output_meta_dir / "daily_atr.parquet"
    if merge_existing:
        main_map_df = _merge_meta_parquet(main_map_df, map_path, years)
        atr_df = _merge_meta_parquet(atr_df, atr_path, years)
    main_map_df.to_parquet(map_path, index=False)
    atr_df.to_parquet(atr_path, index=False)
    return main_map_df, atr_df


def previous_main_closes(main_map_df: pd.DataFrame) -> pd.DataFrame:
    """按全市场交易日对齐，D 行给出 D−1 真实主力的收盘价，换月日也不借用当日价格。"""
    closes = main_map_df.pivot(index="trade_date", columns="symbol", values="close")
    return closes.sort_index().shift(1)


def select_feasible_symbols(
    specs: dict[str, ContractSpec],
    latest_prices: dict[str, float],
    equity_base: float = 100_000.0,
    per_symbol_ratio: float = 0.05,
) -> pd.DataFrame:
    """按生效资金档位与各真实合约的可见价格列出资金准入名单。"""
    budget = equity_base * per_symbol_ratio
    rows = []
    for sym, spec in specs.items():
        if sym in TREASURY_SYMBOLS or sym not in latest_prices:
            continue
        price = float(latest_prices[sym])
        single_lot_margin, est_lots = spec.size_for_budget(price, budget)
        if est_lots:
            rows.append(
                {
                    "symbol": sym,
                    "name": spec.name,
                    "sector": spec.sector,
                    "price": price,
                    "single_lot_margin": round(single_lot_margin, 2),
                    "est_lots": est_lots,
                    "used_margin": round(est_lots * single_lot_margin, 2),
                }
            )
    columns = ["symbol", "name", "sector", "price", "single_lot_margin", "est_lots", "used_margin"]
    return pd.DataFrame(rows, columns=columns).sort_values("single_lot_margin", ignore_index=True)
