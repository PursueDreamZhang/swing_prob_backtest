"""从冻结选样与补充记录辨认已见样本。程序只筛选可交人工复核的证据。"""

import csv
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
import re

from research.core import rows
from .formats import evidence_valid, fields, load_json, strings, timestamp
from .scan import BAD_RECORD, records
from .history import EXPLORATION

PURPOSES = {"探索", "校准", "验证", "历史重放"}
LOCAL = timezone(timedelta(hours=8))


def eligibility(overlap, coverage_complete, recorded_before_reveal):
    if overlap is True:
        return "已使用"
    if overlap is None or not coverage_complete:
        return "未知"
    if not recorded_before_reveal:
        return "缺少事前记录"
    return "可提交独立性复核"


def _day(value):
    return date.fromisoformat(str(value)).isoformat() if value else None


def trading_mark(value):
    """交易日开头是该日所属夜盘，不能按自然日的时钟字符串排序。"""
    if not isinstance(value, str):
        raise ValueError("需使用交易日和本地盘中时刻")
    day, clock = value.split()
    t = time.fromisoformat(clock)
    if t.tzinfo is not None or not _day(day):
        raise ValueError("需使用交易日和本地盘中时刻")
    return _day(day), t.hour < 20, t


def _contract(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]+\d{2}(0[1-9]|1[0-2])", value):
        raise ValueError("需要真实月度合约")
    return value.upper()


def _price(text):
    value = Decimal(str(text))
    if not value.is_finite() or value <= 0:
        raise ValueError("价格无效")
    return value


def _identity(row):
    """分形组合、pid 和版本均不参与实际推动或成交的身份。"""
    if "instrument_id" in row:
        key = (_contract(row["instrument_id"]), str(row["direction"]),
               trading_mark(f"{row['entry_date']} {row['entry_time']}"), _price(row["entry_price"]))
    else:
        key = (_contract(row["inst"]), str(row["sg"]),
               trading_mark(f"{row['b_day']} {row['b_60m_end']}"), _price(row["B"]),
               trading_mark(f"{row['e_day']} {row['e_30m_end']}"), _price(row["E"]))
        if key[2] > key[4]:
            raise ValueError("推动开始晚于终点")
    if key[1] not in ("1", "-1"):
        raise ValueError("方向无效")
    return key


def _push(text, slots):
    contract, side, start, end = text.split("/")

    def point(value):
        stamp, price = value.split("@")
        day, slot = stamp.split(".")
        return day, slots[int(slot)], price

    b, bt, bp = point(start)
    e, et, ep = point(end)
    return dict(inst=contract, sg=side, b_day=b, b_60m_end=bt, B=bp, e_day=e, e_30m_end=et, E=ep)


def _archive(c, ds, exp, purpose):
    selection = exp.get("selection", exp) if exp else ds.get("selection", {})
    first = selection.get("start") or selection.get("first") or selection.get("first_confirmation")
    last = selection.get("last_signal") or selection.get("last") or selection.get("last_confirmation")
    end = selection.get("last_observation")
    if not first and "period" in selection:
        stamps = re.findall(r"\d{8}", selection.get("period", ""))
        if len(stamps) == 3:
            first, last, end = stamps
    source = exp or ds
    result = dict(dataset_id=ds["id"], experiment_id=exp.get("experiment_id"), record=source["path"],
                  signal_range=[_day(first), _day(last)], observed_to=_day(end),
                  purpose=purpose, eligibility="未知" if purpose == "未知" else "已使用",
                  warmup_from=_day(selection.get("history_start")), incomplete_contracts=[],
                  known_at=None, revealed_at=None, distinct_keys=None, contract_scope=None)
    sources = {}
    for name, digest in ds["files"].items():
        kind = PurePosixPath(name).name
        if kind not in {"pushes.csv", "entries.csv", "signals.csv"}:
            continue
        path = name if "/" in name else str(PurePosixPath(ds["path"]).with_name(name))
        if c.digest(path) != digest:
            continue
        identities = rows(c.resolve(path).read_bytes())
        if kind == "pushes.csv":
            identities = [_push(row["push"], ds["slots"]) for row in identities]
        keys, missing = _keys(identities)
        if missing:
            result["incomplete_contracts"].extend(sorted(missing))
            c.issue("USAGE_KEYS", ds["id"], path, "部分合约样本身份不完整。", "核对历史身份。",
                    level="review", contracts=sorted(missing))
        sources[path] = keys
        if kind == "signals.csv":
            result["distinct_fills"] = len(keys)
        else:
            result["distinct_keys"] = len(keys)
    if sources:
        result["key_sources"] = {k: len(v) for k, v in sources.items()}
        result["contract_scope"] = sorted({k[0] for group in sources.values() for k in group}
                                          | set(result["incomplete_contracts"]))
    if exp.get("engine") == "breakeven":
        for rid in exp["runs"]:
            run = c.runs[exp["experiment_id"], rid]
            path = f"research/experiments/{exp['experiment_id']}/runs/{rid}/trades.csv"
            if not run.get("comparison") and c.digest(path) and c.digest(path) == run["outputs"].get("trades.csv"):
                trades = rows(c.resolve(path).read_bytes())
                result["observed_to"] = max((_day(r["known_by_date"]) for r in trades), default=None)
                result["outcome_source"] = path
                break
    return result, sources


