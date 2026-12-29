"""流式读取日/月 Tick zip，跳过连续合约，聚合 3m/5m/30m/60m 分钟 K 线与歧义裁决读取。"""

from __future__ import annotations

import io
import os
import re
import warnings
import zipfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .atr_and_universe import normalize_contract_id, prior_roll_calendar
from .paths import BARS_DIR, ContractSpec, DAILY_1D_DIR, TICK_2026_DIR, TICK_ARCHIVE_DIR

TIMEFRAMES = (3, 5, 30, 60)
ROLL_HISTORY_60M = 80
MONTH_ZIP_RE = re.compile(r"^(\d{6})")
DAY_CSV_RE = re.compile(r"^([A-Za-z]+\d{3,4})_(\d{8})\.csv$", re.IGNORECASE)
NEEDED_COLS = [
    "UpdateTime",
    "UpdateMillisec",
    "LastPrice",
    "Volume",
    "OpenInterest",
    "UpperLimitPrice",
    "LowerLimitPrice",
]


@dataclass(frozen=True)
class DayZipTask:
    year: int
    trade_date: str
    zip_path: Path
    members: tuple[str, ...]


def _hhmmss_to_sec(t_str: str) -> int:
    parts = t_str.split(":")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])


def _sec_to_hhmm(sec_in_day: int) -> str:
    sec_norm = sec_in_day % 86400
    hh = sec_norm // 3600
    mm = (sec_norm % 3600) // 60
    return f"{hh:02d}:{mm:02d}"


def build_session_minute_lookup(night_end: str | None) -> dict[int, tuple[int, int, str]]:
    """
    为指定夜盘收盘时间构建 (minute_key -> (is_day_session, session_min_idx, bar_time_HHMM)) 映射。
    minute_key = market_sec // 60，其中 market_sec 将 20:55:00~23:59:59 减去 20h，00:00:00~15:05:00 加上 4h。
    """
    lookup: dict[int, tuple[int, int, str]] = {}

    def _mkey(clock_sec: int) -> int:
        if clock_sec >= 20 * 3600 + 55 * 60:
            return (clock_sec - 20 * 3600) // 60
        return (clock_sec + 4 * 3600) // 60

    # 1. 夜盘分钟槽位（从 0 开始连续编号）
    if night_end:
        night_idx = 0
        # 21:00 ~ 22:59
        for m in range(21 * 60, 23 * 60):
            clock_sec = m * 60
            lookup[_mkey(clock_sec)] = (0, night_idx, _sec_to_hhmm(clock_sec))
            night_idx += 1
        if night_end in ("01:00", "02:30"):
            for m in range(23 * 60, 24 * 60):
                clock_sec = m * 60
                lookup[_mkey(clock_sec)] = (0, night_idx, _sec_to_hhmm(clock_sec))
                night_idx += 1
            end_min = 60 if night_end == "01:00" else 150
            for m in range(0, end_min):
                clock_sec = m * 60
                lookup[_mkey(clock_sec)] = (0, night_idx, _sec_to_hhmm(clock_sec))
                night_idx += 1

    # 2. 日盘分钟槽位（独立从 0 开始编号，确保日盘 09:00 永远对齐各周期起点）
    day_ranges = (
        (9 * 60, 10 * 60 + 15),
        (10 * 60 + 30, 11 * 60 + 30),
        (13 * 60 + 30, 15 * 60),
    )
    day_idx = 0
    for start_m, end_m in day_ranges:
        for m in range(start_m, end_m):
            clock_sec = m * 60
            lookup[_mkey(clock_sec)] = (1, day_idx, _sec_to_hhmm(clock_sec))
            day_idx += 1

    return lookup


_SESSION_LOOKUPS: dict[str | None, dict[int, tuple[int, int, str]]] = {
    ne: build_session_minute_lookup(ne) for ne in (None, "23:00", "01:00", "02:30")
}


