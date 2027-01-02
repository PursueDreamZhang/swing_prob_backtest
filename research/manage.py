"""两个试点共用的只读检查、版本核对、冻结复算和上游重建入口。"""

import argparse
import fcntl
import io
import json
import platform
import shlex
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from importlib import import_module, metadata
from pathlib import Path

from .core import BASE, ROOT, encode, pack, read, require, rows, sha
from .engines import ENGINES, verify_details

EXPERIMENTS = BASE / "experiments"


def inputs(directory):
    spec = read(directory / "experiment.json")
    path = BASE / "datasets" / spec["dataset_id"] / "dataset.json"
    raw = path.read_bytes()
    meta = json.loads(raw)
    require(spec["experiment_id"] == directory.name and spec["dataset_id"] == meta["id"], "档案编号不符")
    require(not spec.keys() & meta["selection"].keys(), "选样条件只允许在 selection 中声明")
    require(spec["selection"] == meta["selection"], "选样条件与冻结数据不符，请重新选样并登记新数据版本")
    require(sha(raw) == spec["dataset_sha256"], "数据定义指纹不符")
    data = {}
    for name, digest in meta["files"].items():
        path = ROOT / name
        require(path.name not in data, f"不同路径的同名输入 {name}")
        require(path.resolve().is_relative_to(ROOT) and path.resolve() == path, f"冻结文件路径越界 {name}")
        require(path.is_file(), f"缺少冻结输入 {name}，请从对应版本按指纹 {digest} 恢复 CSV")
        content = path.read_bytes()
        require(sha(content) == digest, f"冻结数据指纹不符 {name}")
        data[path.name] = rows(content)
    return spec, meta, data


def dependencies(spec, meta):
    engine = spec["engine"]
    folder = "research/" + engine
    deps = {
        "definition": [f"research/experiments/{spec['experiment_id']}/experiment.json"],
        "dataset": [f"research/datasets/{meta['id']}/dataset.json", *meta["files"]],
        "calculation": [
            "research/core.py",
            "research/manage.py",
            "research/engines.py",
            folder + "/analysis.py",
            folder + "/audit.py",
        ],
        "presentation": [folder + "/report.py"],
        "rebuild": [
            folder + "/build.py",
            "src/tick_aggregator.py",
            "src/atr_and_universe.py",
            "config/contract_specs.json",
        ],
        "environment": ["requirements.txt"],
        "reference": ["output/fill_trades.csv"],
    }
    require(engine in ENGINES, f"未登记的研究模块 {engine}")
    deps["tests"] = ENGINES[engine]["tests"].copy()
    for group, extra in ENGINES[engine]["extra"].items():
        deps[group].extend(extra)
    return deps


def versions(groups):
    return {
        group: {p: sha((ROOT / p).read_bytes()) if (ROOT / p).is_file() else None for p in paths}
        for group, paths in groups.items()
    }


