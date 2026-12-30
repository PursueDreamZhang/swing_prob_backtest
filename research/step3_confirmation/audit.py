"""用样本身份、原始行情和在池边界复核首轮、后续与回试。"""

from collections import Counter

from research.core import group_rows, reconcile, require

from .analysis import cutoff, is_comparable, panel

RESULT_FILES = ("primary.csv", "timeline.csv", "retests.csv")


def validate_history(data, cfg, by_id, timeline, events):
    membership = data["membership.csv"]
    cycles = group_rows(membership, ["push", "cycle"])
    reconcile(cycles.keys(), ((x["push"], x["cycle"]) for x in data["cycles.csv"]), "在池轮次")
    endings = {(x["push"], x["cycle"]): x for x in data["cycles.csv"]}
    previous = {}
    for (pid, cycle), group in cycles.items():
        index, stop = previous.get(pid, (0, ""))
        boundary = endings[pid, cycle]
        stamp = lambda x: f"{x['date']}.{int(x['slot']):02d}"
        removed = boundary["removed_at"]
        require(
            int(cycle) == index + 1
            and (not index or (stop and stop <= stamp(group[0])))
            and (removed > stamp(group[-1]) if removed else boundary["reason"] == "data_end"),
            f"在池轮次边界 {pid} {cycle}",
        )
        previous[pid] = int(cycle), removed
    slots = {(x["push"], x["date"], int(x["slot"])): x["cycle"] for x in membership}
    board = panel(cfg, data["bars.csv"], {r["date"]: int(r["night"]) for r in data["calendar.csv"]})
    bars = {(x["date"], int(x["slot"]), x["contract"]): x for x in data["bars.csv"]}
    for x in timeline:
        pid, dt, t = x["push"], x["stamp"][:8], int(x["stamp"][-2:])
        s = by_id[pid]
        require(
            (x["cycle"], x["date"], x["contract"], x["sector"], x["side"])
            == (slots[pid, dt, t], dt, s["contract"], s["sector"], s["side"]),
            f"在池身份 {pid}",
        )
        sign = int(x["side"])
        state = board.get((dt, t, x["contract"], sign), {"state": "off"})
        for k in ("state", "old", "window_extreme", "price", "turn", "retest", "advantage"):
            require(x[k] == str(state.get(k, "")), f"窗口字段 {k} {pid}")
        if is_comparable(x):
            quote = bars[dt, t, x["contract"]]
            turn = float(x["turn"])
            require(
                turn > 0 and (sign * (float(quote["close"]) - turn) > 0) == (x["state"] == "confirmed"),
                f"确认价 {pid}",
            )
    history = group_rows(timeline, ["push", "date"])
    for event in events:
        pid, at = event["push"], event["stamp"]
        group = [r for r in history[pid, at[:8]] if r["stamp"] >= at]
        head = group[0]
        require(
            event["old"] == head["old"] and event["reset"] == str(int(head["state"] == "reset")),
            f"回试参照 {pid}",
        )
        _, reason = cutoff(head, endings)
        valid = []
        for row in group:
            if row["cycle"] != head["cycle"]:
                break
            if not is_comparable(row):
                continue
            if row["stamp"] > at and row["retest"] == "1":
                reason = "next_retest"
                break
            if int(row["side"]) * (float(row["price"]) - float(head["old"])) < 0:
                reason = "broken"
                break
            valid.append(row)
        confirmed = next((r["stamp"] for r in valid if r["state"] == "confirmed"), "")
        outcome = "immediate" if confirmed == at else "later" if confirmed else "censored"
        require(
            valid
            and (event["outcome"], event["confirmed_at"], event["last_valid"], event["end"])
            == (outcome, confirmed, valid[-1]["stamp"], reason),
            f"回试时序 {pid} {at}",
        )
    return endings


