"""固定样本和故障注入，所有写入限于临时仓库。"""
import hashlib
import json
import subprocess
import sys

import pytest


def files(root):
    return {
        p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if ".git" not in p.parts and p.is_file()
    }


def test_inventory_and_read_only(repo, cli):
    before = files(repo)
    r = cli("doctor")
    assert r["schema_version"] == 1 and r["command"] == "doctor"
    assert r["result"]["counts"] == {
        "topics": 23, "decisions": 11, "datasets": 6, "experiments": 4, "runs": 8
    }
    assert files(repo) == before


def test_legacy_and_shared(repo):
    from research.library.scan import scan

    c = scan(repo)
    assert c.topics["R-S0-001"]["step"] == 0
    assert c.topics["R-EXIT-001"]["step"] == "exit"
    old = c.experiments["E-S3-011-001"]
    assert old["sealed"] and len(old["runs"]) == 2
    assert c.runs[("E-S3-011-001", old["runs"][1])]["evidence_run"] == old["runs"][0]
    assert c.datasets["DS-S3-011-003"]["parent"] == "DS-S3-011-002"
    assert not c.issues


def test_conflict_and_bad_folder(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    dup = topic.with_name("R-S3-011-another.md")
    dup.write_bytes(topic.read_bytes())
    wrong = next(repo.glob("research/topics/*/R-S0-001*.md"))
    wrong.rename(topic.parent / wrong.name)
    data = cli("doctor", code=1)
    collisions = [i for i in data["issues"] if i["code"] == "DUPLICATE_ID"]
    assert collisions and all(p.name in str(collisions) for p in (topic, dup))
    assert "ID_PATH" in {x["code"] for x in data["issues"]}


def test_report_multiple_errors(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    topic.write_text(topic.read_text().replace("decision_status: 未决定", ""))
    dup = next(repo.glob("research/decisions/D-S0-001*.md"))
    dup.write_text(dup.read_text().replace("id: ", "id: wrong\nid: ", 1))
    extra = next(repo.glob("research/decisions/D-S0-002*.md"))
    extra.write_bytes(b"\xff")
    (repo / "research/datasets/DS-S012-001/dataset.json").write_text('{"id":"a","id":"b"}')
    issues = cli("doctor", code=1)["issues"]
    failures = [i for i in issues if i["code"] == "INVALID_RECORD"]
    assert len(failures) == 4
    assert any("decision_status" in i["message"] for i in failures)


def test_confined_paths(repo, cli):
    outside = repo.parent / "outside.md"
    outside.write_text("never read this")
    p = next(repo.glob("research/topics/*/R-S3-002*.md"))
    p.unlink()
    p.symlink_to(outside)
    dep = next(repo.glob("research/topics/*/R-S3-004*.md"))
    dep.write_text(dep.read_text().replace("docs/entry-sop.md", "../outside.md", 1))
    issue = cli("doctor", code=1)["issues"]
    assert any(i["path"].endswith(p.name) for i in issue)
    assert any("../outside.md" in str(i) for i in issue)
    assert "never read this" not in str(issue)


@pytest.mark.parametrize("args,code", [(["-S", "-m", "research.library", "doctor"], 4),
                                        (["-m", "research.library", "handoff"], 2)])
def test_unavailable_parser_or_usage(repo, args, code):
    proc = subprocess.run([sys.executable, "-B", *args, "--format", "json"], cwd=repo,
                          capture_output=True, text=True)
    assert proc.returncode == code, proc.stderr
    assert json.loads(proc.stdout)["exit_code"] == code


def test_no_git_and_all_commands_are_read_only(repo, cli):
    import shutil
    shutil.rmtree(repo / ".git")
    before = files(repo)
    for args in [("doctor",), ("handoff", "R-S3-011"), ("impact", "D-S3-003")]:
        doc = cli(*args)
        assert not doc["coverage"]["history"]["available"]
        assert any(i["code"] == "BASE_UNAVAILABLE" for i in doc["issues"])
    assert files(repo) == before


def test_readable_report(repo):
    text = subprocess.check_output([sys.executable, "-B", "-m", "research.library", "doctor"],
                                   cwd=repo, text=True)
    assert "35 张" in text and "937 行" in text and "430 段首次可比" in text
    assert "research/manage.py" in text and "E-S3-011-003" in text
    assert "历史文件" in text


def test_invalid_dataset_only_damages_related_research(repo, cli):
    path = repo / "research/datasets/DS-S3-011-003/dataset.json"
    data = json.loads(path.read_bytes())
    data["files"]["../../outside.csv"] = "a" * 64
    path.write_text(json.dumps(data))
    report = cli("doctor", code=1)
    assert any(i["path"] == "../../outside.csv" for i in report["issues"])
    assert cli("handoff", "R-EXIT-001")["result"]["topic"]["id"] == "R-EXIT-001"


def test_ambiguous_optional_fields_do_not_crash(repo, cli):
    p = next(repo.glob("research/topics/*/R-S0-003*.md"))
    p.write_text(p.read_text().replace("title: ", "summary: 2026-12-30\ntitle: ", 1))
    legacy = repo / "research/experiments/E-S3-011-001/experiment.json"
    data = json.loads(legacy.read_text())
    data["selection"] = None
    legacy.write_text(json.dumps(data))
    doc = cli("doctor", code=1)
    assert {i["path"] for i in doc["issues"] if i["code"] == "INVALID_RECORD"} >= {
        p.relative_to(repo).as_posix(), legacy.relative_to(repo).as_posix()}
    assert cli("handoff", "R-S3-011", code=1)["result"]["matched"]
    assert cli("handoff", "R-EXIT-001")["result"]["matched"]


def test_baseline_predating_archives(repo, cli):
    empty_tree = subprocess.check_output(["git", "mktree"], cwd=repo, input=b"").decode().strip()
    old = subprocess.check_output(
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", "commit-tree", empty_tree, "-m", "before research"],
        cwd=repo, text=True,
    ).strip()
    data = cli("doctor", "--base", old)
    assert not data["coverage"]["history"]["available"]
    assert "BASE_UNAVAILABLE" in {i["code"] for i in data["issues"]}