def environment():
    result = {"python": platform.python_version()}
    for name in ("pandas", "numpy", "pyarrow", "pytest"):
        try:
            result[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            result[name] = None
    return result


def snapshot(groups):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for paths in groups.values():
            for path, digest in paths.items():
                if not digest or path.endswith(".csv"):
                    continue
                source = (ROOT / path).read_bytes()
                require(sha(source) == digest, f"保存期间文件变化 {path}")
                z.writestr(zipfile.ZipInfo(path), source, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def verify_run(path):
    raw = (path / "result.json").read_bytes()
    require(sha(raw) == (path / "result.sha256").read_text().strip(), f"档案记录损坏 {path}")
    result = json.loads(raw)
    require(result["id"] == path.name and result["experiment"] == path.parent.parent.name, "运行身份不符")
    for name, digest in result["outputs"].items():
        require(Path(name).name == name and not (path / name).is_symlink(), f"无效归档路径 {name}")
        data = (path / name).read_bytes()
        require(data.strip() and sha(data) == digest, f"归档输出损坏 {path.name}/{name}")
    require({"comparison.html", "source.zip"} <= result["outputs"].keys(), "归档输出缺少页面或源码快照")
    spec = path.parent.parent / "experiment.json"
    if spec.is_file():
        verify_details(read(spec), result, path)
    return result


def check(directory):
    # 首版没有独立运行校验文件。迁移时一次性封存其两个运行与原代码。
    if (directory / "archive.json").is_file():
        for name, digest in read(directory / "archive.json").items():
            require(sha((ROOT / name).read_bytes()) == digest, f"首版归档损坏 {name}")
        return {"archive": "verified", "runs": sorted(p.name for p in (directory / "runs").glob("RUN-*"))}
    runs = sorted((directory / "runs").glob("RUN-*"))
    require(runs, f"尚无归档 {directory.name}")
    results = {path.name: verify_run(path) for path in runs}
    for r in results.values():
        if r["comparison"]:
            previous = results[r["comparison"]]
            same = compare_results(previous, r["outputs"], r["summary"], r["dataset_sha256"])
            require(same == r["matched"], "归档对照关系不符")
    return {"archive": "verified", "runs": list(results)}


def status(directory):
    if (directory / "archive.json").is_file():
        return {"superseded": True, "archive": check(directory)}
    results = {}
    for run in sorted((directory / "runs").glob("RUN-*")):
        result = verify_run(run)
        saved = result["versions"]
        current = versions(saved)
        drift = {
            k: [n for n, digest in paths.items() if current[k][n] != digest]
            for k, paths in saved.items()
            if current[k] != paths
        }
        if result["environment"] != environment():
            drift["packages"] = {"saved": result["environment"], "current": environment()}
        results[run.name] = drift
    return results


def compare_results(old, outputs, summary, dataset):
    require(old["dataset_sha256"] == dataset, "不同版本数据不能作为同一复算")

    def csv(values):
        return {k: v for k, v in values.items() if k.endswith(".csv")}

    require(csv(old["outputs"]) == csv(outputs) and old["summary"] == summary, "计算明细或统计与基准不符")
    return {
        "calculation": True,
        "presentation": old["outputs"]["comparison.html"] == outputs["comparison.html"],
    }


def module(spec, part):
    return import_module("research." + spec["engine"] + "." + part)


def promote(staged, final):
    if final.exists() or final.is_symlink():
        raise FileExistsError(final)
    staged.rename(final)


def _publish(directory, identifier, files, definition, before, comparison):
    pending = directory / ".pending"
    runs = directory / "runs"
    lock = directory / ".publish.lock"
    require(not any(p.is_symlink() for p in (directory, pending, runs, lock)), "归档路径不能为符号链接")
    pending.mkdir(exist_ok=True)
    batch = Path(tempfile.mkdtemp(dir=pending))
    staged = batch / directory.name / "runs" / identifier
    staged.mkdir(parents=True)
    for name, raw in files.items():
        require(Path(name).name == name and raw, f"无效或空的归档输出 {name}")
        (staged / name).write_bytes(raw)
    verify_details(json.loads(definition), verify_run(staged), staged)
    with lock.open("a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        require((directory / "experiment.json").read_bytes() == definition and versions(before) == before,
                "发布前实验定义或依赖变化，已保留待排查副本")
        if comparison:
            require(verify_run(runs / comparison["id"]) == comparison, "复算基准变化")
        binding = json.loads(files["result.json"]).get("usage")
        if binding:
            path = ROOT / binding["path"]
            require(not any(runs.glob("RUN-*")), "仅首次验证运行可绑定用途记录")
            require(path.resolve() == path and sha(path.read_bytes()) == binding["sha256"],
                    "发布前验证用途记录变化")
        runs.mkdir(exist_ok=True)
        require(staged.stat().st_dev == runs.stat().st_dev, "暂存与正式目录不在同一文件系统")
        promote(staged, runs / identifier)
    try:
        staged.parent.rmdir()
        staged.parent.parent.rmdir()
        batch.rmdir()
    except OSError as exc:
        print(f"{identifier} 已归档，暂存目录清理失败，保留 {batch} · {exc}", file=sys.stderr)


def run(directory, author, compare=None, usage=None):
    require(author.strip(), "缺少执行者")
    require(not (directory / "archive.json").exists(), "首版已封存，不能向旧实验写入")
    definition = (directory / "experiment.json").read_bytes()
    spec, meta, data = inputs(directory)
    if usage:
        path = ROOT / usage
        require(path.parent == BASE / "usage" and path.resolve() == path and path.suffix == ".json"
                and str(path.relative_to(ROOT)) == usage,
                "验证用途记录必须位于 research/usage/")
        require(not any((directory / "runs").glob("RUN-*")), "仅首次验证运行可绑定用途记录")
        raw = path.read_bytes()
        event = json.loads(raw)
        require(not compare and event["purpose"] == spec.get("purpose") == "验证" and
                event["dataset_id"] == meta["id"] and event["experiment_id"] == directory.name,
                "首次验证须匹配实验和数据版本，普通复算只指定 --compare")
        revealed = datetime.fromisoformat(event["revealed_at"])
        require(revealed.tzinfo is not None and revealed <= datetime.now(UTC), "验证尚未揭示或时间无效")
    before = versions(dependencies(spec, meta))
    require(json.loads(definition) == spec and sha(definition) in before["definition"].values(),
            "读取期间实验定义变化")
    require(before["dataset"] == {f"research/datasets/{meta['id']}/dataset.json": spec["dataset_sha256"],
                                  **meta["files"]}, "读取期间冻结输入变化")
    old = None
    if compare:
        require(Path(compare).name == compare and compare.startswith("RUN-"), "复算必须指定本实验运行号")
        old = verify_run(directory / "runs" / compare)
    tables = module(spec, "analysis").evaluate(spec, data)
    files = {k: encode(v) for k, v in tables.items()}
    tables = {k: rows(v) for k, v in files.items()}
    summary = module(spec, "audit").audit(spec, data, tables)
    files["comparison.html"] = module(spec, "report").render(spec, meta, tables).encode()
    files["source.zip"] = snapshot(before)
    outputs = {p: sha(raw) for p, raw in files.items()}
    matched = compare_results(old, outputs, summary, spec["dataset_sha256"]) if compare else None
    require(versions(before) == before, "运行期间依赖变化")
    identifier = datetime.now(UTC).strftime("RUN-%Y%m%dT%H%M%S%fZ")
    git_base = None
    if (ROOT / ".git").exists():
        git_base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    command = ["python", "-B", "-m", "research.manage", "run", directory.name, author]
    if compare:
        command.extend(["--compare", compare])
    record = {
        "id": identifier,
        "experiment": directory.name,
        "dataset": meta["id"],
        "dataset_sha256": spec["dataset_sha256"],
        "executor": author,
        "git_base": git_base,
        "environment": environment(),
        "platform": platform.system(),
        "command": shlex.join(command),
        "versions": before,
        "outputs": outputs,
        "summary": summary,
        "comparison": compare,
        "matched": matched,
    }
    if usage:
        record["usage"] = {"path": usage, "sha256": sha(raw)}
        record["command"] = shlex.join([*command, "--usage", usage])
    files["result.json"] = pack(record)
    files["result.sha256"] = (sha(files["result.json"]) + "\n").encode()
    _publish(directory, identifier, files, definition, before, old)
    return {"run": identifier, "matched": matched, "summary": summary}


def rebuild(directory):
    spec, meta, data = inputs(directory)
    before = versions(dependencies(spec, meta))
    for path, digest in meta.get("upstream", {}).items():
        require(before["rebuild"][path] == digest, f"选样来源版本不同 {path}")
    result = module(spec, "build").rebuild(spec, data)
    if spec["engine"] == "breakeven":
        tables = module(spec, "analysis").evaluate(spec, data)
        result.update(module(spec, "audit").verify_reference(tables))
    require(before == versions(before), "重建期间依赖变化")
    return result


def _sync_views(identifier):
    # 独立源码快照不包含目录生成器，复算不依赖页面环境。
    if not (BASE / "library" / "__main__.py").is_file():
        return
    cmd = [sys.executable, "-B", "-m", "research.library", "sync", "--write"]
    try:
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if result.returncode == 0:
            return
        reason = result.stderr or result.stdout
    except OSError as exc:
        reason = str(exc)
    print(f"{identifier} 已归档，页面同步失败。{reason.strip()}\n仅重新同步页面，请执行 {shlex.join(cmd)}",
          file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "status", "rebuild", "run"):
        p = sub.add_parser(action)
        p.add_argument(
            "experiment",
            choices=sorted(x.name for x in EXPERIMENTS.glob("E-*")),
            nargs="?" if action in {"check", "status"} else None,
        )
        if action == "run":
            p.add_argument("author")
            p.add_argument("--compare")
            p.add_argument("--usage", help="首次验证已揭示的用途记录，如 research/usage/check.json")
    args = parser.parse_args()
    dirs = [EXPERIMENTS / args.experiment] if args.experiment else sorted(EXPERIMENTS.glob("E-*"))
    out = {}
    for directory in dirs:
        if args.action in ("check", "status"):
            out[directory.name] = (check if args.action == "check" else status)(directory)
        else:
            require(not (directory / "archive.json").exists(), "首版已封存，使用 E-S3-011-002")
            out[directory.name] = (
                rebuild(directory) if args.action == "rebuild" else run(directory, args.author, args.compare, args.usage)
            )
    print(pack(out).decode(), end="", flush=True)
    if args.action == "run":
        _sync_views(out[args.experiment]["run"])


if __name__ == "__main__":
    main()