def _validate(c, row):
    # 这些是检查结果，不能用用途文件里的旧值或手填值跳过检查。
    for field in ("split_consistent", "archive_runs", "current_exposure", "binding"):
        row.pop(field, None)
    fields(row, "dataset_id purpose")
    if row["purpose"] not in PURPOSES:
        raise ValueError("无法识别样本用途")
    if row.get("experiment_id") is not None:
        fields(row, "experiment_id")
    if row.get("split_id") is not None:
        fields(row, "split_id")
    for name in ("observed_to", "known_at"):
        if row.get(name):
            trading_mark(row[name])
    if row.get("revealed_at") is not None:
        timestamp(row["revealed_at"])
    row["warmup_from"] = _day(row.get("warmup_from"))
    if row.get("signal_range") is not None:
        strings(row["signal_range"], "signal_range")
        start, end = map(_day, row["signal_range"])
        if start > end or (row["warmup_from"] and row["warmup_from"] > start):
            raise ValueError("信号或预热日期顺序无效")
    if row.get("contract_scope") is not None:
        strings(row["contract_scope"], "contract_scope")
        for contract in row["contract_scope"]:
            _contract(contract)
    if row.get("identity_keys") is not None:
        fields(row, "identity_keys", list)
    refs = row.get("evidence_refs")
    if refs is not None:
        fields(row, "evidence_refs", dict)
    row["valid_evidence"] = (bool(refs) and evidence_valid(c, refs) and
                             not any(i["path"] == row["record"] and i["level"] == "error" for i in c.issues))
    if refs and not row["valid_evidence"]:
        c.issue("USAGE_EVIDENCE", row.get("experiment_id") or row["dataset_id"], row["record"],
                "样本凭据丢失或变更。", "按原指纹核对，暂不提交独立性复核。", level="review")


def _scope(c, row, field):
    path = row.get(field)
    if not isinstance(path, str) or not row["valid_evidence"] or path not in row["evidence_refs"]:
        return None
    if field == "prior_record":
        after = row.get("scope_ref")
        if not isinstance(after, str) or c.resolve(path) == c.resolve(after) or c.digest(path) == c.digest(after):
            return None
    try:
        doc = load_json(c.resolve(path))
    except BAD_RECORD:
        return None
    if field == "prior_record" and doc.keys() - {
        "candidates", "visible_to", "choice", "reason", "rejected", "recorded_at", "unfinished_policy",
        "signal_range", "identity_keys", "contract_scope"
    }:
        return None
    bound = ["signal_range", "identity_keys", "contract_scope"]
    if field == "scope_ref":
        if doc.keys() & {"choice", "rejected", "recorded_at", "candidates", "visible_to"}:
            return None
        bound.extend(("observed_to", "known_at", "revealed_at"))
    if all(k in doc and doc[k] == row.get(k) for k in bound):
        return doc


def _instant(mark, calendar):
    day, _, clock = trading_mark(mark)
    d = date.fromisoformat(day)
    if clock.hour >= 20 or clock.hour < 3:
        night = date.fromisoformat(calendar[d.strftime("%Y%m%d")])
        if night >= d or night.weekday() >= 5:
            raise ValueError("夜盘自然日无效")
        d = night + timedelta(days=clock.hour < 3)
    return datetime.combine(d, clock, LOCAL)


