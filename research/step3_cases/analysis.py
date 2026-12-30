"""从当时的在池身份建立候选集。后续确认和行情变化只用于核对。"""

from collections import defaultdict
from operator import itemgetter

from research.core import group_rows, require
from research.step3_confirmation.analysis import panel

TIME = ("sector", "day", "ix", "sg")
FILL = ("instrument_id", "direction", "entry_date", "entry_time", "entry_price")
PUSH = ("inst", "sg", "b_day", "b_60m_end", "B", "e_day", "e_30m_end", "E")
CLOCK = [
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
]


def history(cfg, data):
    quotes = data["quotes.csv"]
    sessions = {r["date"]: int(r["night"]) for r in data["calendar.csv"]}
    states = panel(cfg["selection"], quotes, sessions)
    tape = defaultdict(dict)
    for r in quotes:
        tape[r["date"], r["contract"]][int(r["slot"])] = r
    active = {(r["pid"], r["day"], int(r["ix"])): r for r in data["live.csv"]}
    return states, tape, active


def observe(row, states, tape, active):
    """只追原推动、原在池轮次，区分原回试依据消失和后来重新确认。"""
    d, inst, sg, ix = row["day"], row["inst"], int(row["sg"]), int(row["ix"])
    series = tape[d, inst]
    slots = sorted(series)
    later = [i for i in slots if i > ix]
    current = states[d, ix, inst, sg]
    origin = slots.index(current["origin"])
    base = series[slots[origin - 1]]["close"] if origin else series[ix]["reference"]
    unit = float(base) * float(series[ix]["rel"])
    require(unit > 0 and (row["pid"], d, ix) in active, f"无效在池记录 {row}")
    now = current["state"] == "confirmed"
    result = {
        "end": "now" if now else "day_end",
        "end_time": row["time"] if now else CLOCK[slots[-1]],
        "bars": 0 if now else len(later),
        "lost_at": "",
        "move1": "",
        "move2": "",
    }
    for j, t in enumerate(later[:2], 1):
        delta = sg * (float(series[t]["close"]) - float(series[ix]["close"]))
        result[f"move{j}"] = round(delta / unit, 9)
    if not now:
        for j, t in enumerate(later, 1):
            nxt = states[d, t, inst, sg]
            if current["alive"] and not result["lost_at"] and (nxt["retest"] or not nxt["alive"]):
                result["lost_at"] = CLOCK[t]
            if active.get((row["pid"], d, t), {}).get("nth") != row["nth"]:
                result.update(end="left", end_time=CLOCK[t], bars=j)
                break
            if nxt["state"] == "confirmed":
                result.update(end="later", end_time=CLOCK[t], bars=j)
                break
    return result


def match(members):
    """同参数内逐对匹配，最后才合并重复配对。"""
    groups = group_rows(members, TIME + ("pair",))
    pairs = {}
    for key, records in groups.items():
        yes = [r for r in records if r["status"] == "confirmed"]
        require(len(yes) == 1 and len(records) >= 2, f"配对需一名已确认者 {key}")
        lead = yes[0]
        for wait in records:
            if wait is lead:
                continue
            identity = key[:-1] + itemgetter(*PUSH)(wait) + itemgetter(*PUSH)(lead)
            row = {k: wait[k] for k in (*TIME, "time", "end", "end_time", "bars", "lost_at")}
            row.update(
                confirmed=lead["inst"],
                pending=wait["inst"],
                advantage=int(wait["held_advantage"] == "True") - int(lead["held_advantage"] == "True"),
                shallower=int(float(wait["depth"]) < float(lead["depth"])),
            )
            for j in (1, 2):
                a, b = lead[f"move{j}"], wait[f"move{j}"]
                row[f"confirmed_{j}"], row[f"pending_{j}"] = a, b
                row[f"ahead_{j}"] = (
                    "" if a == "" else "confirmed" if a > b else "pending" if b > a else "tie"
                )
                row[f"positive_{j}"] = (
                    ""
                    if a == ""
                    else ("neither", "confirmed", "pending", "both")[int(a > 0) + 2 * int(b > 0)]
                )
            if identity not in pairs:
                pairs[identity] = (row, [])
            old, sources = pairs[identity]
            require(old == row, f"同推动跨组后续不一致 {key}")
            sources.append(f"{wait['pair']}@{lead['pid']}/{wait['pid']}")
    first = {}
    result = []
    for row, sources in pairs.values():
        day = row["sector"], row["day"], row["sg"]
        first[day] = min(first.get(day, 99), int(row["ix"]))
        result.append(dict(row, sources="|".join(sources)))
    for row in result:
        row["first_today"] = int(row["ix"]) == first[row["sector"], row["day"], row["sg"]]
    return sorted(result, key=lambda r: (r["day"], int(r["ix"]), r["pending"]))