def _map_clock_sec_to_1m_bucket(clock_sec: int, night_end: str | None) -> int | None:
    """将单条 Tick 的时钟秒数映射到 1 分钟桶 key；集合竞价归首分钟，收盘整点归最后一分钟，盘后丢弃。"""
    # 集合竞价：20:59 -> 21:00，08:59 -> 09:00
    if night_end and 20 * 3600 + 59 * 60 <= clock_sec < 21 * 3600:
        clock_sec = 21 * 3600
    elif 8 * 3600 + 59 * 60 <= clock_sec < 9 * 3600:
        clock_sec = 9 * 3600
    # 各小节收盘整点（如 10:15:00 / 11:30:00 / 15:00:00 / 23:00:00 / 01:00:00 / 02:30:00）回退 1 秒归入最后一分钟
    elif clock_sec in (10 * 3600 + 15 * 60, 11 * 3600 + 30 * 60, 15 * 3600):
        clock_sec -= 1
    elif night_end == "23:00" and clock_sec == 23 * 3600:
        clock_sec -= 1
    elif night_end == "01:00" and clock_sec == 1 * 3600:
        clock_sec -= 1
    elif night_end == "02:30" and clock_sec == 2 * 3600 + 30 * 60:
        clock_sec -= 1

    mkey = (clock_sec - 20 * 3600) // 60 if clock_sec >= 20 * 3600 + 55 * 60 else (clock_sec + 4 * 3600) // 60
    return mkey if mkey in _SESSION_LOOKUPS[night_end] else None


def _prepare_valid_ticks(df: pd.DataFrame, night_end: str | None) -> pd.DataFrame:
    """过滤无效价格与非交易时段 Tick，并按交易日循环时间键稳定排序。"""
    if df.empty:
        return pd.DataFrame()

    work = df.copy()
    work["LastPrice"] = pd.to_numeric(work["LastPrice"], errors="coerce")
    work = work[work["LastPrice"] > 0]
    if work.empty:
        return pd.DataFrame()

    work["_row_seq"] = np.arange(len(work), dtype=np.int64)
    times = work["UpdateTime"].astype(str).str.strip().tolist()
    millis = pd.to_numeric(work["UpdateMillisec"], errors="coerce").fillna(0).astype(int).tolist()

    clock_secs = [_hhmmss_to_sec(t) for t in times]
    mkeys = [_map_clock_sec_to_1m_bucket(cs, night_end) for cs in clock_secs]
    keep_mask = [mk is not None for mk in mkeys]
    if not any(keep_mask):
        return pd.DataFrame()

    work = work.loc[keep_mask].copy()
    work["_mkey"] = [mk for mk in mkeys if mk is not None]
    work["_market_ms"] = [
        ((cs - 20 * 3600) if cs >= 20 * 3600 + 55 * 60 else (cs + 4 * 3600)) * 1000 + ms
        for cs, ms, k in zip(clock_secs, millis, keep_mask)
        if k
    ]
    return work.sort_values(["_market_ms", "_row_seq"], kind="mergesort").reset_index(drop=True)


def aggregate_ticks_df_to_bars(
    df: pd.DataFrame,
    symbol: str,
    instrument_id: str,
    trade_date: str,
    night_end: str | None,
    timeframes: tuple[int, ...] = TIMEFRAMES,
) -> dict[int, pd.DataFrame]:
    """纯函数：将单日单合约 Tick DataFrame 聚合成多周期 OHLCV Parquet 结构。"""
    work = _prepare_valid_ticks(df, night_end)
    return _aggregate_valid_ticks(work, symbol, instrument_id, trade_date, night_end, timeframes)


def _aggregate_valid_ticks(
    work: pd.DataFrame,
    symbol: str,
    instrument_id: str,
    trade_date: str,
    night_end: str | None,
    timeframes: tuple[int, ...],
) -> dict[int, pd.DataFrame]:
    if work.empty:
        return {}

    lookup = _SESSION_LOOKUPS[night_end]
    # 先聚合成 1m 基础 bar
    g1 = work.groupby("_mkey", sort=True)
    m1 = pd.DataFrame(
        {
            "mkey": g1.groups.keys(),
            "open": g1["LastPrice"].first().values,
            "high": g1["LastPrice"].max().values,
            "low": g1["LastPrice"].min().values,
            "close": g1["LastPrice"].last().values,
            "cum_vol": pd.to_numeric(g1["Volume"].last(), errors="coerce").fillna(0).values,
            "open_interest": pd.to_numeric(g1["OpenInterest"].last(), errors="coerce").fillna(0).values,
            "upper_limit": pd.to_numeric(g1["UpperLimitPrice"].last(), errors="coerce").fillna(0).values,
            "lower_limit": pd.to_numeric(g1["LowerLimitPrice"].last(), errors="coerce").fillna(0).values,
        }
    )
    meta_1m = [lookup[k] for k in m1["mkey"]]
    m1["is_day"] = [x[0] for x in meta_1m]
    m1["sess_idx"] = [x[1] for x in meta_1m]
    m1["bar_time"] = [x[2] for x in meta_1m]
    m1 = m1.sort_values(["is_day", "sess_idx"]).reset_index(drop=True)

    # 累计成交量 -> 单根 1m 增量成交量
    prev_cum = m1["cum_vol"].shift(1).fillna(0.0)
    m1["volume"] = np.maximum(0.0, m1["cum_vol"] - prev_cum)

    results: dict[int, pd.DataFrame] = {}
    for tf in timeframes:
        m1["_tf_bucket"] = m1["sess_idx"] // tf
        gtf = m1.groupby(["is_day", "_tf_bucket"], sort=True)
        out = pd.DataFrame(
            {
                "trade_date": trade_date,
                "symbol": symbol,
                "instrument_id": instrument_id,
                "bar_time": gtf["bar_time"].first().values,
                "is_day": [int(k[0]) for k in gtf.groups.keys()],
                "bar_bucket": [int(k[1]) for k in gtf.groups.keys()],
                "open": gtf["open"].first().values.astype(np.float64),
                "high": gtf["high"].max().values.astype(np.float64),
                "low": gtf["low"].min().values.astype(np.float64),
                "close": gtf["close"].last().values.astype(np.float64),
                "volume": gtf["volume"].sum().values.astype(np.float64),
                "open_interest": gtf["open_interest"].last().values.astype(np.float64),
                "upper_limit": gtf["upper_limit"].last().values.astype(np.float64),
                "lower_limit": gtf["lower_limit"].last().values.astype(np.float64),
            }
        )
        out["bar_seq"] = np.arange(len(out), dtype=np.int32)
        results[tf] = out

    return results


