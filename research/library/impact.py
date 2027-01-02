"""从现有声明反查直接用途及可追到专题的短链，不把父集全部文件传播给子集。"""

from collections import defaultdict, deque
from pathlib import PurePosixPath

from research import manage
from research.engines import ENGINES

ACTIONS = {
    "sealed.archive": "核对封存清单。原件不能覆盖，差异在副本排查。",
    "dataset.files": "核对冻结输入与版本，修正选样需另建数据集。",
    "dataset.reference": "复查补录当时的参考版本，保留原表。",
    "dataset.parent": "核对来源版本，分别确认实际复用的文件。",
    "table.topics": "核对此表登记的明细范围。",
    "experiment.owner": "查阅主专题，区分其他专题的引用。",
    "experiment.dataset": "核对选样、切片和数据定义指纹。",
    "experiment.run": "核对运行清单和复算引用。",
    "run.comparison": "核对同一实验的复算基准。",
    "run.output": "核对历史输出和原始校验记录。",
    "run.definition": "核对实验口径和归档定义。",
    "run.dataset": "核对冻结输入，输入缺失时暂停该版复算。",
    "run.calculation": "对照当前计算版本和冻结复算结果。",
    "run.presentation": "核对展示与交互，不据此认定数值发生变化。",
    "run.rebuild": "核对上游重建条件和来源版本。",
    "run.tests": "核对测试覆盖，检查回归验证。",
    "run.environment": "核对依赖环境。",
    "run.reference": "检查交叉参考能否复用。",
    "topic.theory": "复读理论依据和相关章节。",
    "topic.calculation": "核对专题使用该证据的范围。",
    "topic.decision": "核对决定适用范围，不推断本题已获采纳。",
    "decision.supersedes": "核对生效范围、替代链和冲突记录。",
    "decision.effective_refs": "核对决定所指向的规则原文。",
    "review.evidence": "核对复核证据与原结论能否继续使用。",
    "usage.evidence": "核对样本用途和事前证据。",
    "work.experiment": "检查并行工作及最后交接位置。",
    "decision.topics": "核对决定原文及其生效位置。",
    "topic.experiment": "区分主实验及其他专题的引用。",
}


def _edge(owner, source, role, path, field, digest=None):
    edge = {"from": owner, "to": source, "role": role, "source_path": path, "field": field}
    if digest:
        edge["sha256"] = digest
    return edge


def _edges(c):
    for key, topic in c.topics.items():
        for role, refs in topic["depends_on"].items():
            for ref in refs:
                yield _edge(key, ref, "topic." + role, topic["path"], "depends_on." + role)
        for eid in topic["experiments"]:
            yield _edge(key, eid, "topic.experiment", topic["path"], "experiments")
    for key, decision in c.decisions.items():
        for old in decision.get("supersedes", []):
            yield _edge(key, old, "decision.supersedes", decision["path"], "supersedes")
        for ref in decision.get("effective_refs", []):
            yield _edge(key, ref.partition("#")[0], "decision.effective_refs", decision["path"], "effective_refs")
        for tid in decision["topics"]:
            yield _edge(tid, key, "decision.topics", decision["path"], "topics")
    for row in c.reviews:
        for path, digest in row["evidence_refs"].items():
            yield _edge(row["topic_id"], path, "review.evidence", row["record"], "evidence_refs", digest)
    for row in c.work:
        for eid in row["experiments"]:
            yield _edge(row["topic_id"], eid, "work.experiment", row["record"], "experiments")
    for row in c.usage:
        for path, digest in (row.get("evidence_refs") or {}).items():
            owner = row.get("experiment_id") or row["dataset_id"]
            yield _edge(owner, path, "usage.evidence", row["record"], "evidence_refs", digest)
    for key, ds in c.datasets.items():
        path = ds["path"]
        if isinstance(ds.get("parent"), str):
            yield _edge(key, ds["parent"], "dataset.parent", path, "parent")
        for name, digest in ds.get("reference_at_archive", {}).items():
            yield _edge(key, name, "dataset.reference", path, "reference_at_archive", digest)
        for name, digest in ds["files"].items():
            ref = name if "/" in name else str(PurePosixPath(path).parent / name)
            yield _edge(key, ref, "dataset.files", path, "files", digest)
            table = PurePosixPath(name).name
            spec = ds.get("tables", {}).get(table, {})
            if not isinstance(spec, dict):
                continue
            for tid in spec.get("topics") or []:
                yield _edge(tid, ref, "table.topics", path, f"tables.{table}.topics")
    for eid, exp in c.experiments.items():
        path = exp["path"]
        yield _edge(eid, exp["topic_id"], "experiment.owner", path, "topic_id")
        yield _edge(eid, exp["dataset_id"], "experiment.dataset", path, "dataset_id")
        if exp.get("engine") in ENGINES and exp["dataset_id"] in c.datasets and not exp["sealed"]:
            for role, names in manage.dependencies(exp, c.datasets[exp["dataset_id"]]).items():
                for name in names:
                    yield _edge(eid, name, "current." + role, "research/manage.py", "dependencies." + role)
        if exp["sealed"]:
            archive = str(PurePosixPath(path).with_name("archive.json"))
            for name, digest in exp["archive_files"].items():
                yield _edge(eid, name, "sealed.archive", archive, name, digest)
    for (eid, rid), run in c.runs.items():
        key = f"{eid}/{rid}"
        base = f"research/experiments/{eid}/runs/{rid}"
        path = f"{base}/result.json"
        yield _edge(eid, key, "experiment.run", path, "experiment")
        if isinstance(run.get("usage"), dict) and isinstance(run["usage"].get("path"), str):
            yield _edge(key, run["usage"]["path"], "run.usage", path, "usage.path", run["usage"].get("sha256"))
        if run.get("comparison"):
            yield _edge(key, f"{eid}/{run['comparison']}", "run.comparison", path, "comparison")
        stored = run.get("evidence_run") or rid
        for name, digest in run.get("outputs", {}).items():
            ref = f"research/experiments/{eid}/runs/{stored}/{name}"
            yield _edge(key, ref, "run.output", path, "outputs", digest)
        for group, files in run.get("versions", {}).items():
            # 首版是相对于 research 的扁平版本记录，正式证据由 archive.json 单独保护。
            if isinstance(files, dict):
                for name, digest in files.items():
                    yield _edge(key, name, "run." + group, path, "versions." + group, digest)