def audit(spec, data, tables):
    cfg = spec["selection"]
    pushes, membership, _bars = (data[k] for k in ("pushes.csv", "membership.csv", "bars.csv"))
    primary, timeline, events = (tables[k] for k in RESULT_FILES)
    by_id = {r["push"]: r for r in pushes}
    reconcile((s["push"] for s in pushes), (r["push"] for r in primary), "逐段去向")
    by_member = group_rows(membership, ["push"])
    reconcile((s["push"] for s in pushes if s["first"]), (k[0] for k in by_member), "入池身份")
    expected = []
    for (pid,), group in by_member.items():
        s = by_id[pid]
        stamps = [f"{r['date']}.{int(r['slot']):02d}" for r in group]
        require(stamps == sorted(set(stamps)) and stamps[0] == s["first"], f"入池顺序 {pid}")
        require(s["confirmed"] <= s["first"] and s["touch"] and s["touch"] < s["first"], f"入池因果 {pid}")
        if s["sector"] in cfg["groups"]:
            expected.extend((pid, t) for t in stamps if t[:8] <= cfg["last_signal"])
    reconcile(expected, ((r["push"], r["stamp"]) for r in timeline), "在池时刻")
    reconcile(
        ((r["push"], r["stamp"]) for r in timeline if r["advantage"] == "1"),
        ((r["push"], r["stamp"]) for r in events),
        "守住旧极值的回试",
    )
    endings = validate_history(data, cfg, by_id, timeline, events)
    history = group_rows(timeline, ["push", "cycle", "date"])
    comparable = [r for r in timeline if is_comparable(r)]
    per_push = group_rows(comparable, ["push"])
    for r in primary:
        s = by_id[r["push"]]
        require(s["first"] == r["first"], "首次日期不符")
        same = [x for x in per_push[r["push"],] if x["date"] == r["first"][:8] and x["cycle"] == "1"]
        first = history[r["push"], "1", r["first"][:8]]
        end, reason = cutoff(first[-1], endings) if first else ("", "")
        if r["confirmed_at"]:
            end, reason = r["confirmed_at"], "confirmed"
        observed = r["confirmed_at"] or (first[-1]["stamp"] if first else "")
        require(
            (r["at_entry"], r["observed_to"], r["known_at"], r["end_reason"])
            == (first[0]["state"] if first else "", observed, end, reason),
            f"观察边界 {r}",
        )
        if not same:
            if not s["first"]:
                allowed = {"not_entered"}
            elif s["sector"] not in cfg["groups"]:
                allowed = {"outside_sector"}
            elif s["first"][:8] > cfg["last_signal"]:
                allowed = {"after_end"}
            else:
                allowed = {"no_window" if any(x["state"] == "no_window" for x in first) else "off"}
            require(
                r["state"] in allowed
                and not r["compare"]
                and not r["outcome"]
                and not r["confirmed_at"]
                and not r["wait_bars"],
                f"超范围 {r}",
            )
            continue
        require((r["compare"], r["state"]) == (same[0]["stamp"], same[0]["state"]), f"首根 {r}")
        confirmed = [i for i, row in enumerate(same) if row["state"] == "confirmed"]
        index = confirmed[0] if confirmed else None
        require(
            r["outcome"] == ("censored" if index is None else "later" if index else "immediate")
            and r["confirmed_at"] == (same[index]["stamp"] if confirmed else "")
            and r["wait_bars"] == (str(index) if confirmed else ""),
            f"确认时间 {r}",
        )
    controls = {
        "symbols": len({s["symbol"] for s in pushes}),
        "pushes": len(pushes),
        "entered_d": sum(s["lag"] == "0" for s in pushes),
        "entered_d1": sum(s["lag"] in {"0", "1"} for s in pushes),
        "entered": len(by_member),
        "groups": len(cfg["groups"]),
        "members": len({s for g in cfg["groups"].values() for s in g}),
    }
    require(controls == spec["controls"], f"基准不符 {controls}")
    sample = [x for x in events if x["push"].startswith("RM2509/") and x["stamp"] == "20250521.13"]
    require(
        len(sample) == 1
        and float(sample[0]["old"]) == 2527
        and sample[0]["reset"] == "1"
        and sample[0]["end"] == "broken"
        and sample[0]["last_valid"] == "20250521.13",
        "菜粕旧高回试不符",
    )
    groups = group_rows(comparable, ["stamp", "sector", "side"])
    extra = [
        v[0]
        for (pid,), v in per_push.items()
        if v and (v[0]["cycle"] != "1" or v[0]["date"] != by_id[pid]["first"][:8])
    ]
    mixed = [v for v in groups.values() if len({r["state"] == "confirmed" for r in v}) > 1]
    outcomes = Counter(r["outcome"] for r in primary if r["outcome"])
    require(sum(outcomes.values()) + len(extra) == len({r["push"] for r in comparable}), "跨轮漏计")
    return {
        "controls": controls,
        "distribution": Counter(r["state"] for r in primary),
        "in_scope": sum(bool(r["at_entry"]) for r in primary),
        "first_interval": sum(outcomes.values()),
        "outcomes": outcomes,
        "wait_bars": Counter(r["wait_bars"] for r in primary if r["outcome"] == "later"),
        "all_intervals": sum(outcomes.values()) + len(extra),
        "extra": [{k: r[k] for k in ("push", "stamp", "cycle")} for r in extra],
        "observations": len(comparable),
        "comparisons": len(groups),
        "multiple": sum(len(v) > 1 for v in groups.values()),
        "mixed": len(mixed),
        "retests": Counter(r["outcome"] for r in events),
        "retest_pushes": len({r["push"] for r in events}),
        "reset_retests": Counter(r["outcome"] for r in events if r["reset"] == "1"),
        "censored_by_reason": Counter(r["end_reason"] for r in primary if r["outcome"] == "censored"),
        "mixed_days": len({v[0]["date"] for v in mixed}),
        "mixed_push_sets": len({tuple(sorted(r["push"] for r in v)) for v in mixed}),
    }