def discover_tick_tasks(
    years: list[int],
    tick_2026_dir: Path = TICK_2026_DIR,
    tick_archive_dir: Path = TICK_ARCHIVE_DIR,
) -> list[DayZipTask]:
    """扫描年份对应的日 zip（2026）或月 zip（<=2025），拆分为按交易日处理的任务列表。"""
    tasks: list[DayZipTask] = []
    for year in sorted(set(years)):
        if year == 2026 and tick_2026_dir.exists():
            zips = sorted(tick_2026_dir.glob("2026*/*.zip"))
            for zp in zips:
                td = zp.stem[:8]
                if len(td) == 8 and td.isdigit():
                    tasks.append(DayZipTask(year=year, trade_date=td, zip_path=zp, members=()))
        else:
            y_dir = tick_archive_dir / str(year)
            if not y_dir.exists():
                continue
            for zp in sorted(y_dir.glob("*.zip")):
                if not MONTH_ZIP_RE.match(zp.stem):
                    continue
                with zipfile.ZipFile(zp) as zf:
                    by_day: dict[str, list[str]] = {}
                    for name in zf.namelist():
                        base = os.path.basename(name)
                        if not base or base.startswith(".") or "连续" in base:
                            continue
                        m = DAY_CSV_RE.match(base)
                        if m:
                            td = m.group(2)
                            by_day.setdefault(td, []).append(name)
                    for td in sorted(by_day):
                        tasks.append(
                            DayZipTask(year=year, trade_date=td, zip_path=zp, members=tuple(by_day[td]))
                        )
    return tasks


def _read_csv_from_zip(zf: zipfile.ZipFile, member: str) -> pd.DataFrame:
    raw_bytes = zf.read(member)
    for enc in ("gbk", "utf-8"):
        try:
            text = raw_bytes.decode(enc)
            return pd.read_csv(io.StringIO(text), usecols=NEEDED_COLS)
        except UnicodeDecodeError:
            continue
    text = raw_bytes.decode("gbk", errors="replace")
    return pd.read_csv(io.StringIO(text), usecols=NEEDED_COLS)


def _process_single_day_task(
    task: DayZipTask,
    target_symbols: set[str],
    night_end_map: dict[str, str | None],
    allowed_contracts: dict[tuple[str, str], set[str]] | None,
) -> dict[tuple[str, int], pd.DataFrame]:
    """在子进程中处理单日 zip（或月 zip 中的单日切片），返回 {(symbol, tf): DataFrame}。"""
    day_results: dict[tuple[str, int], list[pd.DataFrame]] = {}
    with zipfile.ZipFile(task.zip_path) as zf:
        candidates = task.members if task.members else zf.namelist()
        for member in candidates:
            base = os.path.basename(member)
            if not base or base.startswith(".") or "连续" in base:
                continue
            m = DAY_CSV_RE.match(base)
            if not m:
                continue
            raw_inst, csv_date = m.group(1), m.group(2)
            if csv_date != task.trade_date:
                continue
            sym = re.match(r"^([A-Za-z]+)", raw_inst).group(1).upper()
            if sym not in target_symbols:
                continue
            std_inst = normalize_contract_id(raw_inst, task.trade_date)
            if std_inst is None:
                continue
            if allowed_contracts is not None:
                valid_set = allowed_contracts.get((task.trade_date, sym))
                if not valid_set or std_inst not in valid_set:
                    continue

            tick_df = _read_csv_from_zip(zf, member)
            bars_by_tf = aggregate_ticks_df_to_bars(
                tick_df,
                symbol=sym,
                instrument_id=std_inst,
                trade_date=task.trade_date,
                night_end=night_end_map.get(sym),
            )
            for tf, bdf in bars_by_tf.items():
                if not bdf.empty:
                    day_results.setdefault((sym, tf), []).append(bdf)

    return {k: pd.concat(v, ignore_index=True) for k, v in day_results.items()}