def _chronology(c, row, plan):
    """夜盘只采用有指纹的交易日历映射。缺少映射时保留未知。"""
    try:
        path = row.get("calendar_ref")
        calendar = load_json(c.resolve(path)) if path and path in row["evidence_refs"] else {}
        if _instant(plan["visible_to"], calendar) > timestamp(plan["recorded_at"]):
            return False
        return not row.get("known_at") or _instant(row["known_at"], calendar) <= timestamp(row["revealed_at"])
    except (*BAD_RECORD, KeyError):
        return None


def _source(c, row, keys):
    path = row.get("source_ref")
    if row["dataset_id"] in c.datasets:
        if not keys <= c.sample_keys.get(row["dataset_id"], set()):
            return False
        if path is None:
            return True
    if (not isinstance(path, str) or path not in row["evidence_refs"]
            or path in (row.get("prior_record"), row.get("scope_ref"))):
        return False
    try:
        source = load_json(c.resolve(path))
        return (source["dataset_id"] == row["dataset_id"]
                and keys <= {_identity(x) for x in source["identity_keys"]})
    except (*BAD_RECORD, KeyError, InvalidOperation):
        return False


def _prior(row, plan, post, keys):
    if not plan or not post or not row.get("revealed_at"):
        return False
    try:
        fields(plan, "recorded_at visible_to reason unfinished_policy")
        if post.get("prior_digest") != row["evidence_refs"][row["prior_record"]]:
            return False
        strings(plan["candidates"], "candidates")
        selected = plan["choice"]
        candidates = {_contract(v) for v in plan["candidates"]}
        if len(candidates) != len(plan["candidates"]):
            return False
        if not candidates or not set(row["contract_scope"]) <= candidates:
            return False
        if selected is not None and selected not in row["contract_scope"]:
            return False
        rejected = plan["rejected"]
        if not isinstance(rejected, dict) or set(rejected) != candidates - {selected}:
            return False
        if any(not isinstance(x, str) or not x.strip() for x in rejected.values()):
            return False
        visible = trading_mark(plan["visible_to"])
        if any(k[-2] > visible for k in keys):
            return False
        first, last = map(_day, row["signal_range"])
        return (first <= visible[0] <= last and timestamp(plan["recorded_at"]) < timestamp(row["revealed_at"])
                and (not row.get("known_at") or visible < trading_mark(row["known_at"])))
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def _keys(identities):
    keys, missing = set(), set()
    for raw in identities:
        try:
            keys.add(_identity(raw))
        except (ValueError, KeyError, TypeError, InvalidOperation):
            try:
                missing.add(_contract(raw.get("inst", raw.get("instrument_id"))))
            except (ValueError, AttributeError):
                missing.add("*")
    return keys, missing


def _exposure(c, row, keys, indexed, start, end, contracts):
    incomplete = set()
    matches = []
    warmup = False
    for old in c.usage:
        if old["record"] == row["record"]:
            continue
        if old.get("revealed_at") and row.get("revealed_at"):
            previous_time, current_time = timestamp(old["revealed_at"]), timestamp(row["revealed_at"])
            if previous_time > current_time:
                continue
            if previous_time == current_time and any(keys & group for group in indexed[old["record"]].values()):
                incomplete.update(contracts)
                continue
        left, right = map(_day, old.get("signal_range") or (None, None))
        # 最后一条信号平仓或结束观察前，该段行情仍可能已被看到。
        through = [right] if right else []
        if old.get("observed_to"):
            through.append(_day(old["observed_to"].split()[0]))
        if old.get("known_at"):
            through.append(trading_mark(old["known_at"])[0])
        right = max(through, default=None)
        if start and left and right and row["warmup_from"] and row["warmup_from"] <= right < start:
            warmup = True
        previous = indexed[old["record"]]
        if old["purpose"] != "未知":
            for path, old_keys in previous.items():
                common = keys & old_keys
                if common:
                    matches.append(dict(path=path, count=len(common)))
        elif any(keys & old_keys for old_keys in previous.values()):
            incomplete.update(contracts)
        if not left or not right or (start and left <= end and start <= right):
            scope = {v.upper() for v in old.get("contract_scope") or ()}
            if not scope or "*" in scope:
                incomplete.update(contracts)
            else:
                affected = contracts & scope
                if old["purpose"] == "未知" or not any(previous.values()):
                    incomplete.update(affected)
                missing = old.get("missing_keys", old.get("incomplete_contracts", []))
                incomplete.update(affected if "*" in missing else affected.intersection(missing))
    return matches, warmup, incomplete


