"""从专题、实验与逐次结果形成交接。不读取首页，也不执行分析模块。"""

import csv
import re
from datetime import date
from pathlib import PurePosixPath

from .adapters import describe

STATES = ("research_status", "decision_status", "implementation_status", "reproduction", "effect_validation")
UNKNOWN = "未记录"


def _terms(text):
    text = re.sub("继续研究|继续|研究|问题|的", " ", text)
    return set(re.findall(r"(?=([一-鿿]{2}))", text))


def _rank(c, query):
    text = query.strip()
    if text.upper() in c.topics:
        return text.upper(), [text.upper()]
    for attr in ("title", "aliases"):
        exact = [k for k, t in c.topics.items()
                 if text in ([t["title"]] if attr == "title" else t.get("aliases", []))]
        if exact:
            return exact[0] if len(exact) == 1 else None, exact
    steps = set(re.findall(r"step\s*(\d+|exit)", text.lower()))
    ids = set(re.findall(r"R-(?:S\d+|EXIT)-\d+", text.upper()))
    keys = [k for k, t in c.topics.items() if not steps or str(t["step"]) in steps]
    if len(steps) > 1:
        return None, keys
    if ids:
        matched = sorted(ids.intersection(keys))
        return matched[0] if len(ids) == len(matched) == 1 else None, matched
    words = _terms(text)
    if not words:
        return None, keys if steps else []
    scores = {}
    for k in keys:
        questions = " ".join(x["question"] for x in c.experiments.values() if x["topic_id"] == k)
        score = 2 * len(words & _terms(c.topics[k]["title"])) + len(words & _terms(questions))
        if score:
            scores[k] = score
    ranking = sorted(scores, key=lambda k: (-scores[k], k))
    if not ranking or scores[ranking[0]] < 4:
        return None, ranking
    if len(ranking) > 1 and scores[ranking[0]] - scores[ranking[1]] < 2:
        return None, ranking
    return ranking[0], ranking


def _plain(text):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).replace("**", "").removeprefix("- ").strip()


def _notes(topic):
    body = topic["body"]
    block = re.search(r"^## 当前交接\s*$([\s\S]*?)(?=^## |\Z)", body, re.M)
    if block:
        pairs = re.findall(r"^[-*] +([^：:\n]+)[：:](.*)$", block[1], re.M)
        fields = {name: _plain(value) for name, value in pairs}
        return {
            "summary": fields.get("已完成", UNKNOWN),
            "limitations": [fields.get("反例与限制", UNKNOWN)],
            "next": fields.get("下一步", UNKNOWN),
            "done_when": fields.get("完成条件", UNKNOWN),
            "basis": fields.get("依据", UNKNOWN),
        }
    lines = body.splitlines()
    lead = next((x for x in lines if x and not x.startswith(("#", "[", "|", "`"))), UNKNOWN)
    lead = re.sub(r"(?:\[[^\]]+\]\([^)]+\)\s*[· ]*\s*)+$", "", lead)
    task = next((x for x in reversed(lines)
                 if "**未完成。**" in x or "**待验证。**" in x or "下一步" in x), UNKNOWN)
    examples = [_plain(x) for x in lines
                if x.startswith(("**反例", "- **等有", "- **边界例子"))]
    if not examples:
        section = re.search(r"^## 反例[^\n]*\n+([^\n]+)", body, re.M)
        if section:
            examples.append(_plain(section[1]))
    return {
        "summary": topic.get("summary") or _plain(lead),
        "limitations": examples or [UNKNOWN],
        "next": re.sub(r"^(?:未完成|待验证)。\s*", "", _plain(task)),
    }


def _tables(c, key):
    for ds in c.datasets.values():
        for name, spec in ds.get("tables", {}).items():
            if isinstance(spec, dict) and isinstance(spec.get("topics"), list) and key in spec["topics"]:
                yield {"dataset": ds["id"], "name": name,
                       "path": str(PurePosixPath(ds["path"]).parent / name)}


