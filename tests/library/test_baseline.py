"""Historical inventory, frozen inputs and per-run evidence on disposable copies."""

import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

EID = "E-S3-011-003"
EXP = Path("research/experiments") / EID
REPEAT = EXP / "runs/RUN-20261230T073500708828Z"


def codes(report):
    return {x["code"] for x in report["issues"]}


def revise_record(directory, **values):
    path = directory / "result.json"
    record = json.loads(path.read_bytes())
    record.update(values)
    path.write_text(json.dumps(record))
    (directory / "result.sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest())


def test_outputs_collected_individually(repo, cli):
    (repo / REPEAT / "duels.csv").unlink()
    (repo / REPEAT / "first.csv").write_text("truncated")
    issues = cli("doctor", code=1)["issues"]
    damaged = {i["path"] for i in issues if i["code"] == "RUN_OUTPUT"}
    assert damaged == {str(REPEAT / "duels.csv"), str(REPEAT / "first.csv")}


def test_lost_repeat(repo, cli):
    original = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    shutil.rmtree(repo / REPEAT)
    assert "RUN_REMOVED" in codes(cli("doctor", code=1))
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                    "commit", "-am", "simulate removal"], cwd=repo, check=True)
    issues = cli("doctor", "--base", original, code=1)["issues"]
    assert any(i["code"] == "RUN_REMOVED" and REPEAT.name in i["subject"] for i in issues)


def test_whole_experiment_lost_without_references(repo, cli):
    shutil.rmtree(repo / EXP)
    for path in (repo / "research").rglob("*.md"):
        if EID in path.read_text():
            text = path.read_text().replace(", " + EID + "]", "]")
            path.write_text("\n".join(line for line in text.splitlines() if EID not in line))
    gallery = repo / "research/interactive/index.html"
    gallery.write_text(re.sub(r'<a href="[^"]*' + EID + r'[^"]*">.*?</a>', "", gallery.read_text()))
    assert EID not in gallery.read_text()
    report = cli("doctor", code=1)
    assert report["result"]["counts"]["topics"] == 23
    issues = report["issues"]
    assert any(i["code"] == "EXPERIMENT_REMOVED" and i["subject"] == EID for i in issues)
    assert len([i for i in issues if i["code"] == "RUN_REMOVED"]) == 2


def test_empty_run_and_extra_output(repo, cli):
    (repo / EXP / "runs/RUN-20990101T000000000000Z").mkdir()
    (repo / REPEAT / "extra.csv").write_text("unlisted")
    issues = cli("doctor", code=1)["issues"]
    assert any("20990101" in i["path"] for i in issues)
    assert any(i["code"] == "RUN_EXTRA" and i["path"].endswith("/extra.csv") for i in issues)


def test_paired_rewrite_and_false_archive(repo, cli):
    revise_record(repo / REPEAT, executor="other")
    assert "HISTORICAL_OVERWRITE" in codes(cli("doctor", code=1))
    (repo / EXP / "archive.json").write_text("{}")
    assert "INVALID_SEAL" in codes(cli("doctor", code=1))


def test_missing_frozen_slice(repo, cli):
    name = "research/datasets/DS-S3-011-003/live.csv"
    (repo / name).unlink()
    issues = cli("doctor", code=1)["issues"]
    assert any(i["path"] == name and i["code"] == "HISTORICAL_MISSING" for i in issues)
    assert not any(i["code"] == "RUN_OUTPUT" for i in issues)


@pytest.mark.parametrize("target", [REPEAT.name, "RUN-20261230T015137480565Z", "RUN-missing"])
def test_invalid_comparison(repo, cli, target):
    revise_record(repo / REPEAT, comparison=target)
    assert "RUN_COMPARISON" in codes(cli("doctor", code=1))


def test_snapshot_internal_inconsistency(repo, cli):
    path = repo / REPEAT / "source.zip"
    with zipfile.ZipFile(path) as z:
        files = {name: z.read(name) for name in z.namelist()}
    files["research/manage.py"] = b"changed"
    with zipfile.ZipFile(path, "w") as z:
        for key, value in files.items():
            z.writestr(key, value)
    record = json.loads((path.parent / "result.json").read_bytes())
    record["outputs"]["source.zip"] = hashlib.sha256(path.read_bytes()).hexdigest()
    revise_record(path.parent, outputs=record["outputs"])
    assert "SNAPSHOT_MISMATCH" in codes(cli("doctor", code=1))


def test_selection_binding(repo, cli):
    path = repo / EXP / "experiment.json"
    spec = json.loads(path.read_bytes())
    spec["selection"]["daily_k"] = [3]
    path.write_text(json.dumps(spec))
    assert "SELECTION_MISMATCH" in codes(cli("doctor", code=1))


def test_unavailable_base_is_explicit(repo, cli):
    report = cli("doctor", "--base", "no-such-revision")
    assert "BASE_UNAVAILABLE" in codes(report)
    assert report["result"]["base_commit"] is None


def test_invalid_run_does_not_mask_other_missing_runs(repo, cli):
    other = Path("research/experiments/E-S3-011-002/runs")
    lost = sorted((repo / other).glob("RUN-*"))[0]
    shutil.rmtree(lost)
    shutil.rmtree(repo / REPEAT)
    (repo / REPEAT).symlink_to(repo.parent)
    report = cli("doctor", code=1)
    assert report["coverage"]["history"]["available"] is True
    assert report["coverage"]["runs"]["failed"] >= 1
    assert any(x["code"] == "RUN_REMOVED" and lost.name in x["subject"] for x in report["issues"])


def test_unsafe_saved_version_and_damaged_zip_do_not_abort(repo, cli):
    path = repo / REPEAT
    row = json.loads((path / "result.json").read_bytes())
    row["versions"]["tests"]["../outside"] = "f" * 64
    revise_record(path, versions=row["versions"])
    (sorted((repo / EXP / "runs").glob("RUN-*"))[0] / "source.zip").write_bytes(b"not a zip")
    report = cli("doctor", code=1)
    assert {"RUN_INVALID", "SNAPSHOT_MISMATCH"} <= codes(report)
    assert report["coverage"]["runs"]["failed"] == 2


def test_untracked_and_ignored_dependency(repo, cli):
    file = repo / "output/research/new.csv"
    file.parent.mkdir()
    file.write_bytes(b"id\n1\n")
    row = json.loads((repo / REPEAT / "result.json").read_bytes())
    name = file.relative_to(repo).as_posix()
    row["versions"]["reference"][name] = hashlib.sha256(file.read_bytes()).hexdigest()
    revise_record(repo / REPEAT, versions=row["versions"])
    report = cli("doctor", code=1)
    assert "UNTRACKED_EVIDENCE" in codes(report)
    assert report["coverage"]["history"]["untracked"] == [name]
