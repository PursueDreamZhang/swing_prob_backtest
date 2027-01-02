"""从研究原件生成内存中的四份派生文件。旧 HTML 只用于首迁指纹校验。"""

import json
import posixpath
import re
from datetime import datetime
from html import escape
from urllib.parse import quote, unquote, urlsplit

from research.core import pack, rows, sha
from research.engines import ENGINES

from . import adapters, handoff
from .formats import load_json
from .reviews import grouped
from .view_check import GALLERY, HOME, MD

README = "research/README.md"
VERSION = "research/generated/view.json"
OUTPUTS = (README, HOME, GALLERY, VERSION)
START, END = "<!-- catalog:start -->", "<!-- catalog:end -->"
CHAPTERS = {"docs/backtest-parameters.md": "b", "docs/entry-sop.md": "s"}


def block(text):
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) >= text.index(END):
        raise ValueError(f"{README} 目录边界缺失、重复或顺序错误")
    return text[text.index(START):text.index(END) + len(END)]


def _link(text, target):
    title = re.sub(r"([\\\[\]|<>])", r"\\\1", text.replace("\n", " "))
    return f"[{title}]({quote(target, safe='/#-._')})"


def _catalog(c, text, count):
    lines = ["## 研究目录", "",
             f"{len(c.topics)} 个专题 · {len(c.decisions)} 条决定 · {len(c.experiments)} 个实验 · "
             f"{len(c.runs)} 次运行 · [交互图册（{count}）](interactive/index.html)", "",
             "| 专题 | 决定状态 | 实验与运行次数 |", "|---|---|---|"]
    for key, t in sorted(c.topics.items(), key=lambda v: (str(v[1]["step"]), v[0])):
        title = _link(f"{key}　{t['title']}", t["path"].removeprefix("research/"))
        experiments = " · ".join(_link(f"{eid} × {len(c.experiments[eid]['runs'])}",
                                        c.experiments[eid]["path"].removeprefix("research/"))
                                 for eid in t["experiments"])
        status = c.states.get(key, t)["decision_status"]
        lines.append(f"| {title} | {status} | {experiments or '—'} |")
    new = "\n".join([START, *lines, END])
    if START in text or END in text:
        return text.replace(block(text), new)
    return text.replace("## 从哪里接手", new + "\n\n## 从哪里接手", 1)


def _alias(key):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise ValueError(f"页面编号含无效字符 {key}")
    return key


def _stage(t):
    return "出场" if t["step"] == "exit" else f"Step {t['step']}"


def _experiments(c, aliases):
    cards = []
    for eid, spec in sorted(c.experiments.items()):
        engine = "step3_confirmation" if spec["sealed"] else spec["engine"]
        ds = c.datasets[spec["dataset_id"]]
        files = [quote(posixpath.relpath(p if "/" in p else posixpath.join(posixpath.dirname(ds["path"]), p),
                                        "research")) for p in sorted(ds["files"])]
        runs = []
        for rid in spec["runs"]:
            record = c.runs[eid, rid]
            try:
                when = datetime.strptime(rid, "RUN-%Y%m%dT%H%M%S%fZ").strftime("%m-%d %H:%M:%S")
            except ValueError:
                when = ""
            runs.append(dict(id=_alias(rid), when=when, executor=record.get("executor"), match=record.get("matched"),
                             comparison=record.get("comparison"), evidence=record.get("evidence_run", rid),
                             outputs=sorted(record["outputs"])))
        first = c.runs[eid, spec["runs"][0]]["summary"] if runs else {}
        title = "转向确认 · 首版" if spec["sealed"] else ENGINES.get(engine, {}).get("title", spec["question"])
        status = "已封存" if spec["sealed"] else "当前版本" if engine in ENGINES else "计算能力未验证"
        cards.append(dict(id=_alias(eid), topic=aliases[spec["topic_id"]], files=files, runs=runs, summary=first,
                          spec={k: v for k, v in spec.items() if k not in {"path", "sealed", "runs", "archive_files"}},
                          title=title, status=status, engine=engine,
                          stats=adapters.stats(engine, spec, first)))
    return cards