def _groups(paths, direct):
    by_role = defaultdict(set)
    for row in paths:
        if (len(row["edges"]) == 1) == direct:
            edge = row["edges"][-1]
            by_role[edge["role"]].add(edge["from"])
    return {role: sorted(ids) for role, ids in sorted(by_role.items())}


def impact(c, query: str) -> dict:
    target = query.strip().removeprefix("./")
    objects = {key: doc["path"] for group in (c.topics, c.decisions, c.experiments, c.datasets)
               for key, doc in group.items()}
    for eid, rid in c.runs:
        objects[f"{eid}/{rid}"] = f"research/experiments/{eid}/runs/{rid}/result.json"
    if target.upper() in objects:
        target = target.upper()
    reverse = defaultdict(list)
    for edge in _edges(c):
        reverse[edge["to"]].append(edge)
    for key, path in objects.items():
        reverse[path].append(_edge(key, path, "record", path, "id"))

    if not target or target in c.collisions or (target not in objects and target not in reverse):
        return {"matched": False, "target": target, "candidates": c.collisions.get(target, []),
                "direct": {}, "indirect": {}, "paths": []}

    # 广度优先。同一对象按来源用途、实际版本与最近的数据集分别追踪。
    queue = deque([([target], [], None)])
    shortest = {}
    narrow = any(e["role"] == "table.topics" for e in reverse[target])
    while queue:
        nodes, chain, dataset = queue.popleft()
        for edge in reverse[nodes[-1]]:
            dependent, role = edge["from"], edge["role"]
            if dependent in nodes:
                continue
            if chain and role == "experiment.owner" and chain[-1]["role"] != "record":
                continue
            if chain and narrow and chain[0]["role"] == "dataset.files":
                continue
            first = chain[0] if chain else edge
            version = dependent if dependent in c.datasets else dataset
            key = (dependent, role, first["role"], first.get("sha256"), version)
            if key in shortest:
                shortest[key]["other_sources"] += 1
                continue
            edges, route = [*chain, edge], [*nodes, dependent]
            recompute = (first["role"] in {"run.dataset", "run.calculation"}
                         and bool(first.get("sha256")) and c.digest(target) != first["sha256"]
                         and all(e["role"] in {"experiment.run", "topic.experiment"}
                                 for e in edges[1:]))
            action = ACTIONS.get(first["role"], "核对原件、引用和适用范围。")
            if first["role"].startswith("current."):
                action = "当前定义引用，历史实际使用请查 run.*。"
            shortest[key] = dict(nodes=route, edges=edges, other_sources=0, recompute=recompute, action=action)
            queue.append((route, edges, version))
    paths = list(shortest.values())
    return {"matched": True, "target": target, "candidates": [], "direct": _groups(paths, True),
            "changes": [row for row in c.changes if row["path"] == target],
            "indirect": _groups(paths, False), "paths": paths}


def render(result) -> str:
    lines = [f"# 影响追踪　`{result['target']}`"]
    if not result["matched"]:
        return lines[0] + "\n\n未唯一定位，请核对编号或使用完整仓库相对路径。"
    for row in result["changes"]:
        if row["role"].startswith("dependency."):
            lines.append(f"- 相对 {row['subject']} {'新增' if row['before_digest'] is None else '移除'} {row['role']}")
    for name, label in (("direct", "直接引用"), ("indirect", "间接关联")):
        lines.extend(["", "## " + label, ""])
        for role, ids in result[name].items():
            lines.append(f"- `{role}`　" + "、".join(ids))
        if not result[name]:
            lines.append("无登记记录。")
    lines.extend(["", "## 来源和复核动作", ""])
    for row in result["paths"]:
        first = row["edges"][0]
        if len(row["edges"]) == 1:
            lines.append(f"- [{first['from']}]({first['source_path']}) · `{first['field']}`　{row['action']}")
        else:
            lines.append("- " + " → ".join(row["nodes"][1:]) + f"　{first['role']} · {row['action']}")
        if row["other_sources"]:
            lines[-1] += f"　另有 {row['other_sources']} 个来源"
        if row["recompute"]:
            lines[-1] += "　实际输入变动，核实版本后复算。"
    return "\n".join(lines)