def _calibration(row, keys, start, end, unfinished):
    known = trading_mark(row["known_at"]) if row.get("known_at") else None
    limit = trading_mark(row["observed_to"]) if row.get("observed_to") else None
    if not known:
        return "未完结单列" if unfinished else "结果可知时刻未知"
    if not limit:
        return "观察截止未知"
    if (end and (known[0] < start or limit[0] < end)) or any(k[-2] > known for k in keys):
        return "结果或观察区间不符"
    return "截止时已可知" if known <= limit else "截止后才可知"


def _assess(c, row, keys, indexed):
    bounds = row.get("signal_range") or [None, None]
    start, end = map(_day, bounds)
    contracts = {v.upper() for v in row.get("contract_scope") or ()}
    matches, warmup, incomplete = _exposure(c, row, keys, indexed, start, end, contracts)
    post = _scope(c, row, "scope_ref")
    plan = _scope(c, row, "prior_record")
    prior = _prior(row, plan, post, keys)
    sequence = _chronology(c, row, plan) if prior else True
    prior = prior and sequence is True
    complete = bool(not incomplete and start and keys and len(keys) == len(row.get("identity_keys") or ())
                    and {k[0] for k in keys} == contracts and row.get("observed_to") and post
                    and row["binding"] and _source(c, row, keys)
                    and row.get("split_consistent", True) and sequence is not None)
    unfinished = plan.get("unfinished_policy") if prior else None
    timing = _calibration(row, keys, start, end, unfinished)
    overlap = bool(matches) or row["purpose"] in {"探索", "校准", "历史重放"}
    state = eligibility(overlap, complete and timing == "截止时已可知" and row["purpose"] == "验证", prior)
    exposed = overlap or bool(row.get("revealed_at") or row.get("archive_runs"))
    row.update(eligibility=state, current_exposure="已使用" if exposed else "未知",
               warmup_overlap=warmup, matches=matches, calibration=timing,
               unfinished_policy=unfinished, incomplete_contracts=sorted(incomplete | set(row["missing_keys"])))
    if row["purpose"] in {"验证", "校准"}:
        code = "SAMPLE_USED" if overlap else "SAMPLE_REVIEW"
        subject = row.get("experiment_id") or row["dataset_id"]
        c.issue(code, subject, row["record"], f"{row['purpose']} · {state} · {timing}",
                "核对实际推动、同批方案切分及揭示前凭据。", level="review", scope=[subject, row["dataset_id"]])


def _binding(c, row, item, keys):
    eid = row.get("experiment_id")
    exp = c.experiments.get(eid)
    if not exp or not item or exp["dataset_id"] != row["dataset_id"] or item["purpose"] != "验证":
        return False
    if exp.get("dataset_sha256") != c.digest(c.datasets[row["dataset_id"]]["path"]):
        return False
    # 送审与首跑去重使用相同范围，部分样本不能代替整次验证。
    if (not keys or keys != c.sample_keys[row["dataset_id"]] or item["incomplete_contracts"]
            or row["missing_keys"] or len(keys) != len(row["identity_keys"])):
        return False
    if any(i["level"] == "error" and {eid, row["dataset_id"]}.intersection(i["scope"]) for i in c.issues):
        return False
    bounds = list(map(_day, row.get("signal_range") or ()))
    if bounds != item["signal_range"] or not all(bounds):
        return False
    if item["warmup_from"] and item["warmup_from"] != row["warmup_from"]:
        return False
    if item.get("outcome_source") and item["observed_to"]:
        # 已归档的实际最晚出场日优先于手填的结果可知日。观察尾部可更长。
        return all(row.get(k) and trading_mark(row[k])[0] >= item["observed_to"]
                   for k in ("known_at", "observed_to"))
    return not item["observed_to"] or (row.get("observed_to") and
                                       trading_mark(row["observed_to"])[0] == item["observed_to"])


