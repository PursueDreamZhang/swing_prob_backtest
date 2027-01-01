"""对照来源与用途。决定关联、实际采纳及跨专题引用分别检查。"""

from graphlib import CycleError, TopologicalSorter
import posixpath
import re
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

from .history import DECISIONS

MD = MarkdownIt("commonmark", {"html": False}).enable("table")
PAGES = {"research/index.html", "research/interactive/index.html"}
ARRANGEMENTS = {"研究安排", "研究方向"}
DIRECT = {"交易规则", "策略参数", "数据与计算口径"}


def _classify(c, key, d):
    previous = DECISIONS.get(key)
    if previous and previous[0] == c.digest(d["path"]):
        d["decision_type"], d["applies_to"] = previous[1:]
        return True
    scopes = d.get("applies_to", [])
    kind = d.get("decision_type")
    if (isinstance(kind, str) and kind in DIRECT | ARRANGEMENTS and scopes
            and all(v.partition("#")[0] in d["topics"] and v.partition("#")[2].strip() for v in scopes)
            and (kind in ARRANGEMENTS or d.get("effective_refs"))):
        return True
    c.issue("DECISION_SCOPE", key, d["path"], "决定类型、具体议题或生效依据待核对。",
            "保留原文，核对用户决定适用范围。", level="review", scope=[key, *d["topics"]])
    return False


def _headings(path):
    headings = set()
    tokens = MD.parse(path.read_text(encoding="utf-8-sig"))
    for i, t in enumerate(tokens):
        if t.type == "heading_open":
            name = tokens[i + 1].content.lower()
            headings.add(re.sub(r"[^\w\- ]", "", name).replace(" ", "-"))
    return headings


def _links(c, owner, name, anchors, text=None):
    try:
        if text is None:
            text = c.resolve(name).read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        c.invalid(owner, name, exc)
        return
    for token in MD.parse(text):
        if token.type != "inline":
            continue
        for sub in token.children or ():
            if sub.type not in {"link_open", "image"}:
                continue
            href = sub.attrGet("href") or sub.attrGet("src") or ""
            target = ""
            field = f"第 {token.map[0]+1} 行"
            try:
                parts = urlsplit(href)
                if parts.scheme or parts.netloc:
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name),
                                                         unquote(parts.path))) if parts.path else name
                path = c.resolve(target)
                if not path.exists():
                    raise ValueError("不存在")
                if path.is_file():
                    c.required.add(target)
                if parts.fragment and path.suffix == ".md":
                    if target not in anchors:
                        anchors[target] = _headings(path)
                    if unquote(parts.fragment).lower() not in anchors[target]:
                        c.issue("LINK_ANCHOR", owner, name, f"{field}的章节无法定位 {href}",
                                "对照当前文档标题。", field=field, target=href, level="review")
            except (ValueError, OSError) as exc:
                c.issue("LINK_TARGET", owner, name, f"{field}的目标 {href} 无效 · {exc}",
                        "检查相对链接及原文件。", field=field, target=href,
                        level="view" if target in PAGES else "error")


def _cycles(c, kind, graph, paths):
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        nodes = exc.args[1]
        c.issue(kind + "_CYCLE", nodes[0], paths[nodes[0]], "循环引用 · " + " → ".join(nodes),
                "核对来源、比较或替代方向。", scope=nodes)
        return set(nodes)
    return set()


def _decisions(c):
    effective, schedule = set(), set()
    for key, d in c.decisions.items():
        for topic in d["topics"]:
            if topic not in c.topics:
                c.issue("DECISION_TOPIC", key, d["path"], f"专题 {topic} 找不到。", "核对适用范围。")
        if d["status"] == "待同步":
            c.issue("DECISION_PENDING", key, d["path"], "决定待同步，保留现行规则。",
                    "对照适用范围和实际生效位置。", level="review", scope=[key, *d["topics"]])
        if d["status"] != "已生效" or key in c.collisions:
            continue
        missing = [label for label in ("确认依据", "适用范围", "替代关系", "生效位置")
                   if not re.search(rf"^\*\*{label}。\*\*[^\S\n]*\S", d["body"], re.M)]
        if missing:
            c.issue("DECISION_EVIDENCE", key, d["path"], "未记载" + "、".join(missing),
                    "核对用户确认原意和生效范围。", scope=[key, *d["topics"]])
        elif _classify(c, key, d):
            (schedule if d["decision_type"] in ARRANGEMENTS else effective).add(key)
    links = {k: d.get("supersedes", []) for k, d in c.decisions.items()}
    cyclic = _cycles(c, "DECISION", links, {k: d["path"] for k, d in c.decisions.items()})
    effective -= cyclic
    for did, d in c.decisions.items():
        for ref in d.get("effective_refs", []):
            path, _, anchor = ref.partition("#")
            if c.digest(path) is None:
                c.issue("DECISION_TARGET", did, d["path"], f"生效位置缺失 {ref}", "核对用户决定与原文。")
                effective.discard(did)
            else:
                c.required.add(path)
                if anchor and path.endswith(".md") and unquote(anchor).lower() not in _headings(c.resolve(path)):
                    effective.discard(did)
                    c.issue("DECISION_ANCHOR", did, d["path"], f"生效章节无法定位 {ref}",
                            "先按文档核对。", level="review", scope=[did, *d["topics"]])
        for old in links[did]:
            if old not in c.decisions:
                c.issue("DECISION_PREDECESSOR", did, d["path"], f"替代记录缺失 {old}", "恢复前一决定。")
                effective.discard(did)
    for key, topic in c.topics.items():
        owned = {k for k, d in c.decisions.items() if key in d["topics"]}
        scopes_by_id = {did: {v for v in c.decisions[did]["applies_to"] if v.startswith(key + "#")}
                        for did in effective & owned}
        eligible = {did for did, values in scopes_by_id.items() if values}
        replaced = set()
        conflicts = set()
        for did in eligible:
            d = c.decisions[did]
            for old in links[did]:
                scopes = scopes_by_id.get(old, set())
                if old in eligible and scopes and scopes <= scopes_by_id[did]:
                    replaced.add(old)
                elif old in eligible:
                    conflicts.update((old, did))
        active = eligible - replaced
        scopes = {}
        for did in sorted(active):
            for scope in scopes_by_id[did]:
                if scope in scopes:
                    conflicts.update((scopes[scope], did))
                scopes[scope] = did
        conflicts &= active
        if conflicts:
            c.issue("DECISION_CONFLICT", key, topic["path"], "决定范围冲突 · " + "、".join(sorted(conflicts)),
                    "并列核对各自适用范围与替代依据。", level="review")
        pending = {did for did in owned if c.decisions[did]["status"] == "待同步"}
        c.decision_groups[key] = {
            "active": sorted(active - conflicts), "superseded": sorted(replaced),
            "conflicts": sorted(conflicts), "schedule": sorted(owned & schedule),
            "pending": sorted(pending),
            "references": sorted((set(topic["depends_on"]["decision"]) | owned) - eligible - schedule - pending),
        }


