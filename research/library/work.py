"""并行工作的交接点与正文草稿。写入前在同一个同步锁内重读版本。"""

from collections import defaultdict
from datetime import UTC, datetime
import difflib
import os
import re
from secrets import token_hex
from tempfile import NamedTemporaryFile

from research.core import pack, sha
from .formats import fields, hashes, header, load_json, strings, timestamp
from . import audit, relations, reviews, tables
from .handoff import related
from .scan import BAD_RECORD, records, scan
from .sync import _lock

STATES = {"进行中", "暂停", "完成", "中断待核对"}


def _validate(c, row):
    fields(row, "id topic_id owner initial_digest goal status last_handoff updated_at")
    timestamp(row["updated_at"])
    hashes({"initial": row["initial_digest"]}, "正文版本")
    strings(row.get("experiments"), "experiments")
    if row["status"] not in STATES or row["record"] != f"research/work/{row['topic_id']}/{row['id']}.json":
        raise ValueError("工作号、专题或状态无效")
    strings(row.get("resolves", []), "resolves")
    if row.get("resolves") and (row["status"] != "完成" or not row.get("draft")
                                or not row.get("draft_digest") or row.get("conflict")):
        raise ValueError("只有完成且保留草稿的合并工作才能解决冲突")
    if row.get("draft_digest") and (not row.get("draft") or c.digest(row["draft"]) != row["draft_digest"]):
        raise ValueError("工作草稿版本已变化")
    if "preparing" in row:
        strings(row["preparing"], "待合并工作")
        if (row["status"] != "暂停" or not row.get("draft_digest") or
                row["draft"] != f"research/work/{row['topic_id']}/{row['id']}.md"):
            raise ValueError("中断记录缺少独立目标草稿")
    if row.get("next") is not None:
        fields(row, "next")
    for eid in row["experiments"]:
        if eid not in c.experiments or eid in c.collisions:
            raise ValueError(f"无法定位实验 {eid}")
    if row.get("draft") is not None:
        fields(row, "draft")
    for name in {row.get("draft"), row["last_handoff"]} - {None}:
        if c.digest(name) is None:
            raise ValueError(f"工作交接依据丢失 {name}")
        c.required.add(name)


def check(c):
    active = defaultdict(list)
    c.work = list(records(c, "work", _validate))
    conflicts = {(r["topic_id"], r["id"]): r for r in c.work
                 if r.get("conflict") and r["status"] == "中断待核对" and r.get("draft")}
    for row in c.work:
        row.pop("resolved_by", None)
    for merge in c.work:
        for ident in merge.get("resolves", []):
            target = conflicts.get((merge["topic_id"], ident))
            if (not target or target.get("resolved_by") or
                    timestamp(target["updated_at"]) >= timestamp(merge["updated_at"])):
                c.issue("INVALID_MERGE", merge["topic_id"], merge["record"], "合并来源无效或已处理。",
                        "核对同一专题内的冲突工作号。")
            else:
                target["resolved_by"] = merge["id"]
    for row in c.work:
        if row.get("resolved_by"):
            continue
        key = row["topic_id"]
        if row["status"] != "完成":
            active[key].append(row["owner"])
        if "preparing" in row:
            actual = c.digest(c.topics[key]["path"])
            state = ("正文已保存" if actual == row["draft_digest"] else
                     "正文尚未替换" if actual == row["initial_digest"] else "正文另有修改")
            c.issue("WORK_INTERRUPTED", key, row["record"], f"{row['owner']} 提交中断，{state}。",
                    f"核对草稿后执行 work save {key} {row['id']} --status 完成。", level="review")
        elif row["status"] in ("暂停", "中断待核对"):
            c.issue("WORK_UNFINISHED", key, row["record"], f"{row['owner']} 的工作{row['status']}。",
                    row.get("next") or "核对最后交接位置及草稿。", level="review")
    for key, owners in active.items():
        if len(owners) > 1:
            c.issue("PARALLEL_WORK", key, c.topics[key]["path"], "并行工作中 · " + "、".join(owners),
                    "合并前比较草稿及各自依据。", level="review")


