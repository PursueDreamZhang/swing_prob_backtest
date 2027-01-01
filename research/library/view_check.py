"""只读核对离线首页、图册及内嵌文档，事实来源始终是研究原件。"""

import hashlib
import posixpath
import re
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

from .formats import loads

HOME = "research/index.html"
GALLERY = "research/interactive/index.html"
LABELS = {"topics": "专题", "decisions": "决定", "experiments": "实验", "runs": "运行", "gallery": "交互图"}
MD = MarkdownIt("commonmark", {"html": False}).enable("table")


class _Page(HTMLParser):
    """读取可见文字、链接和原始 JSON，不执行页面脚本。"""

    def __init__(self, html):
        super().__init__()
        self.links = []
        self.tags = set()
        self.inline_script = False
        self.text = []
        self.payload = []
        self.script = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        attrs = dict(attrs)
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"] or "")
        if tag in ("script", "style"):
            self.script = "style" if tag == "style" else attrs.get("id") or ""

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.script = None

    def handle_data(self, data):
        if self.script not in (None, "style", "archive") and data.strip():
            self.inline_script = True
        if self.script == "archive":
            self.payload.append(data)
        elif self.script is None:
            self.text.append(data)

    def words(self):
        return "".join("".join(self.text).split())


def _view(c, code, subject, message, path=HOME, **extra):
    c.issue(code, subject, path, message, "按原件核对，保留原始证据", level="view", **extra)