def _merge_bars(parts: list[pd.DataFrame]) -> pd.DataFrame:
    return (
        pd.concat(parts, ignore_index=True)
        .sort_values(["trade_date", "instrument_id", "bar_seq"], kind="stable")
        .drop_duplicates(["trade_date", "instrument_id", "is_day", "bar_bucket"], keep="last")
        .reset_index(drop=True)
    )


def backfill_roll_history(
    year: int,
    specs: dict[str, ContractSpec],
    target_symbols: set[str],
    main_map_df: pd.DataFrame,
    output_bars_dir: Path = BARS_DIR,
    tick_2026_dir: Path = TICK_2026_DIR,
    tick_archive_dir: Path = TICK_ARCHIVE_DIR,
    daily_dir: Path = DAILY_1D_DIR,
) -> dict[str, int]:
    """换月盘前沿新合约逐日回看，补齐缺失合约日的所有周期，返回当年新增的 5m 行数。"""
    dates = sorted(d for d in main_map_df["trade_date"].unique() if year - 1 <= int(d[:4]) <= year + 1)
    prior_locked = {}
    if dates and dates[0].startswith(str(year)):
        prior_dates, prior_locked = prior_roll_calendar(dates[0], specs, daily_dir)
        dates = prior_dates + dates
    index = {td: i for i, td in enumerate(dates)}
    added = defaultdict(int)
    selected = main_map_df[main_map_df["symbol"].isin(target_symbols)]
    for sym, group in selected.groupby("symbol"):
        locked = group.set_index("trade_date")["prev_main_contract"].reindex(dates)
        if sym in prior_locked:
            locked.at[prior_dates[-1]] = prior_locked[sym]
        previous = locked.shift()
        rolls = locked[previous.notna() & locked.notna() & locked.ne(previous)]
        if rolls.empty:
            continue

        counts = {}
        for y in (year - 1, year, year + 1):
            path = output_bars_dir / "60m" / str(y) / f"{sym}.parquet"
            if path.exists():
                history = pd.read_parquet(path, columns=["instrument_id", "trade_date"])
                counts.update(history.groupby(["instrument_id", "trade_date"]).size().to_dict())

        updates = defaultdict(list)
        night_end = specs[sym].night_end
        for td, contract in rolls.items():
            # 单独重建往年时，也要保住下一年已落盘的年初换月所需的历史。
            if int(td[:4]) not in (year, year + 1) or (contract, td) not in counts:
                continue
            n = 0
            for i in range(index[td] - 1, -1, -1):
                day = dates[i]
                key = (contract, day)
                if key not in counts:
                    if int(td[:4]) > year and int(day[:4]) != year:
                        break
                    ticks = load_contract_ticks(day, contract, night_end, tick_2026_dir, tick_archive_dir)
                    if ticks.empty:
                        break
                    bars = _aggregate_valid_ticks(ticks, sym, contract, day, night_end, TIMEFRAMES)
                    for tf, frame in bars.items():
                        updates[(day[:4], tf)].append(frame)
                    counts[key] = len(bars[60])
                n += counts[key]
                if n >= ROLL_HISTORY_60M:
                    break
            if n < ROLL_HISTORY_60M and int(td[:4]) == year:
                warnings.warn(f"{td} 换月到 {contract}，盘前连续 60m 仅 {n} 根", stacklevel=2)

        for (bar_year, tf), parts in updates.items():
            path = output_bars_dir / f"{tf}m" / bar_year / f"{sym}.parquet"
            if tf == 5 and int(bar_year) == year:
                added[sym] += sum(map(len, parts))
            if path.exists():
                parts.insert(0, pd.read_parquet(path))
            path.parent.mkdir(parents=True, exist_ok=True)
            _merge_bars(parts).to_parquet(path, index=False)
    return dict(added)