def _gallery(c, ed):
    by_key = {g.get("experiment") or g.get("url"): g for g in ed["gallery"]}
    order = list(by_key)
    cards = []
    for path in sorted(c.resolve("research/interactive").glob("*.html")):
        url = "interactive/" + path.name
        if path.name != "index.html":
            c.resolve("research/" + url)
            cards.append(by_key.get(url) or dict(id=_alias(path.stem), url=url, title=path.stem,
                                                stage="案例", desc="待归纳"))
    seen = set()
    for (eid, rid), run in sorted(c.runs.items()):
        exp = c.experiments[eid]
        digest = run["outputs"].get("comparison.html")
        if exp["sealed"] or not digest or (eid, digest) in seen:
            continue
        item = by_key.get(eid) or dict(id=eid, experiment=eid, title=exp["question"],
                                       stage=_stage(c.topics[exp["topic_id"]]), desc=exp.get("usage", ""))
        if any(key == eid for key, _ in seen):
            item = dict(item, id=f"{item['id']}-{rid}", desc=f"{rid} · {'新结果待归纳' if rid in handoff.pending(c, eid) else '展示版本'}")
        seen.add((eid, digest))
        cards.append(dict(item, url=f"experiments/{eid}/runs/{rid}/comparison.html"))
    if len({_alias(g["id"]) for g in cards}) != len(cards):
        raise ValueError("交互图路由重号")
    return sorted(cards, key=lambda g: order.index(g.get("experiment") or g["url"])
                  if (g.get("experiment") or g["url"]) in by_key else len(order))


def _chapters(c, ed):
    docs = []
    for path, prefix in CHAPTERS.items():
        mapping = {heading: (key, title, group) for key, (heading, title, group) in ed["chapters"].items()
                   if key.startswith(prefix)}
        lines = c.resolve(path).read_text().splitlines(keepends=True)
        indices = []
        for i, line in enumerate(lines):
            m = re.match(r"^(#{1,3}) +(.+?)\s*$", line)
            if not m:
                continue
            heading = m[2]
            if heading in mapping:
                indices.append((i, *mapping[heading]))
            elif len(m[1]) <= 2:
                indices.append((i, prefix + "0" + sha(heading.encode())[:10], heading, "新增章节"))
        for j, (start, key, title, group) in enumerate(indices):
            stop = indices[j+1][0] if j+1 < len(indices) else len(lines)
            docs.append(dict(id=key, title=title, group=group, path=path, markdown="".join(lines[start:stop])))
    return docs


def _documents(c, aliases, chapters, readme):
    docs = list(chapters)
    for key, doc in c.topics.items():
        docs.append(dict(id=aliases[key], group=_stage(doc), path=doc["path"],
                         title=doc["title"], markdown=doc["body"]))
    for key, doc in c.decisions.items():
        docs.append(dict(id=_alias(key.lower()), group="资料", path=doc["path"], title=doc["title"],
                         markdown=doc["body"], date=doc["date"], status=doc["status"]))
    for key, path in (("guide", "research/GUIDE.md"), ("library", README)):
        body = readme if path == README else c.resolve(path).read_text()
        docs.append(dict(id=key, path=path, title=body.splitlines()[0].lstrip("# "), group="资料", markdown=body))

    routes = {HOME: "#topics/turn", GALLERY: "#gallery/turn"}
    for doc in docs:
        source = doc["path"]
        tab = "params" if source in CHAPTERS else "notes" if doc["group"] == "资料" else "findings"
        route = f"#{tab}/{_alias(doc['id'])}"
        routes.setdefault(source, route)
        for title in re.findall(r"^#{1,6} +(.+)$", doc["markdown"], re.M):
            slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
            routes[source + "#" + slug] = route
    for doc in docs:
        path = doc.pop("path")
        doc["source"] = posixpath.relpath(path, "research")
        heading = r"#{1,3}" if path in CHAPTERS else "#"
        md = re.sub(rf"^\s*{heading} [^\n]*\n", "", doc.pop("markdown"))
        if path == README:
            md = md.replace(START, "").replace(END, "")
        tokens = MD.parse(md)
        for token in tokens:
            for sub in token.children or ():
                if sub.type not in ("link_open", "image"):
                    continue
                attr = "href" if sub.type == "link_open" else "src"
                parts = urlsplit(sub.attrGet(attr) or "")
                if parts.scheme or parts.netloc:
                    sub.attrSet(attr, "")
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(parts.path))) if parts.path else path
                c.resolve(target)
                chapter = target + "#" + unquote(parts.fragment).lower()
                link = routes.get(chapter) or routes.get(target) or quote(posixpath.relpath(target, "research"))
                sub.attrSet(attr, link)
        html = MD.renderer.render(tokens, MD.options, {})
        doc["html"] = html.replace("<table>", '<div class="tbl"><table>').replace("</table>", "</table></div>")
    if len({d["id"] for d in docs}) != len(docs):
        raise ValueError("离线文档路由重号")
    return docs


