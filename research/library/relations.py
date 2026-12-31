"""对照来源与用途。决定关联、实际采纳及跨专题引用分别检查。"""

import posixpath
import re
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

MD = MarkdownIt("commonmark", {"html": False}).enable("table")
PAGES = {"research/index.html", "research/interactive/index.html"}
# 旧决定的 topics 同时用于资料导航。此条只确认最终回测的时间安排。
SCHEDULE_ONLY = {"D-S5-001"}


def _headings(path):
    headings = set()
    tokens = MD.parse(path.read_text(encoding="utf-8-sig"))
    for i, t in enumerate(tokens):
        if t.type == "heading_open":
            name = tokens[i + 1].content.lower()
            headings.add(re.sub(r"[^\w\- ]", "", name).replace(" ", "-"))
    return headings


def _links(c, owner, name, anchors):
    try:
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


def _decisions(c):
    effective = set()
    for key, d in c.decisions.items():
        for topic in d["topics"]:
            if topic not in c.topics:
                c.issue("DECISION_TOPIC", key, d["path"], f"专题 {topic} 找不到。", "核对适用范围。")
        if d["status"] != "已生效" or key in c.collisions:
            continue
        missing = [label for label in ("确认依据", "适用范围", "替代关系", "生效位置")
                   if not re.search(rf"^\*\*{label}。\*\*[^\S\n]*\S", d["body"], re.M)]
        if missing:
            c.issue("DECISION_EVIDENCE", key, d["path"], "未记载" + "、".join(missing),
                    "核对用户确认原意和生效范围。", scope=[key, *d["topics"]])
        elif key not in SCHEDULE_ONLY:
            effective.add(key)
    return effective


def check(c):
    info = c.coverage["relations"] = dict(shared_experiments=0, decision_dependencies_only=0)
    effective = _decisions(c)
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
                if dep not in c.datasets and dep not in c.topics and c.digest(dep) is None:
                    c.issue("DEPENDENCY_MISSING", key, name, f"依赖无效 {dep}", "检查路径或资料版本。",
                            field=f"depends_on.{role}", target=dep)
        own_evidence = set()
        for did in deps["decision"]:
            if did not in c.decisions:
                c.issue("DECISION_MISSING", key, name, f"引用决定 {did} 缺失。", "恢复原决定并复核适用范围。",
                        field="depends_on.decision", target=did)
            elif key not in c.decisions[did]["topics"]:
                info["decision_dependencies_only"] += 1
            elif did in effective:
                own_evidence.add(did)
        if topic["decision_status"] == "用户采纳" and not own_evidence:
            c.issue("UNSUPPORTED_ADOPTION", key, name, "没有直接适用于本题的已生效决定。",
                    "核对用户依据，保留研究与采纳的区别。")
    anchors = {}
    for key, doc in {**c.topics, **c.decisions}.items():
        _links(c, key, doc["path"], anchors)
    for name in ("research/README.md", "research/GUIDE.md"):
        _links(c, name, name, anchors)
