"""A34–A38 使用隔离仓库和实际冻结数据，绝不写入项目实验目录。"""

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

EID = "E-S3-011-003"
EXP = Path("research/experiments") / EID
RUNS = EXP / "runs"
FIXED = "RUN-20300101T000000000000Z"


def run(repo, script):
    return subprocess.run([sys.executable, "-B", "-c", script], cwd=repo, capture_output=True, text=True, timeout=60)


def saved(repo):
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (repo / RUNS).rglob("*") if p.is_file()}


HEADER = """
import os
from pathlib import Path
from research import manage as m
exp = m.EXPERIMENTS / 'E-S3-011-003'
"""
ACTION = "\nprint(m.run(exp, 'test')['run'])\n"


@pytest.mark.parametrize("failure", [
    """def fail(path, data):
    raise OSError("first write")
Path.write_bytes = fail""",
    "m.verify_run = lambda path: os._exit(91)",
    """check = m.verify_run
def fail(path):
    (path/'duels.csv').write_bytes(b'broken')
    check(path)
m.verify_run = fail""",
    "m.promote = lambda *args: os._exit(92)",
])
def test_interrupt_publish(repo, cli, failure):
    before = saved(repo)
    result = run(repo, HEADER + failure + ACTION)
    assert result.returncode != 0
    assert saved(repo) == before and len(list((repo / RUNS).iterdir())) == 2
    assert list((repo / EXP / ".pending").glob("*/E-*/runs/RUN-*"))
    report = cli("doctor")
    assert report["result"]["counts"]["runs"] == 8
    assert any(i["code"] == "PENDING_RUN" for i in report["issues"])


def test_do_not_replace(tmp_path):
    from research.manage import promote
    staged, final = tmp_path / "new", tmp_path / "old"
    staged.mkdir()
    final.mkdir()
    with pytest.raises(FileExistsError):
        promote(staged, final)
    assert staged.exists() and final.exists()