def check(c, draft=None):
    info = c.coverage["relations"] = dict(shared_experiments=0, decision_dependencies_only=0)
    _decisions(c)
    _cycles(c, "DATASET", {k: [v["parent"]] if "parent" in v else [] for k, v in c.datasets.items()},
            {k: v["path"] for k, v in c.datasets.items()})
    comparisons = {f"{eid}/{rid}": [f"{eid}/{v['comparison']}"] for (eid, rid), v in c.runs.items()
                   if isinstance(v.get("comparison"), str)}
    _cycles(c, "RUN", comparisons, {f"{eid}/{rid}": f"research/experiments/{eid}/runs/{rid}/result.json"
                                   for eid, rid in c.runs})
    for eid, spec in c.experiments.items():
        owner = spec["topic_id"]
        if owner not in c.topics or eid not in c.topics[owner]["experiments"]:
            c.issue("EXPERIMENT_OWNER", eid, spec["path"], f"主专题 {owner} 缺失或未列该实验。",
                    "核对实验主归属。", scope=[eid, owner])
    for ds, dataset in c.datasets.items():
        if "parent" in dataset and dataset["parent"] not in c.datasets:
            c.issue("MISSING_PARENT", ds, dataset["path"], f"缺少父集 {dataset['parent']}。", "核查输入来源。")
    for key, topic in c.topics.items():
        name = topic["path"]
        for eid in topic["experiments"]:
            if eid not in c.experiments:
                c.issue("EXPERIMENT_MISSING", key, name, f"experiments 找不到 {eid}。",
                        "核对旧目录和实验编号。", field="experiments", target=eid)
            elif c.experiments[eid]["topic_id"] != key:
                info["shared_experiments"] += 1
        deps = topic["depends_on"]
        for role in ("theory", "calculation"):
            for dep in deps[role]:
                if dep in c.datasets or dep in c.topics:
                    continue
                c.required.add(dep)
                if c.digest(dep) is None:
                    c.issue("DEPENDENCY_MISSING", key, name, f"依赖无效 {dep}", "检查路径或资料版本。",
                            field=f"depends_on.{role}", target=dep)
        own_evidence = set()
        for did in deps["decision"]:
            if did not in c.decisions:
                c.issue("DECISION_MISSING", key, name, f"引用决定 {did} 缺失。", "恢复原决定并复核适用范围。",
                        field="depends_on.decision", target=did)
            elif key not in c.decisions[did]["topics"]:
                info["decision_dependencies_only"] += 1
            elif did in c.decision_groups[key]["active"]:
                own_evidence.add(did)
        disputed = c.decision_groups[key]["conflicts"]
        active = c.decision_groups[key]["active"]
        if active and not disputed and topic["decision_status"] != "用户采纳":
            c.issue("DECISION_STATE", key, name, "专题状态与本题直接生效的决定不符 · " + "、".join(active),
                    "核对已生效决定与专题声明，不能按日期自动覆盖。")
        if topic["decision_status"] == "用户采纳" and not own_evidence and not disputed:
            c.issue("UNSUPPORTED_ADOPTION", key, name, "没有直接适用于本题的已生效决定。",
                    "核对用户依据，保留研究与采纳的区别。")
    anchors = {}
    for key, doc in {**c.topics, **c.decisions}.items():
        _links(c, key, doc["path"], anchors, (draft or {}).get(key))
    for name in ("research/README.md", "research/GUIDE.md"):
        _links(c, name, name, anchors)