def visible(snapshots, states, tape):
    """当时全板块横截面。仅输出截至该收盘的证据，选优不读资金与后续走势。"""
    result = []
    for sector, day, ix, sg in sorted(snapshots):
        t, sign = int(ix), int(sg)
        for (d, inst), quotes in tape.items():
            if d != day or quotes[min(quotes)]["symbol"] not in sector.split("/"):
                continue
            current = states[d, t, inst, sign]
            slots = sorted(k for k in quotes if k <= t)
            prev = [k for k in slots if k < current["origin"]]
            base = float(quotes[prev[-1]]["close"] if prev else quotes[t]["reference"])
            unit = base * float(quotes[t]["rel"])
            pivot = current["pivot"]
            n = len(slots) - slots.index(pivot) - 1
            ext = current["window_extreme"]
            price = float(quotes[t]["close"])
            result.append(
                {
                    "sector": sector,
                    "day": d,
                    "ix": ix,
                    "sg": sg,
                    "time": CLOCK[t],
                    "inst": inst,
                    "close": price,
                    "turn3": current["turn"],
                    "status": current["state"],
                    "extreme3": ext,
                    "old": current["last_test"],
                    "held": current["alive"],
                    "depth": max(sign * (base - ext), 0) / unit,
                    "F": sign * (price - ext) / unit,
                    "V": sign * (price - float(quotes[pivot]["close"])) / unit / n if n else "",
                }
            )
    return result


def evaluate(cfg, data):
    context = history(cfg, data)
    first = []
    for r in data["entries.csv"]:
        if r["representative"] != "True":
            continue
        keep = ("pid", "pair", "inst", "sg", "day", "time", "status", "move_2", "break_own_2")
        row = {k: r[k] for k in keep}
        if r["status"] != "confirmed":
            row.update(observe(r, *context))
        else:
            row.update(end="now", end_time=r["time"], bars=0)
        first.append(row)
    members = [dict(r, **observe(r, *context)) for r in data["mixed.csv"]]
    fields = (
        "pid",
        "pair",
        *TIME,
        "time",
        "inst",
        "nth",
        "status",
        "close",
        "turn3",
        "extreme2",
        "extreme3",
        "held_advantage",
        "old",
        "depth",
        "F",
        "V",
        "end",
        "end_time",
        "bars",
        "lost_at",
        "next_close",
        "second_close",
        "move1",
        "move2",
    )
    fills = []
    for group in group_rows(data["signals.csv"], FILL).values():
        require(len({r["status"] for r in group}) == 1, "同一穿价的触发状态不同，不能合并判断")
        fills.append(next(r for r in group if r["unique_fill"] == "True"))
    visible_rows = visible(group_rows(members, TIME), *context[:2])
    return {
        "first.csv": first,
        "board.csv": visible_rows,
        "members.csv": [{k: r[k] for k in fields} for r in members],
        "duels.csv": match(members),
        "fills.csv": fills,
    }