def _topics(c, ed, aliases, chapters, gallery):
    topics = []
    for key, alias in aliases.items():
        t = c.topics[key]
        info = handoff.handoff(c, key)
        item = ed["topics"].get(key, {})
        lead = item.get("notes", {}).get(c.digest(t["path"]), {})
        figures = [g["id"] for g in gallery if g.get("experiment") in t["experiments"]]
        pending = [row["run"] for row in info["pending"]]
        refs = item.get("refs", [])
        for _, url in refs:
            target = posixpath.normpath(posixpath.join("research", url))
            c.required.add(target)
            if not c.resolve(target).is_file() or urlsplit(url).scheme:
                raise ValueError(f"{key} 导读引用无效 {url}")
        topics.append(dict(id=alias, rid=key, stage=_stage(t), title=item.get("title", t["title"]),
                           question=item.get("question", t["title"]), summary=lead.get("summary", info["summary"]),
                           evidence=lead.get("evidence", " ".join(info["limitations"])), todo=lead.get("todo", info["next"]),
                           state=t["research_status"], review=info["states"]["decision_status"], repro=info["states"]["reproduction"],
                           effect=info["states"]["effect_validation"], updated=t["updated"], refs=refs, pending=pending,
                           gallery=list(dict.fromkeys(item.get("gallery", []) + figures)),
                           params=[k for k in item.get("params", []) if k in chapters],
                           experiments=t["experiments"], decisions=[d["id"] for d in info["decisions"]],
                           decision_groups=info["decision_groups"], decision_scopes=info["decision_scopes"],
                           handoff=handoff.render(info)))
    return topics + ed["history"]


def _review(c, topics):
    result = []
    related = {t["id"]: handoff.related(c, t["rid"]) for t in topics if t.get("rid")}
    for group in grouped(c.changes):
        subjects = group["subjects"]
        names = sorted({s.split("/")[0] for s in subjects})
        result.append(dict(subject="、".join(names), path=group["path"], versions=group,
                           detail=f"{group['kind']} · {group['role']} · {len(subjects)} 项",
                           action="按本次研究需要核对，历史版本差异不代表原件损坏。",
                           topics=[k for k, refs in related.items() if refs.intersection(subjects)]))
    for issue in c.issues:
        if issue["level"] != "review" or issue.get("role") == "packages" or issue["code"] in {
                "DEPENDENCIES_CHANGED", "VERSION_DRIFT", "REFERENCE_DRIFT",
                "BASE_UNAVAILABLE", "DECISION_CHANGED", "SOURCE_UNAVAILABLE", "PENDING_RUN"}:
            continue
        scope = set(issue["scope"])
        result.append(dict(subject=issue["subject"], detail=issue["message"], action=issue["action"], path=issue["path"],
                           topics=[k for k, refs in related.items() if scope & refs]))
    return sorted(result, key=lambda i: (i["subject"], i["detail"], i["path"]))


def render(c):
    ed = load_json(c.resolve("research/views/editorial.json"))
    aliases = {k: _alias(ed["topics"].get(k, {}).get("id", k)) for k in sorted(c.topics)}
    gallery = _gallery(c, ed)
    readme = _catalog(c, c.resolve(README).read_bytes().decode(), len(gallery))
    chapters = _chapters(c, ed)
    topics = _topics(c, ed, aliases, {d["id"] for d in chapters}, gallery)
    experiments = _experiments(c, aliases)
    turn = next((e for e in experiments if e["id"] == "E-S3-011-002" and e["runs"]), None)
    sample = rows(c.resolve("research/step3_confirmation/samples.csv").read_bytes())
    fields = ("pair", "pushes", "admitted", "included", "confirmed", "later", "none")
    data = dict(topics=topics, experiments=experiments, docs=_documents(c, aliases, chapters, readme),
                gallery=gallery, reviews=_review(c, topics), cases=adapters.turn_cases(c, turn) if turn else [],
                params=[[row[k] for k in fields] for row in sample])
    template = c.resolve("research/views/home.html").read_text()
    grid = c.resolve("research/views/gallery.html").read_text()
    digest = sha(pack([template, grid, data]))
    data["version"] = digest
    embedded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    cards = "".join(f'<a href="{escape(quote(posixpath.relpath(g["url"], "interactive")))}">'
                    f'<small>{escape(g["stage"])}</small><b>{escape(g["title"])} ↗</b>'
                    f'<span>{escape(g["desc"])}</span></a>' for g in gallery)
    files = {README: readme.encode(), HOME: template.replace("__ARCHIVE__", embedded).encode(),
             GALLERY: grid.replace("__COUNT__", str(len(gallery))).replace("__CARDS__", cards).encode()}
    hashes = {p: sha(block(readme).encode() if p == README else body) for p, body in files.items()}
    files[VERSION] = pack(dict(schema_version=1, input_digest=digest, outputs=hashes))
    return files
