"""两个试点共用的只读检查、版本核对、冻结复算和上游重建入口。"""

import argparse
import io
import json
import platform
import shlex
import subprocess
import zipfile
from datetime import UTC, datetime
from importlib import import_module, metadata
from pathlib import Path

from .core import BASE, ROOT, encode, pack, read, require, rows, sha

EXPERIMENTS = BASE / "experiments"


def inputs(directory):
    spec = read(directory / "experiment.json")
    path = BASE / "datasets" / spec["dataset_id"] / "dataset.json"
    meta = read(path)
    require(spec["experiment_id"] == directory.name and spec["dataset_id"] == meta["id"], "档案编号不符")
    require(not spec.keys() & meta["selection"].keys(), "选样条件只允许在 selection 中声明")
    require(spec["selection"] == meta["selection"], "选样条件与冻结数据不符，请重新选样并登记新数据版本")
    require(sha(path.read_bytes()) == spec["dataset_sha256"], "数据定义指纹不符")
    data = {}
    for name, digest in meta["files"].items():
        path = ROOT / name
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
        "tests": ["tests/test_research.py"],
        "reference": ["output/fill_trades.csv"],
    }
    engine_files = ["src/__init__.py", "src/paths.py", "src/exit_engine.py"]
    if engine == "step3_confirmation":
        deps["calculation"].append(folder + "/window.py")
        deps["presentation"].append("research/interactive/meal-retest-window.html")
        deps["rebuild"] += [folder + "/study.py", *engine_files]
        deps["reference"] += [
            folder + "/" + p
            for p in ("inputs.json", "samples.csv", "entries.csv", "mixed.csv", "signals.csv")
        ]
    elif engine == "step3_cases":
        shared = "research/step3_confirmation/"
        deps["calculation"] += [shared + "analysis.py", shared + "window.py"]
        deps["rebuild"] += [shared + p for p in ("build.py", "study.py", "inputs.json")]
        deps["rebuild"] += ["research/datasets/DS-S3-011-002/dataset.json", *engine_files]
        deps["tests"] = ["tests/test_step3_cases.py"]
    elif engine == "breakeven":
        deps["calculation"] += engine_files
        deps["rebuild"] += ["scripts/run_fill_exits.py", "output/entry_fills.csv"]
        deps["tests"] += [
            "tests/test_exit_engine.py",
            "tests/test_fill_exits.py",
            "scripts/compare_breakeven.py",
        ]
        deps["reference"].append("output/breakeven_trades.csv")
    else:
        raise ValueError(f"未登记的研究模块 {engine}")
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
        require(sha((path / name).read_bytes()) == digest, f"归档输出损坏 {path.name}/{name}")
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


def run(directory, author, compare=None):
    require(author.strip(), "缺少执行者")
    spec, meta, data = inputs(directory)
    before = versions(dependencies(spec, meta))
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
    files["result.json"] = pack(record)
    files["result.sha256"] = (sha(files["result.json"]) + "\n").encode()
    path = directory / "runs" / identifier
    path.mkdir(parents=True)
    for name, raw in files.items():
        (path / name).write_bytes(raw)
    verify_run(path)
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
    args = parser.parse_args()
    dirs = [EXPERIMENTS / args.experiment] if args.experiment else sorted(EXPERIMENTS.glob("E-*"))
    out = {}
    for directory in dirs:
        if args.action in ("check", "status"):
            out[directory.name] = (check if args.action == "check" else status)(directory)
        else:
            require(not (directory / "archive.json").exists(), "首版已封存，使用 E-S3-011-002")
            out[directory.name] = (
                rebuild(directory) if args.action == "rebuild" else run(directory, args.author, args.compare)
            )
    print(pack(out).decode(), end="")


if __name__ == "__main__":
    main()
