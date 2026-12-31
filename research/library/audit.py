"""Validate stored experiments without importing or executing an analysis engine."""

import re
import zipfile
import zlib
from pathlib import PurePosixPath

from research import manage
from research.core import sha

from . import baseline
from .scan import LEGACY

DETAILS = {
    "step3_confirmation": {"primary.csv", "timeline.csv", "retests.csv"},
    "step3_cases": {"first.csv", "board.csv", "members.csv", "duels.csv", "fills.csv"},
    "breakeven": {"trades.csv"},
}
BAD_RECORD = (ValueError, KeyError, TypeError, AttributeError, OSError, zipfile.BadZipFile)


def _snapshot(c, path, saved, sealed=False):
    """Read the actual saved members in memory. Historical CSV inputs live separately."""
    with zipfile.ZipFile(c.resolve(path)) as archive:
        names = archive.namelist()
        expected = {p: h for p, h in saved.items() if h and not p.endswith(".csv")}
        if len(names) != len(set(names)) or (not sealed and set(names) != set(expected)):
            raise ValueError("快照文件清单不符")
        for name, digest in expected.items():
            if sealed and name not in names and name.endswith("/dataset.json"):
                # First edition kept the dataset manifest alongside its CSVs.
                actual = c.digest(name)
            else:
                actual = sha(archive.read(name))
            if actual != digest:
                raise ValueError(f"源码版本不符 {name}")


def _versions(c, subject, spec, record, path, required):
    versions = record["versions"]
    if spec["sealed"]:
        return {"research/" + k: v for k, v in versions.items()}
    if not {"definition", "dataset", "calculation"} <= versions.keys():
        raise ValueError("运行依赖分组不完整")
    saved = {}
    for entries in versions.values():
        for name, digest in entries.items():
            c.resolve(name)
            if (digest is not None and not re.fullmatch("[a-f0-9]{64}", digest)) or (
                name in saved and saved[name] != digest
            ):
                raise ValueError(f"运行依赖版本不符 {name}")
            saved[name] = digest
            required.add(name)
            if name.endswith(".csv") and digest and c.digest(name) != digest:
                c.issue("CSV_SOURCE_CHANGED", subject, name, "源码快照不含该版本的 CSV",
                        "按记录指纹查找原提交或独立副本，当前路径不可用于同版恢复",
                        level="review", expected=digest, actual=c.digest(name))
    ds = spec["dataset_id"]
    meta = c.datasets[ds]
    if record["dataset_sha256"] != spec["dataset_sha256"] or versions["dataset"] != {
        meta["path"]: spec["dataset_sha256"], **meta["files"]
    } or versions["definition"].get(spec["path"]) != c.digest(spec["path"]):
        raise ValueError("运行与实验或数据定义不一致")
    if spec.get("engine") in DETAILS:
        current = manage.dependencies(spec, meta)
        for role in sorted(versions.keys() | current.keys()):
            old, new = set(versions.get(role, {})), set(current.get(role, []))
            if old != new:
                c.issue("DEPENDENCIES_CHANGED", subject, path, f"{role} 依赖清单变化",
                        "核对新增、移除或变更用途的文件", level="review",
                        added=sorted(new - old), removed=sorted(old - new))
    return saved


def _run(c, spec, rid, required):
    eid = spec["experiment_id"]
    key = f"{eid}/{rid}"
    prefix = f"research/experiments/{eid}"
    rel = f"{prefix}/runs/{rid}"
    directory = c.resolve(rel)
    record = c.runs[eid, rid]
    if (record["experiment"], record["id"], record["dataset"]) != (eid, rid, spec["dataset_id"]):
        raise ValueError("运行编号或实验、样本归属不符")
    valid = True

    def fail(code, name, msg):
        nonlocal valid
        valid = False
        c.issue(code, key, name, msg, "从可信副本核对本次运行及关联证据", scope=[eid, key])

    reference = record["comparison"]
    if reference is not None and (not isinstance(reference, str) or reference >= rid or
                                  (eid, reference) not in c.runs):
        fail("RUN_COMPARISON", rel + "/result.json", "比较基准必须是本实验的较早运行")
    sealed = spec["sealed"]
    mandatory = {"comparison.html"}
    if sealed:
        mandatory |= DETAILS["step3_confirmation"]
    else:
        mandatory |= DETAILS.get(spec.get("engine"), set()) | {"source.zip"}
    outputs = record["outputs"]
    if not mandatory <= outputs.keys():
        fail("RUN_REQUIRED", rel + "/result.json", f"未登记必需产物 {sorted(mandatory - outputs.keys())}")
    listed = {"result.json"}
    if not sealed:
        listed.add("result.sha256")
        if c.resolve(rel + "/result.sha256").read_text().strip() != c.digest(rel + "/result.json"):
            fail("RUN_CHECKSUM", rel + "/result.sha256", "运行记录指纹不符")
    evidence = record["evidence_run"] if sealed else rid
    if sealed and (evidence != (reference or rid) or (eid, evidence) not in c.runs or
                   c.runs[eid, evidence]["outputs"] != outputs):
        raise ValueError("封存记录复用的首跑证据不符")
    for name, digest in outputs.items():
        if PurePosixPath(name).name != name or name in ("result.json", "result.sha256"):
            raise ValueError(f"运行输出路径不合法 {name}")
        if evidence == rid:
            listed.add(name)
        file = f"{prefix}/runs/{evidence}/{name}"
        if not digest or c.digest(file) != digest:
            fail("RUN_OUTPUT", file, "运行明细或产物缺失、损坏")
    required.update(f"{rel}/{name}" for name in listed)
    for entry in sorted(directory.iterdir()):
        if entry.name not in listed:
            fail("RUN_EXTRA", f"{rel}/{entry.name}", "运行目录存在未登记产物")
    saved = _versions(c, key, spec, record, rel + "/result.json", required)
    snapshot = (prefix if sealed else rel) + "/source.zip"
    try:
        _snapshot(c, snapshot, saved, sealed)
    except (*BAD_RECORD, RuntimeError, EOFError, zlib.error) as error:
        fail("SNAPSHOT_MISMATCH", snapshot, f"源码快照与实际依赖不一致 · {error}")
    return valid


