"""用冻结身份、当前可见行情与后续行情分开核对。"""

from collections import Counter
from math import isclose
from operator import itemgetter
from statistics import median

from research.core import group_rows, reconcile, require

from .analysis import CLOCK, FILL, PUSH, TIME, history


def verify_observation(r, out, states, tape, active):
    day, inst, sg, ix = r["day"], r["inst"], int(r["sg"]), int(r["ix"])
    state = states[day, ix, inst, sg]
    q = tape[day, inst]
    m = active[r["pid"], day, ix]
    require(
        r["nth"] == m["nth"] and r["extreme2"] == m["extreme2"] and r["turn2"] == m["turn2"],
        "原轮次或极值不符",
    )
    require(CLOCK[ix] == r["time"] and float(q[ix]["close"]) == float(r["close"]), "决策时钟或收盘不符")
    require(
        state["state"] == {"first_bar": "opening", "new_extreme": "fresh"}.get(r["status"], r["status"])
        and state["turn"] == float(r["turn3"])
        and state["alive"] == (r["held_advantage"] == "True"),
        "实时状态不符",
    )
    steps = [t for t in sorted(q) if t > ix]
    past = [t for t in q if t < state["origin"]]
    start = float(q[max(past)]["close"] if past else q[ix]["reference"])
    scale = start * float(q[ix]["rel"])
    expected = max(0.0, sg * (start - state["window_extreme"])) / scale
    require(isclose(expected, float(r["depth"]), abs_tol=1e-9), "波动尺度不符")
    for j in (1, 2):
        change = out[f"move{j}"]
        if len(steps) < j:
            require(not change, "跨日补值")
        else:
            price = float(q[steps[j - 1]]["close"])
            require(price == float(r["next_close" if j == 1 else "second_close"]), "后续共同收盘不符")
            require(
                abs(float(change) - sg * (price - float(r["close"])) / scale) < 1e-9, "顺向变化不符"
            )
    last = CLOCK.index(out["end_time"])
    require(last >= ix and int(out["bars"]) == sum(t <= last for t in steps), "等待长度错误")
    for t in [ix, *steps]:
        if t > last:
            break
        live = active.get((r["pid"], day, t), {}).get("nth") == r["nth"]
        yes = states[day, t, inst, sg]["state"] == "confirmed"
        if t < last:
            require(live and not yes, "越过第一次确认或离池")
        elif not live:
            require(out["end"] == "left", "轮次中断")
        elif yes:
            require(out["end"] == ("now" if t == ix else "later"), "确认时点错误")
        else:
            require(t == max(q) and out["end"] == "day_end", "未观察至日终")


