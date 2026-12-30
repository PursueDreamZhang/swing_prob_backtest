"""按观察资格重放比较时点。日期始终表示交易日。"""

from collections import defaultdict

from research.core import group_rows, reconcile, require

from .window import windows


def panel(cfg, bars, sessions):
    result = {}
    for (day, sector), rows in group_rows(bars, ["date", "sector"]).items():
        names = cfg["groups"][sector]
        frames = defaultdict(dict)
        for r in rows:
            t = int(r["slot"])
            require(r["symbol"] not in frames[t], f"重复板块行情 {day} {r}")
            frames[t][r["symbol"]] = r
        n = cfg["night_slots"][sector] if sessions[day] else 0
        slots = [*range(n), *range(12, 19)]
        reconcile(slots, frames.keys(), f"{day} {sector} 收盘")
        for t in slots:
            reconcile(names, frames[t].keys(), f"{day} {sector} {t} 成员")
            for s, row in frames[t].items():
                require(
                    0
                    < float(row["low"])
                    <= min(float(row["close"]), float(row["open"]))
                    <= max(float(row["close"]), float(row["open"]))
                    <= float(row["high"])
                    and float(row["reference"]) > 0,
                    f"OHLC 异常 {s} {day} {t}",
                )
                require(
                    row["contract"] == frames[slots[0]][s]["contract"]
                    and row["reference"] == frames[slots[0]][s]["reference"],
                    f"同日换合约或参照 {day} {s}",
                )
        for sign in (1, -1):
            for t, s, status in windows(frames, names, sign):
                key = day, t, frames[t][s]["contract"], sign
                require(key not in result, f"合约重复 {key}")
                result[key] = status
    return result


def is_comparable(row):
    return row["state"] not in {"off", "no_window"}


def first_day(sample, rows, cfg, removals):
    result = {
        "push": sample["push"],
        "first": sample["first"],
        "at_entry": "",
        "compare": "",
        "state": "",
        "outcome": "",
        "confirmed_at": "",
        "wait_bars": "",
        "observed_to": "",
        "end_reason": "",
        "known_at": "",
    }
    if not sample["first"]:
        result["state"] = "not_entered"
    elif sample["sector"] not in cfg["groups"]:
        result["state"] = "outside_sector"
    elif sample["first"][:8] > cfg["last_signal"]:
        result["state"] = "after_end"
    else:
        first = [r for r in rows if r["date"] == sample["first"][:8] and r["cycle"] == "1"]
        require(first and first[0]["stamp"] == sample["first"], f"缺首次入池 {sample['push']}")
        result.update(at_entry=first[0]["state"], observed_to=first[-1]["stamp"])
        boundary, reason = cutoff(first[-1], removals)
        result.update(end_reason=reason, known_at=boundary)
        eligible = [r for r in first if is_comparable(r)]
        if not eligible:
            result["state"] = "no_window" if any(r["state"] != "off" for r in first) else "off"
        else:
            result.update(compare=eligible[0]["stamp"], state=eligible[0]["state"], outcome="censored")
            for i, r in enumerate(eligible):
                if r["state"] == "confirmed":
                    result.update(
                        outcome="later" if i else "immediate",
                        confirmed_at=r["stamp"],
                        known_at=r["stamp"],
                        observed_to=r["stamp"],
                        wait_bars=i,
                        end_reason="confirmed",
                    )
                    break
    return result


def cutoff(row, removals):
    end = removals[row["push"], row["cycle"]]
    if end["removed_at"] and end["removed_at"][:8] == row["date"]:
        return end["removed_at"], end["reason"]
    return row["date"] + ".19", "day_end"


def retests(rows):
    for i, r in enumerate(rows):
        if not r.get("advantage"):
            continue
        old, sign = r["old"], int(r["side"])
        status = {
            "push": r["push"],
            "stamp": r["stamp"],
            "old": old,
            "reset": int(r["state"] == "reset"),
            "outcome": "censored",
            "confirmed_at": "",
            "last_valid": r["stamp"],
            "end": "pool_or_day",
        }
        for later in rows[i:]:
            if (later["date"], later["cycle"]) != (r["date"], r["cycle"]):
                break
            if not is_comparable(later):
                continue
            if later is not r and later["retest"]:
                status["end"] = "next_retest"
                break
            if sign * (later["price"] - old) < 0:
                status["end"] = "broken"
                break
            status["last_valid"] = later["stamp"]
            if later["state"] == "confirmed" and not status["confirmed_at"]:
                status.update(confirmed_at=later["stamp"], outcome="immediate" if later is r else "later")
        yield status


def evaluate(spec, data):
    cfg = spec["selection"]
    pushes, membership, bars = (data[k] for k in ("pushes.csv", "membership.csv", "bars.csv"))
    sessions = {r["date"]: int(r["night"]) for r in data["calendar.csv"]}
    removals = {(r["push"], r["cycle"]): r for r in data["cycles.csv"]}
    board = panel(cfg, bars, sessions)
    index = {r["push"]: r for r in pushes}
    expected_days = {
        (r["date"], index[r["push"]]["sector"])
        for r in membership
        if r["date"] <= cfg["last_signal"] and index[r["push"]]["sector"] in cfg["groups"]
    }
    reconcile(expected_days, {(r["date"], r["sector"]) for r in bars}, "板块交易日")
    timeline = []
    for r in membership:
        s = index[r["push"]]
        if r["date"] > cfg["last_signal"] or s["sector"] not in cfg["groups"]:
            continue
        t = int(r["slot"])
        key = r["date"], t, s["contract"], int(s["side"])
        status = board.get(key, {"state": "off"})
        if status["state"] == "off":
            require(
                t == 19 or (t < 12 and (t >= cfg["night_slots"][s["sector"]] and sessions[r["date"]])),
                f"缺共同行情 {key}",
            )
        if "origin" in status:
            status = {k: v for k, v in status.items() if k not in {"origin", "pivot", "last_test", "alive"}}
        timeline.append(
            dict(
                push=r["push"],
                sector=s["sector"],
                contract=s["contract"],
                side=s["side"],
                date=r["date"],
                cycle=r["cycle"],
                stamp=f"{r['date']}.{t:02d}",
                **status,
            )
        )
    timeline.sort(key=lambda r: (r["push"], r["stamp"]))
    by_push = group_rows(timeline, ["push"])
    primary = [first_day(s, by_push[s["push"],], cfg, removals) for s in pushes]
    events = [e for group in by_push.values() for e in retests(group)]
    members = {(x["push"], x["stamp"]): x for x in timeline}
    for event in events:
        if event["end"] == "pool_or_day":
            last = members[event["push"], event["last_valid"]]
            _, event["end"] = cutoff(last, removals)
    return {"primary.csv": primary, "timeline.csv": timeline, "retests.csv": events}