def _definition(c, eid, spec, required):
    prefix = f"research/experiments/{eid}"
    archive = prefix + "/archive.json"
    present = c.resolve(archive).exists()
    if present != (eid == LEGACY) or spec["sealed"] != present:
        c.issue("INVALID_SEAL", eid, archive, "实验封存身份不符", "不能通过新增或移除封存清单改变检查方式")
        return False
    if present:
        files = spec["archive_files"]
        if not files or spec["path"] not in files or prefix + "/source.zip" not in files:
            raise ValueError("首版封存清单不完整")
        required.update(files)
        required.add(archive)
        for name in files:
            c.resolve(name)
        return True
    meta = c.datasets[spec["dataset_id"]]
    if (spec["selection"] != meta["selection"] or spec.keys() & meta["selection"].keys()
            or spec["dataset_sha256"] != c.digest(meta["path"])):
        c.issue("SELECTION_MISMATCH", eid, spec["path"], "选样条件或冻结数据定义指纹不符",
                "重新选样并登记新版本，不能沿用旧切片")
    if spec.get("engine") not in DETAILS:
        c.issue("ENGINE_UNKNOWN", eid, spec["path"], "未登记的实验引擎，计算能力未验证",
                "可以查看已有记录，确认适配器后再复算", level="review")
    return True


def _experiment(c, eid, spec, required):
    directory = c.resolve(spec["path"]).parent
    valid = _definition(c, eid, spec, required)
    run_dir = c.resolve(f"research/experiments/{eid}/runs")
    physical = {p.name for p in run_dir.glob("RUN-*")}
    if not physical:
        c.issue("NO_RUNS", eid, spec["path"], "尚无归档运行", "不作为已验证实验", level="review")
        return
    for rid in sorted(physical):
        path = f"research/experiments/{eid}/runs/{rid}"
        try:
            c.resolve(path + "/result.json")
            passed = _run(c, spec, rid, required)
        except BAD_RECORD as error:
            passed = False
            c.issue("RUN_INVALID", f"{eid}/{rid}", path, f"运行不完整或无效 · {error}",
                    "核对运行定义、数据来源及输出清单", scope=[eid, f"{eid}/{rid}"])
        valid = valid and passed
        c.coverage["runs"]["checked"] += 1
        if not passed:
            c.coverage["runs"]["failed"] += 1
    # Only call the original helpers after every raw path has passed confinement checks.
    if valid and c.root == manage.ROOT:
        manage.check(directory)
        status = manage.status(directory)
        if not spec["sealed"]:
            c.drift[eid] = status
            for rid, groups in status.items():
                for role, changed in groups.items():
                    c.issue("VERSION_DRIFT", f"{eid}/{rid}", f"{spec['path'].rsplit('/', 1)[0]}/runs/{rid}/result.json",
                            f"{role} 与归档版本有差异", "按影响范围复核，保留历史运行",
                            level="review", scope=[eid, f"{eid}/{rid}"], role=role, changed=changed)


def audit(c, base="HEAD"):
    """Check experiments independently so a broken run cannot hide other failures."""
    required = {doc["path"] for group in (c.topics, c.decisions, c.experiments, c.datasets)
                for doc in group.values()}
    for doc in c.datasets.values():
        for name in doc.get("files", {}):
            required.add(name if "/" in name else str(PurePosixPath(doc["path"]).with_name(name)))
    c.coverage["runs"] = {"checked": 0, "failed": 0, "skipped": 0}
    for eid, spec in c.experiments.items():
        try:
            _experiment(c, eid, spec, required)
        except BAD_RECORD as error:
            c.coverage["runs"]["failed"] += 1
            c.issue("ARCHIVE_INVALID", eid, spec["path"], f"实验核验未通过 · {error}",
                    "核对定义、封存清单与比较关系")
    baseline.compare(c, base, required)