def _experiment_ids(c, topic_id):
    """专题引用和实验声明取并集，避免漏改目录时丢失实验。"""
    return list(dict.fromkeys([
        *c.topics[topic_id]["experiments"],
        *(eid for eid, spec in c.experiments.items() if spec["topic_id"] == topic_id),
    ]))


def related(c, topic_id) -> set[str]:
    """只选择本题的证据，避免把共享同一资料的所有下游专题都判为阻塞。"""
    if topic_id not in c.topics:
        return set()
    t = c.topics[topic_id]
    experiments = _experiment_ids(c, topic_id)
    keys = {topic_id, t["path"], *experiments}
    keys.update(k for k, d in c.decisions.items() if topic_id in d["topics"])
    for group in t["depends_on"].values():
        keys.update(group)
    for eid in experiments:
        if eid in c.experiments:
            exp = c.experiments[eid]
            keys.update((exp["path"], exp["dataset_id"]))
            keys.update(f"{eid}/{rid}" for rid in exp["runs"])
    for doc in [*c.decisions.values(), *c.datasets.values()]:
        if doc["id"] in keys:
            keys.add(doc["path"])
    keys.update(table["path"] for table in _tables(c, topic_id))
    return keys


def _evidence(c, exp):
    eid = exp["experiment_id"]
    for rid in exp["runs"]:
        run = c.runs[eid, rid]
        base = str(PurePosixPath(exp["path"]).parent / "runs" / rid)
        record = {"experiment": eid, "id": rid, "path": f"{base}/result.json",
                  "comparison": run.get("comparison"), "evidence_run": run.get("evidence_run")}
        broken = any(i["level"] == "error" and (
            i["path"].startswith(base + "/") or i["subject"] == f"{eid}/{rid}" or
            i["path"] == exp["path"] and i["code"] != "EXPERIMENT_OWNER"
        ) for i in c.issues)
        if broken:
            record["metrics"] = ["该次运行核验未通过，暂不引用数值。"]
        elif not run.get("comparison") and not exp["sealed"]:
            try:
                record["metrics"] = describe(c, exp, run, base)
            except (KeyError, ValueError, TypeError, OSError, csv.Error):
                record["metrics"] = ["明细或汇总不足，需核对原运行。"]
            record["links"] = {name: f"{base}/{name}" for name in run["outputs"]
                               if name in ("comparison.html", "timeline.csv")}
        yield record


def _sample(exp):
    data = exp.get("selection", exp)
    sample = {"experiment": exp["experiment_id"], "usage": exp.get("usage", UNKNOWN)}
    for key in ("history_start", "start", "last_signal", "last_observation", "first", "last"):
        if key in data:
            try:
                sample[key] = date.fromisoformat(str(data[key])).isoformat()
            except ValueError:
                sample[key] = UNKNOWN
    return sample


def _topic_header(topic):
    return {k: topic[k] for k in ("id", "title", "path", "step", "updated")}


