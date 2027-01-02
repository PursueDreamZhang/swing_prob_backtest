"""读取一个工作区的研究声明，保留来源并隔离无法读取的单条记录。"""

import hashlib
from pathlib import Path

import yaml

from .formats import fields, hashes, header, load_json, validate_dataset

LEGACY = "E-S3-011-001"
BAD_RECORD = (OSError, ValueError, TypeError, RecursionError, yaml.YAMLError)


class Catalog:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.topics = {}
        self.decisions = {}
        self.datasets = {}
        self.experiments = {}
        self.runs = {}
        self.collisions = {}
        self.issues = []
        self.required = set()
        self.coverage = {}
        self.drift = {}
        self.changes = []
        self.reviews = []
        self.work = []
        self.usage = []
        self.decision_groups = {}
        self.decision_scopes = {}
        self.base_levels = {}
        self.states = {}
        self.base_commit = None
        self._digests = {}

    def issue(self, code, subject, path, message, action, *, level="error", scope=None, **extra):
        self.issues.append(dict(code=code, level=level, subject=subject, path=str(path),
                                message=message, action=action,
                                scope=sorted(set([subject] if scope is None else scope)), **extra))

    def resolve(self, name):
        """清单中的路径只允许仓库相对地址，逐段拒绝符号链接，包括失效链接。"""
        if not isinstance(name, (str, Path)) or not str(name) or "\0" in str(name):
            raise ValueError(f"无效路径 {name!r}")
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts or ".git" in rel.parts:
            raise ValueError(f"非项目路径 {name}")
        path = self.root
        for part in rel.parts:
            path /= part
            if path.is_symlink():
                raise ValueError(f"不跟随符号链接 {name}")
        return path

    def digest(self, name):
        if name not in self._digests:
            try:
                path = self.resolve(name)
                self._digests[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
            except (ValueError, OSError):
                self._digests[name] = None
        return self._digests[name]

    def invalid(self, owner, rel, exc):
        self.issue("INVALID_RECORD", owner, rel, str(exc), "检查编码、必填字段与文件格式。")

    def add(self, records, key, obj, rel, expected):
        if key in records:
            paths = self.collisions.setdefault(key, [records[key]["path"]])
            paths.append(rel)
            self.issue("DUPLICATE_ID", key, rel, "编号重复，无法唯一定位。", "保留不同研究的独立编号。",
                       sources=list(paths))
            return
        if not expected:
            self.issue("ID_PATH", key, rel, "声明的编号或阶段与存放位置不符。", "核对编号和目录。")
        records[key] = dict(obj, path=rel)


def _sources(c):
    for kind, pattern in (("topics", "topics/*/*.md"), ("decisions", "decisions/*.md"),
                          ("datasets", "datasets/DS-*"), ("experiments", "experiments/E-*")):
        records = getattr(c, kind)
        for path in sorted((c.root / "research").glob(pattern)):
            stem = path.name
            if kind in ("datasets", "experiments"):
                path /= kind[:-1] + ".json"
            rel = path.relative_to(c.root).as_posix()
            try:
                c.resolve(rel)
                if kind in ("topics", "decisions"):
                    topic = kind == "topics"
                    obj = header(path, topic)
                    key = obj["id"]
                    valid = path.stem.startswith(key + "-")
                    if topic:
                        step = str(obj["step"])
                        group = "exit" if step == "exit" else f"step-{step}"
                        prefix = "R-EXIT-" if step == "exit" else f"R-S{step}-"
                        valid = valid and path.parent.name == group and key.startswith(prefix)
                    else:
                        valid = valid and key.startswith("D-")
                elif kind == "datasets":
                    obj = load_json(path)
                    validate_dataset(obj)
                    key = obj["id"]
                    valid = key == stem
                else:
                    obj = load_json(path)
                    fields(obj, "experiment_id topic_id dataset_id question")
                    key = obj["experiment_id"]
                    valid = key == stem
                    obj.update(runs=[], sealed=key == stem == LEGACY, archive_files={})
                    if "selection" in obj or not obj["sealed"]:
                        fields(obj, "selection", dict)
                    if not obj["sealed"]:
                        fields(obj, "engine dataset_sha256")
                c.add(records, key, obj, rel, valid)
            except BAD_RECORD as exc:
                c.invalid(stem, rel, exc)
        if not records:
            c.issue("EMPTY_COLLECTION", kind, f"research/{kind}", "没有读到有效记录。", "核对资料和检出范围。")


def _runs(c, eid, spec):
    directory = Path(spec["path"]).parent
    archive = directory / "archive.json"
    try:
        file = c.resolve(archive)
        if spec["sealed"]:
            spec["archive_files"] = hashes(load_json(file), "archive")
        elif file.exists():
            c.issue("UNEXPECTED_ARCHIVE", eid, archive, "现行实验出现额外封存清单。", "按现行格式核对。")
        runs = c.resolve(directory / "runs")
    except BAD_RECORD as exc:
        c.invalid(eid, archive if "archive" in str(exc) else directory, exc)
        return
    for run in sorted(runs.glob("RUN-*")):
        rid = run.name
        rel = (directory / "runs" / rid / "result.json").as_posix()
        try:
            row = load_json(c.resolve(rel))
            fields(row, "id experiment dataset")
            fields(row, "versions summary outputs", dict)
            if (row["id"], row["experiment"], row["dataset"]) != (rid, eid, spec["dataset_id"]):
                raise ValueError("运行号、实验号或数据集与目录和定义不符")
            hashes(row["outputs"], "outputs")
            if not spec["sealed"]:
                fields(row, "environment", dict)
                fields(row, "dataset_sha256")
                if not all(isinstance(group, dict) for group in row["versions"].values()):
                    raise ValueError("versions 必须按用途分组")
            c.runs[eid, rid] = row
            spec["runs"].append(rid)
        except BAD_RECORD as exc:
            c.invalid(eid, rel, exc)


def scan(root):
    c = Catalog(root)
    _sources(c)
    for eid, spec in c.experiments.items():
        _runs(c, eid, spec)
    return c


def records(c, folder, validate, *, by_topic=True):
    """补充记录逐份校验，保留记录路径，与引用的证据路径分开。"""
    pattern = "*/*.json" if by_topic else "*.json"
    for file in sorted((c.root / "research" / folder).glob(pattern)):
        rel = file.relative_to(c.root).as_posix()
        owner = file.parent.name if by_topic else file.stem
        c.required.add(rel)
        try:
            row = load_json(c.resolve(rel))
            if by_topic:
                if owner not in c.topics or row.get("topic_id", owner) != owner:
                    raise ValueError("专题不存在或与目录不一致")
                row["topic_id"] = owner
            row["record"] = rel
            validate(c, row)
        except BAD_RECORD as exc:
            c.invalid(owner, rel, exc)
            continue
        yield row
