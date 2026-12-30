"""为 Step 3 生成 25 组对照及试点输入，返回内存明细，不写历史研究文件。"""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import lru_cache
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pc
from numpy.lib.stride_tricks import sliding_window_view

from src.atr_and_universe import normalize_contract_id, previous_main_closes
from src.exit_engine import AccountConfig, build_trade_plan
from src.paths import (
    BARS_DIR,
    META_DIR,
    PROJECT_ROOT,
    TICK_2026_DIR,
    TICK_ARCHIVE_DIR,
    load_contract_specs,
)
from src.tick_aggregator import (
    _SESSION_LOOKUPS,
    DAY_CSV_RE,
    _map_clock_sec_to_1m_bucket,
    load_contract_ticks,
)

from .window import windows

ROOT = Path(__file__).resolve().parent
START, END, LAST = "20250407", "20260604", "20260605"
TIMES = [
    "21:30",
    "22:00",
    "22:30",
    "23:00",
    "23:30",
    "00:00",
    "00:30",
    "01:00",
    "01:30",
    "02:00",
    "02:30",
    "-",
    "09:30",
    "10:00",
    "10:45",
    "11:15",
    "13:45",
    "14:15",
    "14:45",
    "15:00",
]


def groups_of(specs):
    groups = defaultdict(list)
    for sym, spec in specs.items():
        groups[spec.sector].append(sym)
    # 与参数手册的 14 板块样本一致，排除没有完整可比历史及没有同组品种的板块。
    return [
        sorted(v)
        for k, v in groups.items()
        if len(v) == 2
        or k
        in {"rubber", "chem_chlor_alkali_bm", "agri_meal", "agri_oil", "black", "chem_oil", "chem_polyester"}
    ]


@lru_cache(None)
def lookup(end):
    v = np.full(86400, -1, dtype=np.int32)
    for sec in range(86400):
        key = _map_clock_sec_to_1m_bucket(sec, end)
        if key is not None:
            day, minute, _ = _SESSION_LOOKUPS[end][key]
            v[sec] = minute * 60 + (sec % 60) + day * 12 * 1800
    return v


types = {
    "UpdateTime": pa.time32("s"),
    "UpdateMillisec": pa.int32(),
    "LastPrice": pa.float64(),
    "Volume": pa.int64(),
}
readopt = pc.ReadOptions(use_threads=False, block_size=2**21)
conv = pc.ConvertOptions(include_columns=list(types), column_types=types)


def transform(b, end):
    df = pc.read_csv(pa.BufferReader(b), read_options=readopt, convert_options=conv)
    clock = df[0].combine_chunks().cast(pa.int32()).to_numpy()
    price = df[2].combine_chunks().to_numpy()
    vol = df[3].combine_chunks().to_numpy()
    millis = df[1].combine_chunks().to_numpy()
    pos = lookup(end)[clock]
    mask = (pos >= 0) & (price > 0)
    clock, price, vol, millis, pos = (v[mask] for v in (clock, price, vol, millis, pos))
    order = (clock + 14400) % 86400 * 1000 + millis
    if np.any(np.diff(order) < 0):
        o = np.argsort(order, kind="stable")
        price, vol, pos, clock, millis = (v[o] for v in (price, vol, pos, clock, millis))
    trade = vol > np.r_[0, vol[:-1]]
    vals = price[trade]
    idx = pos[trade] // 1800
    if not len(vals):
        return []
    st = np.r_[0, 1 + np.nonzero(idx[1:] != idx[:-1])[0]]
    en = np.r_[st[1:], len(idx)]
    out = []
    for u, z in zip(st, en):
        a = vals[u:z]
        out.append((idx[u], a.max(), a.min(), a[-1], np.unique(a), a[0]))
    return out


def readzip(args):
    path, contracts = args
    result = []
    members = []
    with zipfile.ZipFile(path) as z:
        for item in z.infolist():
            hit = DAY_CSV_RE.match(os.path.basename(item.filename))
            if not hit:
                continue
            symbol, day = hit.groups()
            if day not in contracts:
                continue
            inst = normalize_contract_id(symbol, day)
            if inst not in contracts[day]:
                continue
            end = contracts[day][inst]
            members.append((day, inst, item.CRC, item.file_size))
            for ix, h, low, c, prices, opening in transform(z.read(item), end):
                result.append((day, inst, int(ix), h, low, c, prices, opening))
    return result, members


