"""Compare a work tree with the inventory of a separately selected Git commit."""

import hashlib
import io
import re
import subprocess
from collections import defaultdict
from pathlib import PurePosixPath

from .formats import loads


def _git(root, *args, data=None):
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), *args],
        input=data, capture_output=True, check=True,
    ).stdout


def _blobs(root, tree, paths):
    """Read the precise Git bytes, without checkout or working-tree filters."""
    names = sorted(set(paths) & tree.keys())
    if not names:
        return
    data = b"".join(tree[name] + b"\n" for name in names)
    stream = io.BytesIO(_git(root, "cat-file", "--batch", data=data))
    for name in names:
        oid, kind, size = stream.readline().split()
        if kind != b"blob" or oid != tree[name]:
            raise ValueError("历史文件类型不符")
        raw = stream.read(int(size))
        if stream.read(1) != b"\n":
            raise ValueError("基准读取不完整")
        yield name, raw


def _inventory(c, tree):
    """Derive protected paths solely from historical manifests and directory entries."""
    owners = defaultdict(set)
    manifests, runs, topics = [], set(), []
    for name in tree:
        parts = PurePosixPath(name).parts
        if len(parts) < 3 or parts[0] != "research":
            continue
        if parts[1] == "experiments" and len(parts) >= 4:
            eid = parts[2]
            if parts[3] == "runs" and len(parts) >= 6:
                runs.add((eid, parts[4]))
                owners[name].add(eid)
            elif parts[3] in {"archive.json", "source.zip"}:
                owners[name].add(eid)
                if parts[3] == "archive.json":
                    manifests.append(name)
        elif parts[1] in {"reviews", "usage"} and name.endswith(".json"):
            owners[name].add(parts[2])
        elif parts[1] == "datasets" and name.endswith("/dataset.json"):
            manifests.append(name)
            owners[name].add(parts[2])
        elif parts[1] in {"topics", "decisions"} and name.endswith(".md"):
            topics.append(name)
        elif parts[1] == "interactive" and name.endswith(".html") and parts[-1] != "index.html":
            if c.digest(name) is None:
                c.issue("FIGURE_REMOVED", name, name, "独立图已丢失", "核对旧图的保留位置与引用")
    for eid, rid in sorted(runs):
        prefix = f"research/experiments/{eid}"
        owners[f"{prefix}/experiment.json"].add(eid)
        try:
            present = c.resolve(f"{prefix}/runs/{rid}").is_dir()
        except (OSError, ValueError):
            # A local symlink is not the baseline directory. Continue checking other runs.
            present = False
        if not present:
            c.issue("RUN_REMOVED", f"{eid}/{rid}", f"{prefix}/runs/{rid}",
                    "基准中的整次运行已丢失", "从可信副本恢复该运行目录", scope=[eid, f"{eid}/{rid}"])
    for eid in sorted({eid for eid, _ in runs}):
        if eid not in c.experiments:
            c.issue("EXPERIMENT_REMOVED", eid, f"research/experiments/{eid}",
                    "未找到已运行实验的定义", "核对基准中的实验和全部运行")
    for name, raw in _blobs(c.root, tree, manifests):
        owner = name.split("/")[2]
        doc = loads(raw)
        files = doc if name.endswith("/archive.json") else doc["files"]
        for path in files:
            if "/" not in path:
                path = str(PurePosixPath(name).with_name(path))
            table = doc.get("tables", {}).get(PurePosixPath(path).name, {})
            owners[path].update(table.get("topics") or [owner])
    for name, raw in _blobs(c.root, tree, topics):
        match = re.search(rb"""(?m)^id:\s*["']?([RD]-[A-Z0-9-]+)""", raw)
        if not match:
            continue
        key = match[1].decode()
        if key.startswith("R-"):
            level = re.search(rb"""(?m)^reproduction:\s*["']?(L[1-4])\b""", raw.partition(b"---")[2].partition(b"---")[0])
            if level:
                c.base_levels[key] = level[1].decode()
        current = (c.topics if key.startswith("R-") else c.decisions).get(key)
        if current is None:
            c.issue("RECORD_REMOVED", key, name, "历史专题或决定已丢失", "保留原编号和历史依据")
        elif key.startswith("D-") and c.digest(current["path"]) != hashlib.sha256(raw).hexdigest():
            c.issue("DECISION_CHANGED", key, current["path"], "用户决定正文或头部有变化",
                    "核对原意，改变决定应另存替代记录", level="review")
    return owners


def compare(c, base, required):
    """History is unknown when Git is unavailable. Local evidence still gets checked."""
    result = {"checked": 0, "failed": 0, "skipped": 0}
    c.coverage["history"] = result
    try:
        if not (c.root / ".git").exists():
            raise ValueError("项目没有 Git 基准")
        commit = _git(c.root, "rev-parse", "--verify", "--end-of-options",
                      f"{base}^{{commit}}").decode().strip()
        tree = {}
        for entry in _git(c.root, "ls-tree", "-r", "-z", commit).split(b"\0"):
            if entry:
                meta, name = entry.split(b"\t", 1)
                mode, kind, oid = meta.split()
                if kind == b"blob" and mode.startswith(b"100"):
                    tree[name.decode()] = oid
        owners = _inventory(c, tree)
        if not owners:
            raise ValueError("该版本早于研究归档，不能作为历史证据清单")
        for path, raw in _blobs(c.root, tree, owners):
            expected = hashlib.sha256(raw).hexdigest()
            actual = c.digest(path)
            result["checked"] += 1
            if actual != expected:
                result["failed"] += 1
                scope = sorted(owners[path])
                c.issue("HISTORICAL_MISSING" if actual is None else "HISTORICAL_OVERWRITE",
                        scope[0], path, "受保护的历史文件已丢失或改变",
                        f"在独立目录取回 {commit[:12]} 中的文件并核对", scope=scope,
                        expected=expected, actual=actual)
        for path in sorted(owners.keys() - tree.keys()):
            scope = sorted(owners[path])
            result["skipped"] += 1
            c.issue("SOURCE_UNAVAILABLE", scope[0], path, "基准未保存所需文件的字节",
                    "查找对应版本及可恢复位置", level="review", scope=scope)
        tracked = set(_git(c.root, "ls-files", "-z", "--cached").decode().split("\0"))
        missing = sorted(path for path in required - tracked if c.digest(path))
        result["untracked"] = missing
        for path in missing:
            c.issue("UNTRACKED_EVIDENCE", path, path, "本地证据尚未纳入 Git",
                    "交接前核对是否有对应的可恢复版本", level="release")
        c.base_commit = commit
        result["available"] = True
    except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError, RecursionError):
        result.update(available=False, skipped=1, reason="无法取得完整可信基准")
        c.issue("BASE_UNAVAILABLE", "history", "", "历史完整性未知",
                "核对 Git 和指定的历史提交，再比较目录与原始字节", level="review")