def _replace(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.chmod(f.name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
    os.replace(f.name, path)


def _preview(root, key, doc, raw):
    """按正式路径解析内存草稿。只用与该专题有关的原件错误阻止提交。"""
    trial = scan(root)
    trial.topics[key] = dict(doc, path=trial.topics[key]["path"])
    audit.audit(trial)
    tables.check(trial)
    relations.check(trial, {key: raw.decode("utf-8-sig")})
    reviews.check(trial)
    scope = related(trial, key)
    return [issue for issue in trial.issues if issue["level"] == "error" and
            (scope.intersection(issue["scope"]) or issue["path"] in scope)]


def update(c, opts):
    key = opts.topic
    if key not in c.topics or key in c.collisions:
        raise ValueError("需要唯一的专题号")
    topic = c.topics[key]
    source = c.resolve(topic["path"])
    folder = f"research/work/{key}"
    with _lock(c):
        c.issues = [i for i in c.issues if key in i["scope"]]
        now = datetime.now(UTC)
        original = source.read_bytes()
        recovering = False
        if opts.action == "start":
            ident = now.strftime("%Y%m%dT%H%M%SZ-") + token_hex(5)
            rel = f"{folder}/{ident}.json"
            row = dict(id=ident, topic_id=key, initial_digest=sha(original), owner=opts.owner, goal=opts.goal,
                       status="进行中", experiments=[], last_handoff=topic["path"])
        else:
            if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{10}", opts.id):
                raise ValueError("无效工作号")
            rel = f"{folder}/{opts.id}.json"
            row = load_json(c.resolve(rel))
            _validate(c, dict(row, record=rel))
            if row["status"] == "完成" or row["topic_id"] != key:
                raise ValueError("工作已经完成或不属于该专题")
            if row.get("conflict"):
                raise ValueError("保留冲突草稿，请从最新正文建立合并工作")
            if "preparing" in row:
                if opts.status != "完成" or opts.resolves or opts.draft or opts.next or opts.experiment:
                    raise ValueError("上次提交中断，只指定 --status 完成，按保留草稿恢复")
                recovering = True
                opts.draft = row["draft"]
                opts.resolves = row.pop("preparing")
            if opts.resolves:
                if not opts.draft or opts.status != "完成":
                    raise ValueError("合并需同时提交完成的草稿")
                current = scan(c.root)
                check(current)
                unresolved = {r["id"] for r in current.work if r["topic_id"] == key and
                              r.get("conflict") and r["status"] == "中断待核对" and not r.get("resolved_by")}
                if not set(opts.resolves) <= unresolved:
                    raise ValueError("只能合并同一专题未处理的冲突工作")
            row["status"] = opts.status
        row["updated_at"] = now.isoformat()
        row["experiments"] = list(dict.fromkeys(row["experiments"] + opts.experiment))
        if opts.next is not None:
            row["next"] = opts.next
        _validate(c, dict(row, record=rel))
        diff = None
        if opts.action == "save" and opts.draft:
            draft = c.resolve(opts.draft)
            raw = draft.read_bytes()
            try:
                doc = header(draft, True)
            except BAD_RECORD as exc:
                raise ValueError(f"专题草稿无效 · {exc}") from exc
            if doc["id"] != key or str(doc["step"]) != str(topic["step"]) or draft == source:
                raise ValueError("需要匹配同一专题的独立草稿")
            if raw != draft.read_bytes() or (recovering and row["draft_digest"] != sha(raw)):
                raise ValueError("读取期间草稿变化")
            row["draft_digest"] = sha(raw)
            row["draft"] = row["last_handoff"] = f"{folder}/{opts.id}.md"
            if not recovering:
                _replace(c.resolve(row["draft"]), raw)
            errors = _preview(c.root, key, doc, raw) if opts.status == "完成" else []
            original = source.read_bytes()
            if recovering and sha(original) == row["draft_digest"]:
                row["last_handoff"] = topic["path"]
                if opts.resolves:
                    row["resolves"] = opts.resolves
            elif sha(original) != row["initial_digest"]:
                row.update(status="中断待核对", conflict=True, current_digest=sha(original))
                row.setdefault("next", "核对最新正文与并列草稿，合并后从新版本开始。")
                diff = "".join(difflib.unified_diff(original.decode().splitlines(True), raw.decode().splitlines(True),
                                                    fromfile=topic["path"], tofile=row["draft"]))
            elif errors:
                row["status"] = "暂停"
                c.issues.extend(errors)
            elif opts.status == "完成":
                # 先持久化目标草稿指纹，再替换正文。恢复只补未完成的写入。
                preparing = dict(row, status="暂停", preparing=sorted(set(opts.resolves)))
                _replace(c.resolve(rel), pack(preparing))
                if source.read_bytes() != original:
                    raise ValueError("正文在替换前发生变化，保留草稿，请核对后恢复")
                if opts.resolves:
                    row["resolves"] = sorted(set(opts.resolves))
                _replace(source, raw)
                row["last_handoff"] = topic["path"]
        if opts.action == "start":
            c.resolve(folder).mkdir(parents=True, exist_ok=True)
            with c.resolve(rel).open("xb") as file:
                file.write(pack(row))
        else:
            _replace(c.resolve(rel), pack(row))
        return dict(row, record=rel, **({"diff": diff} if diff is not None else {}))


def render(row):
    return (f"{row['id']}　{row['owner']} · {row['status']}　{row['record']}\n"
            f"交接位置　{row['last_handoff']}\n" + row.get("diff", ""))