def build_bars_for_year(
    year: int,
    specs: dict[str, ContractSpec],
    target_symbols: set[str],
    main_map_df: pd.DataFrame | None = None,
    only_main_and_second: bool = True,
    workers: int = 6,
    output_bars_dir: Path = BARS_DIR,
    tick_2026_dir: Path = TICK_2026_DIR,
    tick_archive_dir: Path = TICK_ARCHIVE_DIR,
    daily_dir: Path = DAILY_1D_DIR,
) -> dict[str, int]:
    """并发聚合某一年份的 3m/5m/30m/60m 分钟 K 线并按品种落盘 Parquet。"""
    tasks = discover_tick_tasks([year], tick_2026_dir=tick_2026_dir, tick_archive_dir=tick_archive_dir)
    if not tasks:
        raise FileNotFoundError(f"未找到 {year} 年的 Tick zip 文件")

    allowed_contracts: dict[tuple[str, str], set[str]] | None = None
    if only_main_and_second and main_map_df is not None and not main_map_df.empty:
        allowed_contracts = {}
        sub = main_map_df[
            main_map_df["trade_date"].str.startswith(str(year)) & main_map_df["symbol"].isin(target_symbols)
        ]
        for row in sub.itertuples(index=False):
            cset = {row.main_contract}
            if row.second_contract:
                cset.add(row.second_contract)
            # 换月时，盘前锁定的合约可能已退出当天成交量前两名。
            if row.prev_main_contract:
                cset.add(row.prev_main_contract)
            allowed_contracts[(row.trade_date, row.symbol)] = cset

    night_end_map = {sym: spec.night_end for sym, spec in specs.items()}
    collected: dict[tuple[str, int], list[pd.DataFrame]] = {}

    if workers <= 1:
        for t in tasks:
            res = _process_single_day_task(t, target_symbols, night_end_map, allowed_contracts)
            for k, df in res.items():
                collected.setdefault(k, []).append(df)
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(_process_single_day_task, t, target_symbols, night_end_map, allowed_contracts)
                for t in tasks
            ]
            for fut in as_completed(futs):
                res = fut.result()
                for k, df in res.items():
                    collected.setdefault(k, []).append(df)

    written_counts: dict[str, int] = {}
    for tf in TIMEFRAMES:
        tf_dir = output_bars_dir / f"{tf}m" / str(year)
        tf_dir.mkdir(parents=True, exist_ok=True)
        for sym in sorted(target_symbols):
            parts = collected.get((sym, tf))
            if not parts:
                continue
            merged = _merge_bars(parts)
            merged.to_parquet(tf_dir / f"{sym}.parquet", index=False)
            if tf == 5:
                written_counts[sym] = len(merged)

    if main_map_df is not None and not main_map_df.empty:
        added = backfill_roll_history(
            year, specs, target_symbols, main_map_df, output_bars_dir, tick_2026_dir, tick_archive_dir, daily_dir
        )
        for sym, count in added.items():
            written_counts[sym] = written_counts.get(sym, 0) + count
    return written_counts


def load_contract_ticks(
    trade_date: str,
    instrument_id: str,
    night_end: str | None,
    tick_2026_dir: Path = TICK_2026_DIR,
    tick_archive_dir: Path = TICK_ARCHIVE_DIR,
) -> pd.DataFrame:
    """按需读取指定交易日与标准合约的原始连续时段 Tick，用于歧义 K 线先后顺序裁决。"""
    year = int(trade_date[:4])
    month = trade_date[:6]
    if year == 2026 and tick_2026_dir.exists():
        zip_candidates = [tick_2026_dir / month / f"{trade_date}.zip"]
    else:
        y_dir = tick_archive_dir / str(year)
        zip_candidates = sorted(y_dir.glob(f"{month}*.zip")) if y_dir.exists() else []

    target_norm = instrument_id.upper()
    for zp in zip_candidates:
        if not zp.exists():
            continue
        with zipfile.ZipFile(zp) as zf:
            for member in zf.namelist():
                base = os.path.basename(member)
                m = DAY_CSV_RE.match(base)
                if not m or m.group(2) != trade_date:
                    continue
                std = normalize_contract_id(m.group(1), trade_date)
                if std == target_norm:
                    raw_df = _read_csv_from_zip(zf, member)
                    df = _prepare_valid_ticks(raw_df, night_end)
                    if df.empty:
                        return df
                    lookup = _SESSION_LOOKUPS[night_end]
                    df["is_day"] = [lookup[k][0] for k in df["_mkey"]]
                    df["sess_idx"] = [lookup[k][1] for k in df["_mkey"]]
                    return df
    return pd.DataFrame()
