"""只关闭已核实的同一对象、用途、路径和版本对，保留原始差异。"""

from pathlib import PurePosixPath

from research import manage
from research.engines import ENGINES

from .formats import evidence_valid, fields, hashes, strings, timestamp
from .handoff import related
from .scan import records


IDENTITY = ("subject", "role", "path", "before_digest", "after_digest")


def covers(record, change, evidence_valid):
    return (evidence_valid and record["outcome"] == "一致"
            and all(record.get(k) == change.get(k) for k in IDENTITY))


def _reproduction(c, row):
    fields(row, "subject baseline_run reproduction_run executor independence_basis input_digest reviewer "
                "reviewed_at limitations")
    timestamp(row["reviewed_at"])
    eid = row["subject"]
    if eid not in c.topics[row["topic_id"]]["experiments"] or eid not in c.experiments:
        raise ValueError("复现实验不属于本题")
    if c.experiments[eid].get("engine") not in ENGINES:
        raise ValueError("没有可核验的实验定义")
    original, repeat = row["baseline_run"], row["reproduction_run"]
    first, other = c.runs.get((eid, original)), c.runs.get((eid, repeat))
    if not first or not other or original == repeat or other.get("comparison") != original:
        raise ValueError("复算必须指向同一实验的明确基准")
    if (other.get("executor") != row["executor"] or not first.get("executor")
            or (first["executor"] == row["executor"] and first.get("environment") == other.get("environment")
                and first.get("platform") == other.get("platform"))):
        raise ValueError("未标明独立执行者或独立环境")
    if (not first.get("dataset_sha256") or first["dataset_sha256"] != row["input_digest"]
            or other.get("dataset_sha256") != row["input_digest"]
            or first["versions"].get("dataset") != other["versions"].get("dataset")):
        raise ValueError("独立复算输入版本不一致")
    needed = {eid, first["dataset"], f"{eid}/{original}", f"{eid}/{repeat}"}
    if any(i["level"] == "error" and needed.intersection(i["scope"]) for i in c.issues):
        raise ValueError("被复现的运行或输入未通过归档检查")
    comparison = manage.compare_results(first, other["outputs"], other["summary"], row["input_digest"])
    if row.get("comparison") != comparison or other.get("matched") != comparison:
        raise ValueError("复算的明细、摘要或展示对照记录不符")
    if row["valid"]:
        for path in row["evidence_refs"]:
            source = c.resolve(path)
            if not source.is_relative_to(c.root / "research/reviews") or path == row["record"]:
                continue
            proof = source.read_bytes()
            if all(token.encode() in proof for token in (eid, original, repeat, row["executor"])):
                return
    raise ValueError("独立执行凭据未绑定实验、两次运行与执行者")


def _validate(c, row):
    row["valid"] = evidence_valid(c, row.get("evidence_refs")) and not any(
        i["path"] == row["record"] and i["level"] == "error" for i in c.issues)
    if row.get("kind") == "reproduction":
        _reproduction(c, row)
        return
    fields(row, "subject role path method reviewer reviewed_at outcome limitations")
    strings(row.get("resolves", []), "resolves")
    timestamp(row["reviewed_at"])
    hashes({k: row.get(k) for k in ("before_digest", "after_digest")}, "版本")
    c.resolve(row["path"])
    if row["outcome"] not in {"一致", "存在差异", "无法验证"}:
        raise ValueError("未识别的核对结论")
    if row["subject"] not in related(c, row["topic_id"]):
        raise ValueError("复核对象不属于该专题")
    row["closed"] = False
    if not row["valid"]:
        c.issue("REVIEW_EVIDENCE", row["topic_id"], row["record"], "复核记录或依据缺失、已变动。",
                "恢复原始证据或追加新复核。", level="review")


def _closed(c, issue, path):
    subject = issue["subject"]
    if issue["code"] == "REFERENCE_DRIFT":
        role = "dataset.reference"
        before = c.datasets[subject]["reference_at_archive"][path]
    else:
        role = "run." + issue["role"]
        versions = c.runs[tuple(subject.split("/"))]["versions"]
        before = versions.get(issue["role"], {}).get(path)
    change = dict(subject=subject, role=role, path=path, before_digest=before,
                  after_digest=c.digest(path), closed=False, reviews=[])
    rows = {r["record"]: r for r in c.reviews if r.get("kind") != "reproduction"
            and all(r.get(k) == change[k] for k in IDENTITY)}
    change["reviews"] = sorted(rows)
    resolved = set()
    for name, row in sorted(rows.items(), key=lambda item: timestamp(item[1]["reviewed_at"])):
        if not row.get("resolves") or not row["valid"]:
            continue
        refs = {ref if ref.startswith("research/reviews/") else str(PurePosixPath(name).parent / ref)
                for ref in row["resolves"]}
        earlier = {k for k, r in rows.items() if r["valid"] and
                   timestamp(r["reviewed_at"]) < timestamp(row["reviewed_at"])}
        open_reviews = earlier - resolved
        if not open_reviews <= refs <= earlier:
            c.issue("REVIEW_RESOLUTION", subject, name, "复核引用不完整、版本不符或未早于处理记录。",
                    "列明对应的有效复核记录。", level="review")
            row["valid"] = False
            continue
        resolved.update(refs)
    live = [r for name, r in rows.items() if name not in resolved]
    outcomes = {r["outcome"] for r in live if r["valid"]}
    change["status"] = "待复核"
    if any(not r["valid"] for r in live):
        change["status"] = "复核依据失效"
    elif len(outcomes) > 1:
        change["status"] = "复核结论冲突" if "存在差异" in outcomes else "复核证据不足"
        c.issue("REVIEW_CONFLICT", subject, path, change["status"] + " · " + "、".join(sorted(outcomes)),
                "核对全部意见并追加明确引用的处理记录。", level="review", scope=issue["scope"])
    elif live and all(covers(r, change, r["valid"]) for r in live):
        change["status"] = "已复核"
        change["closed"] = True
        for r in live:
            r["closed"] = True
    elif live:
        change["status"] = "已发现差异" if "存在差异" in outcomes else "复核证据不足"
    for name in resolved:
        rows[name]["resolved"] = True
    c.changes.append(change)
    return change["closed"]


def check(c):
    c.reviews = list(records(c, "reviews", _validate))
    for key, topic in c.topics.items():
        if topic["reproduction"] != "L4":
            continue
        covered = {r["subject"] for r in c.reviews if r["topic_id"] == key and r.get("kind") == "reproduction"}
        required = {eid for eid in topic["experiments"] if not c.experiments.get(eid, {}).get("sealed")}
        if not required or not required <= covered:
            c.issue("REPRODUCTION_UNVERIFIED", key, topic["path"], "L4 缺少有效独立复算证据。",
                    "补充独立执行和复核依据，封存版只作历史追溯。", missing=sorted(required - covered))
    issues, c.issues = c.issues, []
    for issue in issues:
        if issue["code"] == "REFERENCE_DRIFT":
            if _closed(c, issue, issue["path"]):
                continue
        elif issue["code"] == "VERSION_DRIFT" and isinstance(issue["changed"], list):
            remaining = [p for p in issue["changed"] if not _closed(c, issue, p)]
            if not remaining:
                continue
            issue = dict(issue, changed=remaining)
        c.issues.append(issue)