@pytest.mark.parametrize("same", [True, False])
def test_publish_race(repo, same):
    script = HEADER
    if same:
        script += f"""
class Clock:
    def now(utc): return Clock()
    def strftime(self, pattern): return '{FIXED}'
m.datetime = Clock
"""
    procs = [subprocess.Popen([sys.executable, "-B", "-c", script + ACTION], cwd=repo,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    results = [w.communicate(timeout=60) for w in procs]
    assert sum(w.returncode == 0 for w in procs) == (1 if same else 2), results
    if same:
        assert "FileExistsError" in str(results)
    assert len(list((repo / RUNS).iterdir())) == (3 if same else 4)
    assert run(repo, HEADER + "print(m.check(exp))").returncode == 0


def test_duplicate_input_basename(repo):
    definition = repo / "research/datasets/DS-S3-011-003/dataset.json"
    manifest = json.loads(definition.read_bytes())
    duplicate = repo / "research/duplicate/live.csv"
    duplicate.parent.mkdir()
    original = "research/datasets/DS-S3-011-003/live.csv"
    shutil.copy(repo / original, duplicate)
    manifest["files"]["research/duplicate/live.csv"] = manifest["files"][original]
    definition.write_text(json.dumps(manifest))
    path = repo / EXP / "experiment.json"
    spec = json.loads(path.read_bytes())
    spec["dataset_sha256"] = hashlib.sha256(definition.read_bytes()).hexdigest()
    path.write_text(json.dumps(spec))
    result = run(repo, HEADER + "m.inputs(exp)")
    assert result.returncode and "同名" in result.stderr, result.stderr


@pytest.mark.parametrize("changed", ["research/step3_cases/analysis.py", str(EXP / "experiment.json")])
def test_drift_before_promotion(repo, changed):
    before = saved(repo)
    result = run(repo, HEADER + f"""
check = m.verify_run
def drift(path):
    result = check(path)
    p = Path({changed!r})
    p.write_bytes(p.read_bytes()+b'\\n')
    return result
m.verify_run = drift
""" + ACTION)
    assert result.returncode and "变化" in result.stderr
    assert saved(repo) == before


def test_sync_failure_does_not_repeat_run(repo, cli):
    template = repo / "research/views/home.html"
    content = template.read_bytes()
    template.unlink()
    p = subprocess.run([sys.executable, "-B", "-m", "research.manage", "run", EID, "test"],
                       cwd=repo, capture_output=True, text=True, timeout=60, check=True)
    rid = json.loads(p.stdout)[EID]["run"]
    assert rid in p.stderr and "sync --write" in p.stderr and "home.html" in p.stderr
    assert (repo / RUNS / rid / "result.json").exists()
    template.write_bytes(content)
    cli("sync", "--write")
    cli("sync", "--check")
    assert len(list((repo / RUNS).iterdir())) == 3
    assert rid in (repo / "research/index.html").read_text()


@pytest.mark.parametrize("eid", ["E-EXIT-001-001", "E-S3-011-002", EID])
def test_clean_restore(repo, tmp_path, eid):
    exp = Path("research/experiments") / eid
    first = sorted((repo / exp / "runs").glob("RUN-*"))[0]
    case = tmp_path / "empty"
    case.mkdir()
    data = json.loads((first / "result.json").read_bytes())
    with zipfile.ZipFile(first / "source.zip") as z:
        for name in z.namelist():
            assert not name.endswith(".csv") and (case / name).resolve().is_relative_to(case.resolve())
        z.extractall(case)
    shutil.copytree(first, case / exp / "runs" / first.name)
    cmd = [sys.executable, "-B", "-m", "research.manage", "run", eid, "local", "--compare", first.name]
    missing = subprocess.run(cmd, cwd=case, capture_output=True, text=True, timeout=60)
    assert missing.returncode and ".csv" in missing.stderr
    for group in data["versions"].values():
        for name, digest in group.items():
            if name.endswith(".csv") and digest:
                assert hashlib.sha256((repo / name).read_bytes()).hexdigest() == digest
                (case / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(repo / name, case / name)
    repeat = subprocess.run(cmd, cwd=case, capture_output=True, text=True, timeout=60, check=True)
    result = json.loads(repeat.stdout)[eid]
    assert result["summary"] == data["summary"]
    assert result["matched"] == {"calculation": True, "presentation": True}
    for name in data["outputs"]:
        if name.endswith((".csv", ".html")):
            assert (first / name).read_bytes() == (case / exp / "runs" / result["run"] / name).read_bytes()
    assert not (case / "research/index.html").exists()


def test_60_after_publish_cleanup_warning(repo, cli):
    result = run(repo, HEADER + """
import sys
original = m.promote
def leave_file(stage, dest):
    original(stage, dest)
    (stage.parent/'.DS_Store').write_text('keep')
m.promote = leave_file
sys.argv = ['manage', 'run', exp.name, 'test']
m.main()
""")
    assert result.returncode == 0, result.stderr
    rid = json.loads(result.stdout)[EID]["run"]
    assert rid in result.stderr and "清理" in result.stderr
    assert len(list((repo / RUNS).iterdir())) == 3
    assert next((repo / EXP / ".pending").rglob(".DS_Store")).read_text() == "keep"
    assert rid in (repo / "research/index.html").read_text()
    cli("sync", "--check")


@pytest.mark.parametrize("case", ["empty", "header", "missing", "duplicate", "summary"])
def test_61_resigned_imports(repo, cli, case):
    original = sorted((repo / RUNS).iterdir())[0]
    target = repo / RUNS / FIXED
    shutil.copytree(original, target)
    file = target / "duels.csv"
    raw = file.read_bytes().splitlines(keepends=True)
    result = json.loads((target / "result.json").read_bytes())
    if case == "empty":
        file.write_bytes(b"")
    if case == "header":
        file.write_bytes(raw[0])
    if case == "missing":
        file.write_bytes(raw[0].replace(b"pending", b"unknown") + b"".join(raw[1:]))
    if case == "duplicate":
        file.write_bytes(b"".join(raw[:-1] + [raw[1]]))
    if case == "summary":
        result["summary"]["unique_pairs"] = 99
    result["id"] = FIXED
    result["outputs"][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    record = target / "result.json"
    record.write_text(json.dumps(result))
    (target / "result.sha256").write_text(hashlib.sha256(record.read_bytes()).hexdigest())
    assert cli("doctor", code=1)["coverage"]["runs"]["failed"] == 1
    report = cli("handoff", "R-S3-011", code=1)
    assert "核验未通过" in str(next(x for x in report["result"]["evidence"] if x["id"] == FIXED))
    assert run(repo, HEADER + "m.check(exp)").returncode != 0


def test_64_registrations_and_new_snapshot(repo, tmp_path):
    script = HEADER + """
from research.engines import ENGINES
from research.library.adapters import metrics
for spec in [m.read(p) for p in m.EXPERIMENTS.glob('E-*/experiment.json')]:
    if 'engine' not in spec:
        continue
    desc = ENGINES[spec['engine']]
    directory = m.EXPERIMENTS / spec['experiment_id']
    first = sorted((directory / 'runs').glob('RUN-*'))[0]
    r = m.read(first / 'result.json')
    assert set(desc['tables']) == {k for k in r['outputs'] if k.endswith('.csv')}
    assert len(metrics(spec['engine'], r['summary'])) == len(desc['metrics'])
print(m.run(exp, 'A64')['run'])
"""
    result = run(repo, script)
    assert result.returncode == 0, result.stderr
    new_run = repo / RUNS / result.stdout.strip()
    restore = tmp_path / "snapshot"
    with zipfile.ZipFile(new_run / "source.zip") as archive:
        assert "research/engines.py" in archive.namelist()
        archive.extractall(restore)
    for path in json.loads((new_run / "result.json").read_text())["versions"]["dataset"]:
        if path.endswith(".csv"):
            (restore / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(repo / path, restore / path)
    shutil.copytree(new_run, restore / RUNS / new_run.name)
    result = run(restore, HEADER + f"print(m.run(exp, 'repeat', '{new_run.name}')['matched'])")
    assert result.returncode == 0 and "'calculation': True" in result.stdout, result.stderr


def test_61_declared_zero_samples(tmp_path):
    from research.engines import verify_details
    (tmp_path / "trades.csv").write_text("scheme,fill_id,be_rule,net_pnl,known_by_date\n")
    controls = dict(signals=0, fills=0, scenarios=0)
    verify_details(dict(engine="breakeven", controls=controls),
                   dict(outputs={"trades.csv": "test"}, summary=dict(controls=controls, by_scheme={})), tmp_path)
