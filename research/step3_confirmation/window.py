"""以交易顺序推进全板块窗口。25 组对照与冻结回放共用。"""


def windows(frames, names, sign):
    """统一为多头坐标。回试先看旧窗口，重置再更新新窗口。"""
    first = frames[min(frames)]
    previous = {s: sign * float(first[s]["reference"]) for s in names}
    extreme, turn, at, active = {}, {}, {}, {}
    origin = None
    last_test = {}
    alive = set()
    recovered = False
    for t in sorted(frames):
        bar = frames[t]
        close = {s: sign * float(bar[s]["close"]) for s in names}
        low = {s: sign * float(bar[s]["low" if sign == 1 else "high"]) for s in names}
        high = {s: sign * float(bar[s]["high" if sign == 1 else "low"]) for s in names}
        pressure = sum(close[s] < previous[s] for s in names) > len(names) / 2
        recovery = sum(close[s] > previous[s] for s in names) > len(names) / 2
        previous = close
        if not extreme and not pressure:
            for s in names:
                yield t, s, {"state": "no_window"}
            continue
        retest = pressure and recovered
        reset = retest and sum(active.values()) > len(names) / 2
        initial = not extreme
        old = extreme.copy()
        held = {s for s in names if low[s] >= old[s]} if retest else set()
        if retest:
            last_test = old
            alive = held if len(held) < len(names) else set()
        else:
            alive = {s for s in alive if low[s] >= last_test[s]}
        if initial or reset:
            origin = t
        if pressure:
            recovered = False
        if recovery:
            recovered = True
        for s in names:
            if initial or reset or low[s] < extreme[s]:
                extreme[s], turn[s], at[s] = low[s], high[s], t
            active[s] = t > at[s] and close[s] > turn[s]
            if reset:
                state = "reset"
            elif initial:
                state = "opening"
            elif at[s] == t:
                state = "fresh"
            else:
                state = "confirmed" if active[s] else "unconfirmed"
            yield (
                t,
                s,
                {
                    "state": state,
                    "origin": origin,
                    "pivot": at[s],
                    "last_test": sign * last_test[s] if last_test else None,
                    "alive": s in alive,
                    "window_extreme": sign * extreme[s],
                    "turn": sign * turn[s],
                    "price": sign * low[s],
                    "retest": int(retest),
                    "old": sign * old[s] if retest else "",
                    "advantage": int(0 < len(held) < len(names) and s in held),
                },
            )