def handoff(c, query: str) -> dict:
    key, candidates = _rank(c, query)
    if not key or key in c.collisions:
        return {"matched": False, "query": query,
                "candidates": [_topic_header(c.topics[k]) for k in candidates]}
    t = c.topics[key]
    experiments = _experiment_ids(c, key)
    scope_keys = related(c, key)
    result = {
        "matched": True, "topic": _topic_header(t), "states": {k: t[k] for k in STATES},
        "decision_groups": c.decision_groups.get(key, {}),
        "reviews": [r for r in c.reviews if r["topic_id"] == key or r["subject"] in scope_keys],
        "work": [r for r in c.work if r["topic_id"] == key],
        "usage": [r for r in c.usage if r.get("experiment_id") in experiments
                  or r.get("dataset_id") in scope_keys],
        "changes": [r for r in c.changes if r["subject"] in scope_keys],
        "decisions": [], "experiments": [], "evidence": [], "sample_usage": [],
        "tables": list(_tables(c, key)), "theory": t["depends_on"]["theory"], "candidates": [],
        "related": [_topic_header(other) for tid, other in c.topics.items()
                    if tid != key and set(experiments).intersection(other["experiments"])],
        **_notes(t),
    }
    codes = {x["code"] for x in c.issues if x["subject"] == key}
    if "REPRODUCTION_UNVERIFIED" in codes:
        result["states"]["reproduction"] = "独立复现待核实"
    if codes & {"UNSUPPORTED_ADOPTION", "DECISION_STATE"}:
        result["states"]["decision_status"] = "采纳依据待核实"
    if result["decision_groups"].get("conflicts"):
        result["states"]["decision_status"] = "决定冲突待核对"
    for did in dict.fromkeys([*t["depends_on"]["decision"],
                             *(did for did, d in c.decisions.items() if key in d["topics"])]):
        d = c.decisions.get(did)
        if not d or did in c.collisions:
            result["decisions"].append({"id": did, "status": "未能唯一定位"})
            continue
        scope = next((_plain(x).removeprefix("适用范围。").strip() for x in d["body"].splitlines()
                      if x.startswith("**适用范围。**")), UNKNOWN)
        result["decisions"].append({"id": did, "title": d["title"], "status": d["status"],
                                    "scope": scope, "path": d["path"], "decision_type": d.get("decision_type"),
                                    "applies_to": d.get("applies_to", []), "supersedes": d.get("supersedes", []),
                                    "effective_refs": d.get("effective_refs", [])})
    for eid in experiments:
        e = c.experiments.get(eid)
        if not e or eid in c.collisions:
            result["experiments"].append({"id": eid, "status": "未能唯一定位"})
            continue
        ds = c.datasets.get(e["dataset_id"], {})
        result["experiments"].append({
            "id": eid, "path": e["path"], "question": e["question"], "owner": e["topic_id"],
            "dataset": e["dataset_id"], "dataset_path": ds.get("path"), "sealed": e["sealed"],
            "variants": e.get("variants", {}), "engine": e.get("engine"),
        })
        result["sample_usage"].append(_sample(e))
        result["evidence"].extend(_evidence(c, e))
    return result


def _describe_sample(sample):
    if "start" in sample and "last_signal" in sample:
        return (f"预热起点 {sample.get('history_start', UNKNOWN)}，信号 {sample['start']} 至 "
                f"{sample['last_signal']}，观察至 {sample.get('last_observation', UNKNOWN)}。")
    if "first" in sample and "last" in sample:
        return f"入场区间 {sample['first']} 至 {sample['last']}。"
    return ""


def _experiments(result):
    samples = {item["experiment"]: item for item in result["sample_usage"]}
    for e in result["experiments"]:
        eid = e["id"]
        if not e.get("path"):
            yield f"### {eid}　{e['status']}"
            continue
        role = "本专题" if e["owner"] == result["topic"]["id"] else f"引用自 {e['owner']}"
        ds = f"[{e['dataset']}]({e['dataset_path']})" if e["dataset_path"] else e["dataset"] + " 缺失"
        yield f"### [{eid}]({e['path']})　{role} · {ds}\n"
        if e["sealed"]:
            yield "首版已封存，仅供追溯。"
        yield e["question"]
        sample = samples[eid]
        yield _describe_sample(sample) + str(sample["usage"])
        if not e["sealed"] and isinstance(e["variants"], dict):
            yield from (f"- {name}　{value}" for name, value in e["variants"].items())
        yield ""
        for row in result["evidence"]:
            if row["experiment"] != eid:
                continue
            yield from row.get("metrics", [])
            label = "复算" if row["comparison"] else "首跑"
            links = [f"[{label} {row['id']}]({row['path']})"]
            for name, path in row.get("links", {}).items():
                links.append(f"[{name}]({path})")
            if row["evidence_run"] and row["evidence_run"] != row["id"]:
                links.append(f"复用 {row['evidence_run']} 证据")
            yield "- " + " · ".join(links)
        yield ""