def audit(cfg, data, tables):
    first, members, pairs, fills = [
        tables[f"{name}.csv"] for name in ("first", "members", "duels", "fills")
    ]
    eligible = [r for r in data["entries.csv"] if r["scope"] == "included"]
    entries = {r["pid"]: r for r in data["entries.csv"]}
    reconcile([*entries], [r["pid"] for r in data["entries.csv"]], "入池")
    unique = [
        min(group, key=lambda r: (r["day"], int(r["ix"]), r["pair"]))["pid"]
        for group in group_rows(eligible, PUSH).values()
    ]
    reconcile(unique, [r["pid"] for r in first], "首日首轮")
    context = history(cfg, data)
    require(len(context[2]) == len(data["live.csv"]), "在池时刻重复")
    for r in first:
        source = entries[r["pid"]]
        if source["confirmed"] == "False":
            verify_observation(source, r, *context)
            require(
                (r["end"] == "later") == (source["confirm_after"] == "later")
                and (r["end"] != "later" or r["end_time"] == source["wait_time"]),
                "首次等待有差异",
            )
        else:
            require(r["end"] == "now", "确认状态错误")
    key = itemgetter("pid", "day", "ix")
    mixed = {key(r): r for r in data["mixed.csv"]}
    reconcile(map(key, data["mixed.csv"]), map(key, members), "在池成员")
    by_quote = {(r["date"], r["slot"], r["symbol"]): r["contract"] for r in data["quotes.csv"]}
    board = {itemgetter(*TIME, "inst")(r): r for r in tables["board.csv"]}
    reconcile(
        [
            (*k, by_quote[k[1], k[2], symbol])
            for k in group_rows(data["mixed.csv"], TIME)
            for symbol in k[0].split("/")
        ],
        map(itemgetter(*TIME, "inst"), tables["board.csv"]),
        "全板块",
    )
    for r in members:
        verify_observation(mixed[key(r)], r, *context)
        snapshot = board[itemgetter(*TIME, "inst")(r)]
        for field in ("depth", "F", "V"):
            a, b = snapshot[field], r[field]
            require(a == b or (a and b and isclose(float(a), float(b), abs_tol=1e-9)), "截面强弱不符")
    expected = set()
    by_group = group_rows(data["mixed.csv"], (*TIME, "pair"))
    for group in by_group.values():
        (yes,) = [r for r in group if r["confirmed"] == "True"]
        for r in group:
            if r["confirmed"] == "False":
                expected.add(
                    (
                        *itemgetter(*TIME)(r),
                        yes["inst"],
                        r["inst"],
                        f"{r['pair']}@{yes['pid']}/{r['pid']}",
                    )
                )
    reconcile(
        expected,
        [
            (*itemgetter(*TIME)(r), r["confirmed"], r["pending"], s)
            for r in pairs
            for s in r["sources"].split("|")
        ],
        "同参数配对",
    )
    reconcile(
        {e[:-1] for e in expected},
        [itemgetter(*TIME, "confirmed", "pending")(r) for r in pairs],
        "合约时点",
    )
    for r in pairs:
        for j in (1, 2):
            a, b = r[f"confirmed_{j}"], r[f"pending_{j}"]
            if not a or not b:
                require(a == b == r[f"ahead_{j}"] == r[f"positive_{j}"] == "", "尾段缺失被填补")
                continue
            a, b = float(a), float(b)
            require(
                r[f"ahead_{j}"] == ("tie" if a == b else "pending" if b > a else "confirmed"),
                "相对方向有误",
            )
            positive = (
                "both"
                if min(a, b) > 0
                else "neither"
                if max(a, b) <= 0
                else "confirmed"
                if a > 0
                else "pending"
            )
            require(r[f"positive_{j}"] == positive, "顺逆向有误")
    reconcile(
        set(map(itemgetter(*FILL), data["signals.csv"])), map(itemgetter(*FILL), fills), "历史穿价"
    )
    summary = {
        "slot_count": len(group_rows(members, TIME)),
        "days": len({r["day"] for r in members}),
        "by_parameter": len(by_group),
        "unique_pairs": len(pairs),
        "pool": Counter(r["end"] for r in first),
        "median_wait": median(int(r["bars"]) for r in first if r["end"] == "later"),
        "pending_only_held": sum(r["advantage"] == "1" for r in pairs),
    }
    for label, group in group_rows(first, ("status",)).items():
        full = [r for r in group if r["move_2"]]
        summary[label[0]] = {
            "total": len(group),
            "end": Counter(r["end"] for r in group),
            "two": len(full),
            "favorable": sum(r["move_2"] == "1" for r in full),
            "broken": sum(r["break_own_2"] == "True" for r in full),
        }
    for label, group in [
        ("mixed", pairs),
        ("earliest", [p for p in pairs if p["first_today"] == "True"]),
    ]:
        summary[label] = dict(
            end=Counter(r["end"] for r in group),
            **{
                f: Counter(r[f] or "missing" for r in group)
                for f in ("ahead_1", "ahead_2", "positive_1", "positive_2")
            },
        )
    for status, group in group_rows(fills, ("status",)).items():
        summary["fills_" + status[0]] = Counter(r["exit_reason"] for r in group)
    return summary