def _same_event(c, row, keys):
    """只有首次归档实际锁定的用途记录能代表该归档，不能靠事后同名或同题豁免。"""
    eid = row["experiment_id"]
    if not row["binding"] or not row["valid_evidence"] or not row.get("revealed_at"):
        return False
    runs = c.experiments[eid]["runs"]
    if not runs:
        return False
    plan = _scope(c, row, "prior_record")
    if not _prior(row, plan, _scope(c, row, "scope_ref"), keys) or not _chronology(c, row, plan):
        return False
    first = c.runs[eid, runs[0]]
    try:
        instant = datetime.strptime(runs[0], "RUN-%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
    except ValueError:
        return False
    return (not first.get("comparison") and instant > timestamp(row["revealed_at"])
            and first.get("usage") == {"path": row["record"], "sha256": c.digest(row["record"])}
            and first.get("dataset_sha256") == c.experiments[eid]["dataset_sha256"])


def check(c):
    indexed = {}
    archives = {}
    c.sample_keys = defaultdict(set)
    for ds in c.datasets.values():
        experiments = [e for e in c.experiments.values() if e["dataset_id"] == ds["id"]]
        for exp in experiments or [{}]:
            purpose = exp.get("purpose", ds.get("purpose"))
            if ds["id"] in EXPLORATION and EXPLORATION[ds["id"]] == c.digest(ds["path"]):
                purpose = "探索"
            if not isinstance(purpose, str) or purpose not in PURPOSES:
                purpose = "未知"
                c.issue("USAGE_UNKNOWN", ds["id"], ds["path"], "样本用途未明确。",
                        "核对原件并补充用途。", level="review")
            try:
                item, keys = _archive(c, ds, exp, purpose)
            except (*BAD_RECORD, KeyError, IndexError, AttributeError, csv.Error, InvalidOperation) as exc:
                c.issue("USAGE_KEYS", ds["id"], ds["path"], f"历史样本身份不完整 · {exc}",
                        "查阅原数据定义与主键。", level="review")
                item = dict(dataset_id=ds["id"], experiment_id=exp.get("experiment_id"),
                            record=(exp or ds)["path"], purpose="未知", eligibility="未知")
                keys = {}
            for group in keys.values():
                c.sample_keys[ds["id"]].update(group)
            if exp:
                archives[exp["experiment_id"]] = item
            if purpose == "验证" and not exp.get("runs"):
                continue
            item["current_exposure"] = item["eligibility"]
            c.usage.append(item)
            indexed[item["record"]] = keys
    extra = list(records(c, "usage", _validate, by_topic=False))
    groups = defaultdict(list)
    for row in extra:
        path = row["record"]
        keys, missing = _keys(row.get("identity_keys") or ())
        scope = {name.upper() for name in row.get("contract_scope") or ()}
        row["missing_keys"] = sorted(missing | (scope - {key[0] for key in keys}))
        indexed[path] = {path: keys}
        if row["purpose"] == "验证":
            eid = row.get("experiment_id")
            item = archives.get(eid)
            row["binding"] = bool(_binding(c, row, item, keys))
            if not row["binding"]:
                c.issue("USAGE_BINDING", eid or row["dataset_id"], path, "验证实验、数据版本或范围不符。",
                        "按实际执行实验及冻结切分核对，方法引用不能代替实际输入。", level="review")
            elif _same_event(c, row, keys):
                row["archive_runs"] = c.experiments[eid]["runs"]
                c.usage.remove(item)
        else:
            row["binding"] = False
        if row.get("split_id"):
            groups[row["split_id"]].append(row)
    for name, group in groups.items():
        splits = {(r["warmup_from"], tuple(map(_day, r.get("signal_range") or ())), r.get("observed_to"),
                   str((_scope(c, r, "prior_record") or {}).get("unfinished_policy")))
                  for r in group}
        if len(splits) > 1:
            for r in group:
                r["split_consistent"] = False
                c.issue("SPLIT_MISMATCH", r.get("experiment_id") or r["dataset_id"], r["record"],
                        f"同批方案 {name} 切分不一致。", "统一预热、信号与观察截止后再比较。", level="review")
    c.usage.extend(extra)
    for row in extra:
        path = row["record"]
        _assess(c, row, indexed[path][path], indexed)