def render(result) -> str:
    if not result["matched"]:
        return "\n".join(["未唯一定位，以下为候选专题。" if result["candidates"] else "未找到匹配专题。"]
                         + [f"- [{t['id']}]({t['path']})　{t['title']}" for t in result["candidates"]])
    t = result["topic"]
    lines = [
        f"# [{t['id']}]({t['path']})　{t['title']}", "",
        " / ".join(result["states"][k] for k in STATES) + f"　·　{t['updated']} 更新", "",
        str(result["summary"]), "", f"**下一步**　{result['next']}", "",
        *(f"**{label}**　{result[k]}" for label, k in (("完成条件", "done_when"), ("依据", "basis")) if k in result),
        "## 反例与限制", "", *("- " + x for x in result["limitations"]), "", "## 相关决定与适用范围", "",
    ]
    labels = {"active": "本题生效", "superseded": "已被替代", "conflicts": "范围冲突",
              "schedule": "仅验证安排", "pending": "待同步", "references": "关联参考"}
    kinds = {did: labels[group] for group, ids in result["decision_groups"].items() for did in ids}
    for d in result["decisions"]:
        label = f"[{d['id']}]({d['path']})" if d.get("path") else d["id"]
        note = kinds.get(d["id"], d["status"]) if d["status"] == "已生效" else d["status"]
        lines.append(f"- {label}　{note}。{d.get('scope', '')}")
    if not result["decisions"]:
        lines.append("本题未登记决定依赖。")
    lines += ["", " · ".join(f"[{PurePosixPath(p).name}]({p})" for p in result["theory"])]
    if result["work"]:
        lines += ["", "## 协作交接", ""]
        for r in result["work"]:
            status = f"已由 {r['resolved_by']} 合并" if r.get("resolved_by") else r["status"]
            todo = "" if r.get("resolved_by") else r.get("next") or ""
            lines.append(f"- [{r['owner']}]({r['record']}) · {status} · {r['goal']}　"
                         f"[上次依据]({r['last_handoff']})　{'、'.join(r['experiments'])}　{todo}")
    if result["reviews"]:
        lines += ["", "## 版本复核", ""]
        for r in result["reviews"]:
            if r.get("kind") == "reproduction":
                lines.append(f"- [{r['subject']}]({r['record']}) · 独立复现 · {r['executor']} · "
                             f"{r['baseline_run']} → {r['reproduction_run']}。{r['limitations']}")
                continue
            label = "已处理" if r.get("resolved") else "已闭合" if r["closed"] else "未闭合" if r["valid"] else "证据失效"
            lines.append(f"- [{r['subject']}]({r['record']}) · {r['role']} · {r['path']}　"
                         f"{r['before_digest'][:10]} → {r['after_digest'][:10]}　"
                         f"{r['reviewer']} · {r['method']} · {r['outcome']} · {label}。{r['limitations']}")
        for change in result["changes"]:
            if change["reviews"] and change.get("status"):
                lines.append(f"- {change['path']} · {change['status']}")
    if result["experiments"]:
        lines += ["", "## 既有实验和运行", "", *_experiments(result)]
    if {e.get("engine") for e in result["experiments"]} >= {"step3_cases", "step3_confirmation"}:
        lines += ["3/3 与跨组样本存在重叠。这里的 A/B/C 表示转向处理顺序，出场试点的同名字母表示微观入场方案。"]
    if result["usage"]:
        lines += ["", "## 样本用途与核对", ""]
        for r in result["usage"]:
            parts = [f"[{r['dataset_id']}]({r['record']})", r["purpose"], r["eligibility"]]
            if r.get("distinct_keys") is not None:
                parts.append(f"去重推动 {r['distinct_keys']} 段")
            if r.get("distinct_fills") is not None:
                parts.append(f"去重成交 {r['distinct_fills']} 笔")
            if r.get("calibration"):
                parts.append(r["calibration"])
            for hit in r.get("matches", []):
                parts.append(f"[命中 {hit['count']} 项]({hit['path']})")
            lines.append("- " + " · ".join(parts))
    if result["tables"]:
        lines += ["", "## 补录资料", ""]
        lines.extend(f"- [{row['dataset']} / {row['name']}]({row['path']})" for row in result["tables"])
    if result["related"]:
        lines += ["", "共用实验的专题　" + " · ".join(f"[{t['id']}]({t['path']})" for t in result["related"])]
    return "\n".join(lines)