def transactions(main, specs):
    """只用有新增成交的快照。板块比较和带内成交都按锁定的真实合约。"""
    schedule = defaultdict(lambda: defaultdict(dict))
    for row in main.itertuples():
        day, inst = row.trade_date, row.prev_main_contract
        if not ("20250331" <= day <= LAST) or pd.isna(inst):
            continue
        if day.startswith("2026"):
            path = TICK_2026_DIR / day[:6] / (day + ".zip")
        else:
            (path,) = (TICK_ARCHIVE_DIR / "2025").glob(day[:6] + "*.zip")
        schedule[path][day][inst] = None if row.symbol == "UR" else specs[row.symbol].night_end
    result = []
    members = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for rows, items in pool.map(readzip, schedule.items()):
            result.extend(rows)
            members.extend(items)
    df = pd.DataFrame(result, columns=["day", "inst", "ix", "high", "low", "close", "prices", "open"])
    assert not df.duplicated(["day", "inst", "ix"]).any()
    return df, hashlib.sha256(json.dumps(sorted(members)).encode()).hexdigest()


def actual(g, tf):
    d = g.ordinal.to_numpy(dtype=int)
    tm = (g.is_day.to_numpy() * 12 + g.bar_bucket.to_numpy() * (tf // 30)).astype(int)
    return d, tm, 20 * d + tm


def marks(h, low, k):
    def hit(v):
        out = np.zeros(len(v), dtype=bool)
        if len(v) > 2 * k:
            q = sliding_window_view(v, 2 * k + 1)
            out[k : len(v) - k] = (q[:, k] > q[:, :k].max(axis=1)) & (q[:, k] >= q[:, k + 1 :].max(axis=1))
        return out

    hi = hit(h)
    lo = hit(-low)
    sg = hi.astype(int) - lo.astype(int)
    return np.where(hi | lo)[0].tolist(), sg, np.where(hi, h, low)


def points(hi, dirn, prices, q0, q1):
    # 同根高低点顺序不明时从下一转折重起，连续同类点留更极端者。
    if q1 < q0:
        return []
    p = []
    for j in hi[bisect_right(hi, q0 - 1) : bisect_right(hi, q1)]:
        if not dirn[j]:
            p.clear()
            continue
        if p and dirn[j] == dirn[p[-1]]:
            if dirn[j] * (prices[j] - prices[p[-1]]) > 0:
                p[-1] = j
        else:
            p.append(j)
    return p[-4:]


def trend(ar, k, first):
    h, low = ar
    hh, dirn, v = marks(h, low, k)
    ret = np.zeros(len(h), int)
    for d in range(max(60, first), len(h)):
        if not np.all(np.isfinite(h[d - 60 : d])):
            continue
        pp = points(hh, dirn, v, d - 60 + k, d - 1 - k)
        if len(pp) < 4:
            continue
        j, q, b, e = pp
        u = np.sign(v[b] - v[j])
        p = np.sign(v[e] - v[q])
        if u == p:
            ret[d] = p
    return ret


def readcand(sym, tf, dates):
    z = pd.concat(
        [
            pd.read_parquet(
                BARS_DIR / (str(tf) + "m") / str(y) / (sym + ".parquet"),
                columns=[
                    "trade_date",
                    "instrument_id",
                    "is_day",
                    "bar_bucket",
                    "open",
                    "high",
                    "low",
                    "close",
                ],
            )
            for y in (2025, 2026)
        ]
    )
    z["ordinal"] = z.trade_date.map(dates)
    return (
        z[z.trade_date <= LAST]
        .sort_values(["instrument_id", "trade_date", "is_day", "bar_bucket"])
        .reset_index(drop=True)
    )


def pushes(lock, atr, ts, smaller, diag, k, tick, first, last):
    """确认时回看 80 根 60m。先登记替代旧轮的新推动，再应用带宽共同选样条件。"""
    for inst, u in ts.groupby("instrument_id"):
        if len(u) < 80 or not any(lock[first:] == inst):
            continue
        d, ts0, time = actual(u, 60)
        o, h, low, c = u[["open", "high", "low", "close"]].values.T
        hh, n, v = marks(h, low, k)
        b30 = smaller[inst]
        dd, ix, when = actual(b30, 30)
        H, L = b30[["high", "low"]].values.T
        edge = np.searchsorted(when, time + 1, side="right") - 1
        assert (edge >= 0).all()
        starts = np.r_[0, np.where(np.diff(d) > 1)[0] + 1]
        startidx = np.maximum.accumulate(np.where(np.isin(np.arange(len(u)), starts), np.arange(len(u)), 0))
        new = []
        matches = []
        for e in hh:
            fi = e + k
            if fi < 79 or d[fi] < first or n[e] == 0 or d[fi] > last + 1:
                continue
            if lock[d[fi]] != inst:
                continue
            pv = points(hh, n, v, fi - 79 + k, e)
            if len(pv) != 4 or pv[-1] != e:
                continue
            j, q, b, e = pv
            sg = n[e]
            if not (sg * (v[e] - v[q]) > 0 and sg * (v[b] - v[j]) > 0):
                continue
            new.append(edge[fi])
            if d[fi] > last or sg != diag[d[fi]]:
                continue
            if fi - startidx[fi] < 79 or q + k >= e or np.any(lock[d[e] : d[fi] + 1] != inst):
                continue
            x = sg * v[b]
            y = sg * v[e]
            z = sg * v[q]
            w = max(sg * o[q], sg * c[q])
            if not np.isfinite(atr[d[e] - 1]):
                continue
            width = max(1, int(0.20 * atr[d[e] - 1] / tick + 1e-8)) * tick
            if min(w, z - width) <= x or z + width >= y:
                continue
            lows = L if sg == 1 else -H
            highs = H if sg == 1 else -L
            ei = bisect_right(when, time[e] - 1)
            if highs[ei] != y:
                ei += 1
            if highs[ei] != y:
                continue
            if lows[ei] <= z + width or lows[ei + 1 : edge[fi] + 1].min() <= x:
                continue
            matches.append((inst, sg, d[fi], edge[fi], ei, x, y, z, w, d[b], ts0[b]))
        for info in matches:
            yield info, (dd, ix), new


def admissions(main, atr_meta, specs, trades, trace):
    cal = sorted(main.trade_date[main.trade_date <= LAST].unique())
    dates = {day: i for i, day in enumerate(cal)}
    first, last = dates[START], dates[END]
    raw = trades.set_index(["day", "inst", "ix"])
    price_lookup = raw.prices.to_dict()
    closes = raw.close.to_dict()
    pool = []
    studies = []
    for sym, spec in specs.items():
        daily = atr_meta[atr_meta.symbol == sym].set_index("trade_date").reindex(cal)
        lock = main[main.symbol == sym].set_index("trade_date").reindex(cal).prev_main_contract.to_numpy()
        hourly = readcand(sym, 60, dates)
        small = {inst: part for inst, part in readcand(sym, 30, dates).groupby("instrument_id")}
        daily_direction = {
            kd: trend((daily.high.to_numpy(), daily.low.to_numpy()), kd, first) for kd in range(1, 6)
        }
        for kd, k in product(range(1, 6), repeat=2):
            diag = daily_direction[kd]
            pair = f"{kd}/{k}"
            for info, bars, updates in pushes(
                lock, daily.atr26.to_numpy(), hourly, small, diag, k, spec.tick_size, first, last
            ):
                inst, sg, day, confirmed, ei, b, e, q, edge, bd, bi = info
                dd, ix = bars
                end = (
                    updates[bisect_right(updates, confirmed)]
                    if bisect_right(updates, confirmed) < len(updates)
                    else len(dd)
                )
                pid = len(studies)
                hit = -1
                pivot = np.inf
                turn = None
                signal = -1
                joins = 0
                in_pool = False
                reason = "replacement" if end < len(dd) else "data_end"
                boundary = end

                def stamp(i, dd=dd, ix=ix):
                    return f"{cal[dd[i]]}.{ix[i]:02d}" if 0 <= i < len(dd) else ""

                btime = f"{cal[bd]}.{bi:02d}"
                etime = f"{cal[dd[ei]]}.{ix[ei] - ix[ei] % 2:02d}"
                key = f"{inst}/{sg}/{btime}@{sg * b:g}/{etime}@{sg * e:g}"
                first_i = -1
                for i in range(ei + 1, end):
                    d = dd[i]
                    if lock[d] != inst or (d > day and diag[d] != sg) or dd[i] > dd[i - 1] + 1:
                        reason = "roll" if lock[d] != inst else "daily" if diag[d] != sg else "gap"
                        boundary = i
                        break
                    prices = price_lookup[cal[d], inst, ix[i]]
                    lo, hi = (prices[0], prices[-1]) if sg == 1 else (-prices[-1], -prices[0])
                    close = sg * closes[cal[d], inst, ix[i]]
                    if lo <= b or hi > e or close < edge:
                        reason = "B" if lo <= b else "E" if hi > e else "band"
                        boundary = i
                        break
                    if (
                        hit < 0
                        and lo <= q
                        and hi >= edge
                        and ((sg * prices >= edge) & (sg * prices <= q)).any()
                    ):
                        hit = i
                    if lo < pivot:
                        if in_pool and pair == trace["pair"]:
                            trace["ends"].append((key, joins, stamp(i), "refresh"))
                        pivot, turn, ext_at = lo, hi, i
                        signal = -1
                        in_pool = False
                    if signal < 0 and hit >= 0 and i > max(hit, ext_at) and close > turn:
                        signal = i
                    if i < confirmed or signal < 0:
                        continue
                    if not in_pool:
                        joins += 1
                    if first_i < 0:
                        first_i = i
                    if pair == trace["pair"]:
                        trace["membership"].append(
                            (
                                key,
                                cal[d],
                                ix[i],
                                joins,
                                sg * pivot,
                                sg * turn,
                                stamp(ext_at),
                                stamp(signal),
                                sg * close,
                            )
                        )
                    pool.append(
                        (
                            pid,
                            pair,
                            sym,
                            inst,
                            sg,
                            cal[bd],
                            TIMES[bi + 1 if bi != 10 else 10],
                            sg * b,
                            cal[dd[ei]],
                            TIMES[ix[ei]],
                            sg * e,
                            sg * q,
                            sg * edge,
                            cal[day],
                            TIMES[ix[confirmed]],
                            cal[dd[hit]],
                            TIMES[ix[hit]],
                            cal[dd[signal]],
                            TIMES[ix[signal]],
                            cal[d],
                            ix[i],
                            joins,
                            sg * pivot,
                            sg * turn,
                            sg * close,
                        )
                    )
                    in_pool = True
                if pair == trace["pair"]:
                    if in_pool:
                        trace["ends"].append((key, joins, stamp(boundary), reason))
                    trace["pushes"].append(
                        (
                            key,
                            sym,
                            inst,
                            sg,
                            spec.sector,
                            sg * b,
                            sg * e,
                            sg * q,
                            sg * edge,
                            stamp(ei),
                            stamp(confirmed),
                            stamp(hit),
                            stamp(first_i),
                            dd[first_i] - day if first_i >= 0 else -1,
                            reason,
                        )
                    )
                studies.append((pid, pair, sym, inst, sg, cal[day], joins))
    df = pd.DataFrame(
        pool,
        columns=[
            "pid",
            "pair",
            "sym",
            "inst",
            "sg",
            "b_day",
            "b_60m_end",
            "B",
            "e_day",
            "e_30m_end",
            "E",
            "Q",
            "edge",
            "conf_day",
            "conf_time",
            "hit_day",
            "hit_time",
            "turn_day",
            "turn_time",
            "day",
            "ix",
            "nth",
            "extreme2",
            "turn2",
            "c2",
        ],
    )
    df["first_day"] = df.groupby("pid").day.transform("first")
    df["first_ix"] = df.groupby("pid").ix.transform("first")
    df["first_time"] = df.first_ix.map(TIMES.__getitem__)
    return df, pd.DataFrame(studies, columns=["pid", "pair", "sym", "inst", "sg", "conf_day", "joins"])


def step3(day, sector, syms, insts, seq, C, H, L, scale):
    # 序号 0 是参照。其余序号严格按交易时间递增。
    frames = {
        t: {
            sym: {"reference": C[0, j], "close": C[t, j], "high": H[t, j], "low": L[t, j]}
            for j, sym in enumerate(syms)
        }
        for t in range(1, len(seq))
    }
    for sg in (1, -1):
        for t, sym, r in windows(frames, syms, sg):
            if r["state"] == "no_window":
                continue
            j = syms.index(sym)
            origin = r["origin"] - 1
            pivot = r["pivot"]
            age = t - pivot
            status = {"opening": "first_bar", "fresh": "new_extreme"}.get(r["state"], r["state"])
            unit = C[origin, j] * scale[j]
            ext = r["window_extreme"]
            yield (
                day,
                sector,
                sym,
                insts[j],
                sg,
                seq[t],
                TIMES[seq[t]],
                TIMES[seq[origin]],
                status,
                ext,
                r["turn"],
                C[t, j],
                age,
                max(sg * C[origin, j] - sg * ext, 0) / unit,
                (sg * C[t, j] - sg * ext) / unit,
                (sg * C[t, j] - sg * C[pivot, j]) / unit / age if age else np.nan,
                bool(r["retest"]),
                r["last_test"] if r["last_test"] is not None else np.nan,
                r["alive"],
                seq[t + 1] if t + 1 < len(seq) else np.nan,
                seq[t + 2] if t + 2 < len(seq) else np.nan,
                C[t + 1, j] if t + 1 < len(seq) else np.nan,
                C[t + 2, j] if t + 2 < len(seq) else np.nan,
            )


def compare_market(main, atr_meta, specs, trades, sessions, trace, prior_close=True):
    groups = groups_of(specs)
    symbols = [s for group in groups for s in group]
    calendar = sorted(main.trade_date.unique())
    prev = dict(zip(calendar[1:], calendar))
    locked = main[main.trade_date.between(START, END) & main.symbol.isin(symbols)][
        ["trade_date", "symbol", "prev_main_contract"]
    ].rename(columns={"prev_main_contract": "inst"})
    locked = locked.merge(
        atr_meta[["trade_date", "symbol", "weekly_rel_atr"]],
        on=["trade_date", "symbol"],
        validate="one_to_one",
    )
    locked["prev"] = locked.trade_date.map(prev)
    tail = pd.concat(
        [
            pd.read_parquet(
                BARS_DIR / "30m" / str(y) / (sym + ".parquet"),
                columns=["trade_date", "instrument_id", "bar_bucket", "is_day", "close"],
            )
            for sym in symbols
            for y in (2025, 2026)
        ]
    )
    tail = tail[(tail.is_day == 1) & (tail.bar_bucket == 7)].rename(
        columns={"trade_date": "prev", "instrument_id": "inst", "close": "previous"}
    )
    locked = locked.merge(
        tail[["prev", "inst", "previous"]], on=["prev", "inst"], how="left", validate="one_to_one"
    )
    assert locked.previous.notna().all() and locked.weekly_rel_atr.gt(0).all()
    meta = {(r.trade_date, r.symbol): (r.inst, r.weekly_rel_atr, r.previous) for r in locked.itertuples()}
    marks = {(r.day, r.inst, r.ix): (r.close, r.high, r.low, r.open) for r in trades.itertuples()}
    days = sorted(locked.trade_date.unique())
    if days != [d for d in sessions if START <= d <= END]:
        raise ValueError("日线与冻结交易日历不符")
    timing = {None: 0, "23:00": 4, "01:00": 8, "02:30": 11}
    rows = []
    for syms in groups:
        night_bars = min(timing[None if sym == "UR" else specs[sym].night_end] for sym in syms)
        for day in days:
            seq = (list(range(night_bars)) if sessions[day] else []) + list(range(12, 19))
            insts, rel, ref = zip(*(meta[day, sym] for sym in syms))
            sector = specs[syms[0]].sector
            if night_bars != trace["slots"][sector]:
                raise ValueError(f"板块交易时段变化 {sector}")
            C, H, L, O = np.asarray([[marks[day, inst, i] for inst in insts] for i in seq]).transpose(2, 0, 1)
            if prior_close and (day, sector) in trace["required"]:
                for j, sym in enumerate(syms):
                    for t, slot in enumerate(seq):
                        trace["bars"].append(
                            (day, sector, sym, insts[j], slot, ref[j], O[t, j], H[t, j], L[t, j], C[t, j])
                        )
            if prior_close:
                seq = [19] + seq
                C, H, L = [np.vstack([ref, x]) for x in (C, H, L)]
            rows.extend(step3(day, "/".join(syms), syms, insts, seq, C, H, L, np.asarray(rel)))
    return pd.DataFrame(
        rows,
        columns=[
            "day",
            "sector",
            "sym",
            "inst",
            "sg",
            "ix",
            "time",
            "start",
            "status",
            "extreme3",
            "turn3",
            "close",
            "N",
            "depth",
            "F",
            "V",
            "retest",
            "old",
            "held_advantage",
            "next_ix",
            "second_ix",
            "next_close",
            "second_close",
        ],
    )


PUSH_KEY = ["inst", "sg", "b_day", "b_60m_end", "B", "e_day", "e_30m_end", "E"]
BOOK = ["sector", "day", "ix", "sg"]


def outcome(row, tape):
    """同日后两根完整共同 K 线。高低价只衡量原极值是否被破坏，不模拟交易。"""
    stop = int(row.second_ix)
    f = tape[row.day, row.inst]
    prices = f[(f[:, 0] > row.ix) & (f[:, 0] <= stop)]
    adverse = prices[:, 2].min() < row.extreme2 if row.sg == 1 else prices[:, 1].max() > row.extreme2
    favourable = prices[:, 1].max() > row.E if row.sg == 1 else prices[:, 2].min() < row.E
    return bool(adverse), bool(favourable)


def study(pool, board, trades, universe):
    # 观察期限锁定在首日第一次连续在池区间；保留跨日及重新入池的单独审计字段。
    book = pool.merge(board, on=["day", "sym", "inst", "sg", "ix"], validate="many_to_one")
    assert book.c2.eq(book.close).all()
    book["confirmed"] = book.status.eq("confirmed")
    life = book[(book.day == book.first_day) & book.nth.eq(1)]
    first = life.drop_duplicates("pid").set_index("pid")
    wait = life[life.confirmed].drop_duplicates("pid").set_index("pid")
    first["wait_time"] = wait.time
    first["wait_bars"] = life.groupby("pid").cumcount()[life.confirmed].groupby(life.pid).first()
    first["wait_close"] = wait.close
    first["confirm_after"] = np.select([first.confirmed, first.wait_time.notna()], ["now", "later"], "none")
    tape = {
        (d, inst): g[["ix", "high", "low"]].to_numpy()
        for (d, inst), g in trades.groupby(["day", "inst"], sort=False)
    }
    for r in first[first.second_ix.notna()].itertuples():
        first.loc[r.Index, ["break_own_2", "break_E_2"]] = outcome(r, tape)
    # 每个候选的策略起点只取一次。新窗口首根、重置、极值刷新互斥。
    first["move_2"] = np.sign(first.sg * (first.second_close - first.close))
    admissions = (
        pool.drop_duplicates("pid")
        .set_index("pid")
        .drop(columns=["day", "ix", "nth", "turn2", "extreme2", "c2"])
    )
    admissions = admissions.join(first.drop(columns=first.columns.intersection(admissions.columns)))
    admissions["scope"] = np.select(
        [~admissions.sym.isin(universe), admissions.first_day.gt(END), admissions.status.isna()],
        ["outside_groups", "after_end", "no_first_interval"],
        "included",
    )
    any_day = book.drop_duplicates("pid").set_index("pid")
    admissions["ever_day"] = any_day.day
    admissions["ever_time"] = any_day.time
    admissions["ever_nth"] = any_day.nth
    admissions["ever_status"] = any_day.status
    # 同段推动跨参数组重复时保留最早可比点，同时刻按参数编号选；不能用未来表现挑组。
    admissions["representative"] = False
    eligible = admissions[admissions.scope == "included"].sort_values(["day", "ix", "pair"])
    admissions.loc[eligible.drop_duplicates(PUSH_KEY).index, "representative"] = True
    conflicts = book[book.groupby(BOOK + ["pair"]).confirmed.transform("nunique") > 1]
    return admissions.reset_index(), conflicts.sort_values(BOOK + ["pair", "sym"])


def market_minutes(t):
    h, m = map(int, t[:5].split(":"))
    return ((h + 4) % 24) * 60 + m


def check_signals(board, pool, universe):
    # CSV 原有 scheme 是微观触发方案，不能当成本试验的 A、B、C。先按信号时刻匹配，再合并同笔模拟成交。
    fills = pd.read_csv(PROJECT_ROOT / "output/fill_trades.csv", dtype={"entry_date": str})
    records = []
    for r in fills.itertuples():
        sym, inst, day, sg = r.symbol, r.instrument_id, r.entry_date, r.direction
        at = market_minutes(r.signal_time)
        instrument = (board.inst == inst) & (board.sg == sg) & (board.day == day)
        subset = board[instrument]
        past = subset[subset.time.map(market_minutes) <= at]
        status = "outside_groups" if sym not in universe else "no_window"
        last = None
        if len(past):
            last = past.iloc[-1]
            status = last.status
            candidates = pool[
                (pool.inst == inst)
                & (pool.day == day)
                & (pool.sg == sg)
                & pool.pair.isin(r.source_pairs.split("|"))
                & (pool.ix == last.ix)
            ]
            assert len(candidates) > 0
        records.append(
            [status] + ([last.time, last.close, last.turn3, last.extreme3] if len(past) else [None] * 4)
        )
    data = pd.concat(
        [fills, pd.DataFrame(records, columns=["status", "time", "close", "turn3", "extreme3"])], axis=1
    )
    key = ["instrument_id", "direction", "entry_date", "entry_time", "entry_price"]
    assert data.groupby(key)[["status", "exit_reason"]].nunique().le(1).all().all()
    data["unique_fill"] = ~data.duplicated(key)
    return data.rename(columns={"scheme": "micro_scheme"})[
        [
            "instrument_id",
            "direction",
            "entry_date",
            "micro_scheme",
            "period",
            "signal_time",
            "time",
            "status",
            "turn3",
            "extreme3",
            "close",
            "entry_time",
            "entry_price",
            "exit_reason",
            "unique_fill",
            "source_pairs",
        ]
    ]


def room(rows, main, atr_meta, specs):
    # 只作可执行性的上界检查，沿用历史试算的 10 万档和障碍 E。本项计算不反向改变优选。
    stops = atr_meta.set_index(["trade_date", "symbol"]).stop_pct
    yesterday = previous_main_closes(main)
    cfg = AccountConfig()
    for r in rows.itertuples():
        sp = specs[r.sym]
        if r.sym in ["Y", "P"] and r.day >= "20260410":
            sp = replace(sp, tick_size=1.0)
        tick = sp.tick_size
        if not sp.size_for_budget(yesterday.at[r.day, r.sym], 5000)[1]:
            yield r.Index, "margin", []
            continue
        sg = r.sg
        level = min(sg * r.edge, sg * r.extreme2)
        prices = range(round(sg * r.extreme2 / tick) + 1, round(sg * r.E / tick))
        valid = []
        stop = stops[r.day, r.sym]
        for b in prices:
            price = round(b * tick * sg, 8)
            if (r.close - price) * sg <= 0:
                break
            plan = build_trade_plan(sp, r.inst, sg, price, stop, 5000, cfg)
            if (
                plan
                and sg * plan.stop_price <= level - tick + 1.0e-7
                and sg * r.close < sg * plan.tp_price <= sg * r.E
            ):
                valid.append((sg * price, sg * plan.tp_price))
        yield r.Index, "room" if valid else "no_room", valid


def before_confirm(r, valid, last_bar, specs):
    """只复核硬门槛会延后的合格报价。原报价在确认收盘前被穿过，不代表已经出现过买卖点。"""
    ticks = load_contract_ticks(r.day, r.inst, None if r.sym == "UR" else specs[r.sym].night_end)
    ix = 12 * ticks.is_day + ticks.sess_idx // 30
    # 夜盘结束后的下一根可能直接跳到日盘第 12 桶。检查移出当根中失效前的成交。
    end = TIMES.index(r.wait_time) if pd.notna(r.wait_time) else min(ix[ix > last_bar], default=last_bar)
    t = ticks[(ticks.Volume.diff().fillna(ticks.Volume) > 0) & (ix > r.ix) & (ix <= end)]
    limits, targets = np.asarray(valid).T
    prices = t.LastPrice.to_numpy() * r.sg
    bad = (prices < r.sg * r.extreme2) | (prices > r.sg * r.E)
    if bad.any():
        prices = prices[: bad.argmax()]
    if not len(prices):
        return None
    # 达到目标的挂价不再有效。
    running = np.maximum.accumulate(prices)
    for i in np.where(prices < limits.max())[0]:
        hit = (targets > running[i]) & (prices[i] < limits)
        if hit.any():
            row = t.iloc[i]
            return f"{row.UpdateTime}.{int(row.UpdateMillisec):03d}", row.LastPrice, r.sg * limits[hit].max()
        if running[i] >= targets.max():
            break
    return None


def screen(entries, pool, main, atr_meta, specs):
    last = pool[(pool.day == pool.first_day) & (pool.nth == 1)].groupby("pid").ix.max()
    entries["room"] = None
    entries["early_cross"] = None
    entries["trade_price"] = np.nan
    entries["limit"] = np.nan
    for n, status, valid in room(entries[entries.representative], main, atr_meta, specs):
        entries.loc[n, "room"] = status
        r = entries.loc[n]
        if valid and not r.confirmed:
            x = before_confirm(r, valid, last[r.pid], specs)
            if x:
                entries.loc[n, ["early_cross", "trade_price", "limit"]] = x


def overview(entries):
    counts = {}
    for confirmed, slice_ in entries.groupby("confirmed"):
        checked = slice_[slice_.second_ix.notna()]
        counts["confirmed" if confirmed else "waiting"] = {
            "first": len(slice_),
            "later": int(slice_.wait_time.notna().sum()) if not confirmed else 0,
            "two_bars": len(checked),
            "forward": int((checked.move_2 > 0).sum()),
            "own_extreme_broken": int(checked.break_own_2.sum()),
        }
    return counts


def fingerprint(files):
    digest = hashlib.sha256()
    if len(files) == 1:
        return hashlib.sha256(files[0].read_bytes()).hexdigest()
    for file in files:
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def generate(selection, sessions):
    specs = load_contract_specs()
    universe = {sym for group in groups_of(specs) for sym in group}
    inputs = [META_DIR / "main_contract_map.parquet", META_DIR / "daily_atr.parquet"]
    main, atr_meta = map(pd.read_parquet, inputs)
    trades, member_hash = transactions(main, specs)
    k = selection["fractal_k"]
    trace = {
        "pair": f"{k}/{k}",
        "slots": selection["night_slots"],
        "pushes": [],
        "membership": [],
        "ends": [],
        "bars": [],
    }
    pool, push = admissions(main, atr_meta, specs, trades, trace)
    sector = {r[0]: r[4] for r in trace["pushes"]}
    trace["required"] = {(d, sector[p]) for p, d, *_ in trace["membership"] if d <= END}
    board = compare_market(main, atr_meta, specs, trades, sessions, trace)
    entries, mixed = study(pool, board, trades, universe)
    signals = check_signals(board, pool, universe)
    screen(entries, pool, main, atr_meta, specs)
    mixed = mixed.copy()
    mixed["room"] = pd.Series({i: status for i, status, _ in room(mixed, main, atr_meta, specs)})
    # 对照：仅把首根共同收盘当参照，其他规则完全不动。
    other, _ = study(
        pool, compare_market(main, atr_meta, specs, trades, sessions, trace, False), trades, universe
    )
    cols = ["status", "representative", "wait_time", "time", "move_2", "break_own_2"]
    assert entries.pid.equals(other.pid)
    entries = entries.join(other[cols].add_prefix("alt_"))
    selected = entries[entries.representative]
    grouped = push.groupby("pair").joins.agg(pushes="size", admitted=lambda x: (x > 0).sum())
    for field in ["scope", "status", "confirm_after"]:
        grouped = grouped.join(pd.crosstab(entries.pair, entries[field]))
    grouped = grouped.fillna(0).astype(int)
    assert (
        grouped.included
        == grouped[["confirmed", "first_bar", "new_extreme", "reset", "unconfirmed"]].sum(axis=1)
    ).all()
    assert (grouped.included == grouped[["now", "later", "none"]].sum(axis=1)).all()
    assert (
        grouped.admitted
        == grouped[["outside_groups", "after_end", "no_first_interval", "included"]].sum(axis=1)
    ).all()
    # 同一板块时点重新计数，避免把多个参数或同方向重复记录视为独立事件。
    inputs.extend(
        BARS_DIR / f"{tf}m" / str(year) / f"{sym}.parquet"
        for tf in (30, 60)
        for year in (2025, 2026)
        for sym in sorted(specs)
    )
    if len(grouped) != 25:
        raise ValueError("分形对照缺少组合")
    evidence = {
        "parquet_digest": fingerprint(inputs),
        "zip_digest_by_date_contract_crc_size": member_hash,
        "main": overview(selected),
        "mixed_times": len(mixed.drop_duplicates(BOOK)),
        "mixed_dates": mixed.day.nunique(),
    }
    return (
        trace,
        evidence,
        {"samples": grouped.reset_index(), "entries": entries, "mixed": mixed, "signals": signals},
    )