def _read_page(c, path, kind, preview):
    try:
        if preview is not None:
            return _Page(preview[path].decode())
        return _Page(c.resolve(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        _view(c, kind + "_MISSING", path, "离线页面缺失", path)
    except (OSError, ValueError) as exc:
        _view(c, kind + "_INVALID", path, f"无法读取离线页面 · {exc}", path)
    return None


def _gallery(c, preview):
    """固定案例由实际文件枚举，未封存实验按每个不同版本的图取首次运行。"""
    pages = set()
    try:
        folder = c.resolve("research/interactive")
        pages.update(f"interactive/{p.name}" for p in folder.glob("*.html") if p.name != "index.html")
    except (OSError, ValueError):
        _view(c, "GALLERY_INVALID", GALLERY, "无法枚举固定图", GALLERY)
    seen = set()
    for (eid, rid), record in sorted(c.runs.items()):
        if c.experiments.get(eid, {}).get("sealed"):
            continue
        digest = record.get("outputs", {}).get("comparison.html")
        if digest and (eid, digest) not in seen:
            seen.add((eid, digest))
            pages.add(f"experiments/{eid}/runs/{rid}/comparison.html")

    valid = set()
    for path in sorted(pages):
        name = "research/" + path
        figure = _read_page(c, name, "FIGURE", None)
        if not figure:
            continue
        if (not figure.inline_script or not figure.tags.intersection({"div", "svg", "main", "canvas"})
                or not figure.tags.intersection({"input", "select", "button"})):
            _view(c, "FIGURE_INVALID", path, "交互图缺少图表容器、脚本或控件", name)
        else:
            valid.add(path)
    c.coverage["figures"] = dict(checked=len(pages), failed=len(pages - valid), valid=len(valid))
    gallery = _read_page(c, GALLERY, "GALLERY", preview)
    if not gallery:
        return pages
    c.coverage["views"]["checked"] += 1
    links = set()
    for href in gallery.links:
        try:
            parts = urlsplit(href)
            target = unquote(parts.path)
            if target.endswith(".html"):
                if parts.scheme or parts.netloc:
                    raise ValueError("非本地图册")
                path = c.resolve(posixpath.normpath(posixpath.join("research/interactive", target)))
                links.add(path.relative_to(c.root / "research").as_posix())
                if not path.is_file():
                    _view(c, "GALLERY_LINK", href, "图册指向的页面不存在", GALLERY)
        except (ValueError, OSError):
            _view(c, "GALLERY_LINK", href, "图册链接越界或无法读取", GALLERY)
    for path in sorted(pages - links):
        _view(c, "GALLERY_OMISSION", path, "独立图册未收录该图", GALLERY)
    return pages


def _document_changes(c, docs, preview):
    """按正文比对。首页另存标题、重写了导航链接和样式，故只比较正文可见文本。"""
    sources = {obj["path"]: (key, obj["body"]) for group in (c.topics, c.decisions)
               for key, obj in group.items()}
    for name in ("research/README.md", "research/GUIDE.md"):
        try:
            content = preview[name].decode() if preview and name in preview else c.resolve(name).read_text(encoding="utf-8")
            sources[name] = (name, content)
        except (ValueError, OSError):
            _view(c, "VIEW_SOURCE_MISSING", name, "首页对应的文档缺失")
    changed = []
    for name, (key, body) in sorted(sources.items()):
        doc = docs.get(name.removeprefix("research/"))
        if doc is None:
            _view(c, "VIEW_MISSING_DOCUMENT", key, "首页缺少对应全文", scope=[key])
            continue
        content = re.sub(r"^\s*# [^\n]*\n", "", body)
        if name == "research/README.md":
            content = re.sub(r"<!-- catalog:(start|end) -->", "", content)
        expected = _Page(MD.render(content)).words()
        shown = _Page(doc["html"]).words()
        if expected != shown:
            changed.append(key)
            _view(c, "VIEW_BODY_CHANGED", key, f"首页正文与 {name} 不同", scope=[key],
                  expected=hashlib.sha256(expected.encode()).hexdigest(),
                  actual=hashlib.sha256(shown.encode()).hexdigest())
    return changed


def _field_changes(c, topics, experiments, docs):
    changed = {}

    def compare(key, field, current, shown):
        if current != shown:
            changed.setdefault(key, []).append(field)

    for tid in c.topics.keys() & topics.keys():
        source, card = c.topics[tid], topics[tid]
        compare(tid, "step", "出场" if source["step"] == "exit" else f"Step {source['step']}", card.get("stage"))
        for field, ui in (("updated", "updated"), ("research_status", "state"),
                          ("reproduction", "repro"), ("effect_validation", "effect"),
                          ("decision_status", "review")):
            value = card.get(ui)
            if field == "decision_status" and value == "已采纳":
                value = "用户采纳"
            expected = str(source.get(field))
            if field == "decision_status" and c.decision_groups.get(tid, {}).get("conflicts"):
                expected = "决定冲突待核对"
            compare(tid, field, expected, value)
    for did, item in c.decisions.items():
        doc = docs.get(item["path"].removeprefix("research/"))
        if doc:
            for field in ("date", "status"):
                compare(did, field, str(item.get(field)), doc.get(field))
    for eid in c.experiments.keys() & experiments.keys():
        card, source = experiments[eid], c.experiments[eid]
        spec = card["spec"]
        fields = set(source) - {"path", "sealed", "runs", "archive_files"}
        for field in sorted(fields | set(spec)):
            compare(eid, "spec." + field, source.get(field), spec.get(field))
        topic = topics.get(source["topic_id"], {})
        compare(eid, "topic_id", topic.get("id"), card["topic"])
        compare(eid, "runs", sorted(source["runs"]), sorted(r["id"] for r in card["runs"]))
        for row in card["runs"]:
            record = c.runs.get((eid, row["id"]))
            if record:
                for field in ("comparison", "executor"):
                    compare(eid, row["id"] + "." + field, record.get(field), row.get(field))
                compare(eid, row["id"] + ".matched", record.get("matched"), row.get("match"))
        if source["runs"]:
            first = c.runs.get((eid, source["runs"][0]))
            if first:
                compare(eid, "summary", first.get("summary"), card.get("summary"))
    for key, fields in sorted(changed.items()):
        _view(c, "VIEW_FIELDS_CHANGED", key, "首页字段不同 · " + "、".join(fields), scope=[key])
    return dict(sorted(changed.items()))


def _compare_ids(c, home, group, expected, shown):
    home[group] = [len(expected), len(shown)]
    duplicates = {k for k, n in Counter(shown).items() if n > 1}
    for diff, label, keys in (("missing", "缺少", expected - set(shown)),
                              ("extra", "多出", set(shown) - expected),
                              ("duplicate", "重复", duplicates)):
        ids = home[diff + "_" + group] = []
        for key in sorted(keys):
            if group == "runs":
                eid, subject = key
                scope = [eid, subject, f"{eid}/{subject}"]
            elif group == "gallery" and key.startswith("experiments/"):
                subject, scope = key, [key, key.split("/")[1]]
            else:
                subject, scope = key, [key]
            ids.append(subject)
            _view(c, f"VIEW_{diff}_{group}".upper(), subject, f"首页{label}{LABELS[group]}", scope=scope)


def check(c, preview=None):
    home = {}
    # 覆盖数按“首页、独立图册”两份快照计，能读取但内容有差异时另列 view 提示。
    coverage = c.coverage["views"] = {"checked": 0, "failed": 0, "skipped": 0}
    pages = _gallery(c, preview)
    page = _read_page(c, HOME, "HOME", preview)
    if not page:
        coverage["failed"] = 2 - coverage["checked"]
        return home
    try:
        data = loads("".join(page.payload))
        topics = {t["rid"]: t for t in data["topics"] if t.get("rid")}
        docs = {d["source"]: d for d in data["docs"]}
        experiments = {e["id"]: e for e in data["experiments"]}
        pairs = (
            ("topics", set(c.topics), [t["rid"] for t in data["topics"] if t.get("rid")]),
            ("decisions", set(c.decisions), [d["id"].upper() for d in data["docs"]
                                             if d["source"].startswith("decisions/")]),
            ("experiments", set(c.experiments), [e["id"] for e in data["experiments"]]),
            ("runs", set(c.runs), [(e["id"], r["id"]) for e in data["experiments"] for r in e["runs"]]),
            ("gallery", pages, [g["url"] for g in data["gallery"]]),
        )
        for group, expected, shown in pairs:
            _compare_ids(c, home, group, expected, shown)
        home["changed_fields"] = _field_changes(c, topics, experiments, docs)
        home["changed_documents"] = _document_changes(c, docs, preview)
        coverage["checked"] += 1
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        _view(c, "HOME_INVALID", HOME, f"首页内嵌的研究快照无法核对 · {exc}")
    coverage["failed"] = 2 - coverage["checked"]
    return home
