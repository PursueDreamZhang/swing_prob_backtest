"""把不同实验的首跑统计和明细转换为离线视图数据，不执行研究代码。"""

from research.core import rows, sha
from research.engines import ENGINES


def metrics(engine, summary):
    definition = ENGINES.get(engine, {})
    source = summary.get(definition["metric_group"], {}) if "metric_group" in definition else summary
    return [(label, source[key]) for label, key in definition.get("metrics", ()) if key in source]


def stats(engine, spec, summary):
    s = spec.get("selection", spec)
    values = []
    if engine in ("step3_cases", "step3_confirmation"):
        values.append(("样本范围", f"{s['start']} – {s['last_signal']}"))
        if engine == "step3_cases":
            values.append(("分形组合", len(s["daily_k"]) * len(s["hourly_k"])))
        else:
            values.append(("日线与 60m 分形", f"{s['fractal_k']} / {s['fractal_k']}"))
            controls = summary.get("controls", {})
            values.extend((label, controls[k]) for label, k in (("推动总数", "pushes"), ("入池", "entered"))
                          if k in controls)
        values.extend([("日线与 60m 回看", f"{s['daily_lookback']} / {s['hourly_lookback']} 根"),
                       ("选样带宽", f"{s['selection_atr_width']} ATR")])
    elif engine == "breakeven":
        values.extend([("入场区间", f"{s['first']} – {s['last']}"), ("出场周期", s["period"]),
                       ("初始资金", f"{s['initial_capital']:,} 元"), ("单品种预算", f"{s['per_symbol_ratio']:.0%}"),
                       ("平保基准", spec["baseline"]), ("固定目标", f"{s['tp_ratio']}R")])
    return values + metrics(engine, summary)


def turn_cases(c, experiment):
    eid = experiment["id"]
    base = f"research/experiments/{eid}/runs/{experiment['runs'][0]['id']}"
    slots = c.datasets[experiment["spec"]["dataset_id"]]["slots"]

    def stamp(value):
        date, slot = value.split(".")
        return f"{date[:4]}.{date[4:6]}.{date[6:]} {slots[int(slot)]}"

    def name(push):
        contract, side, *_ = push.split("/")
        return contract + (" 多" if side == "1" else " 空")

    cases = []
    for r in rows(c.resolve(f"{base}/primary.csv").read_bytes()):
        if r["compare"]:
            cases.append([name(r["push"]), stamp(r["compare"]), r["outcome"],
                          stamp(r["confirmed_at"] or r["known_at"]), r["end_reason"], r["wait_bars"]])
    timeline = {(r["push"], r["stamp"], r["cycle"]): r["state"]
                for r in rows(c.resolve(f"{base}/timeline.csv").read_bytes())}
    for r in experiment["summary"]["extra"]:
        state = timeline[r["push"], r["stamp"], r["cycle"]]
        when = stamp(r["stamp"])
        cases.append([name(r["push"]), when, "immediate" if state == "confirmed" else "unconfirmed",
                      when, "extra", "", r["cycle"]])
    return sorted(cases, key=lambda x: (x[1], x[0]))


def _extra_confirmations(c, base, run):
    """二版 extra 只存身份，需在对应时间查实际转向，不能默认新增的全已确认。"""
    timeline = f"{base}/timeline.csv"
    try:
        raw = c.resolve(timeline).read_bytes()
    except (OSError, ValueError):
        return None
    if sha(raw) != run["outputs"].get("timeline.csv"):
        return None
    states = {(r["push"], r["stamp"], r["cycle"]): r["state"] for r in rows(raw)}
    return sum(states[r["push"], r["stamp"], r["cycle"]] == "confirmed" for r in run["summary"]["extra"])


def describe(c, exp, run, base):
    summary = run["summary"]
    engine = exp.get("engine")
    selection = exp.get("selection", {})
    if engine == "step3_confirmation":
        k = selection["fractal_k"]
        n, m = summary["first_interval"], summary["all_intervals"]
        a = summary["outcomes"]
        yes = a["immediate"]
        notes = [f"{k}/{k} 首日首轮等待 {n} − {yes} = {n - yes} 段，"
                 f"其中 {a['later']} 段随后确认，{a['censored']} 段观察结束仍未确认。"]
        added = _extra_confirmations(c, base, run)
        if added is None:
            notes.append("跨日与再入池的 timeline.csv 缺失或版本不符，未计算等待数。")
        else:
            notes.append(f"包含跨日与再入池时等待 {m} − {yes + added} = {m - yes - added} 段。")
        return notes
    if engine == "step3_cases":
        a = summary["pool"]
        waiting = a["later"] + a["left"] + a["day_end"]
        count = len(selection["daily_k"]) * len(selection["hourly_k"])
        return [f"{count} 组按推动去重后 {a['now'] + waiting} 段，首次可比已确认 {a['now']} 段。"
                f"其余 {waiting} 段中，{a['later']} 段随后确认、{a['left']} 段先离池、"
                f"{a['day_end']} 段至日终未确认。",
                f"同板块分歧另按 {summary['days']} 日、{summary['slot_count']} 个时点、"
                f"{summary['unique_pairs']} 个配对统计。不同口径存在重叠，不能相加或视为交易笔数。"]
    if engine == "breakeven":
        a = summary["controls"]
        return [f"{a['signals']} 条方案记录，{a['fills']} 笔去重模拟成交，{a['scenarios']} 条出场对照。"]
    return []
