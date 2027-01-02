"""交接只读检查，基准、外部来源、视图和历史证据分别报告。"""

import hashlib
import subprocess
import sys

import pytest

from research.library.sync import restore


def git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-c", "user.name=fixture",
                                    "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                                    "-c", "core.hooksPath=/dev/null", *args], cwd=root, text=True).strip()


def state(repo):
    return {str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in repo.rglob("*")
            if p.is_file() and (".git" not in p.parts or p.name in {"index", "config", "HEAD"})}


def test_no_implicit_release_baseline(cli, repo):
    before = state(repo)
    r = cli("doctor", "--release", code=3)
    assert "BASE_REQUIRED" in {i["code"] for i in r["issues"]}
    assert before == state(repo)


@pytest.mark.parametrize("repo", ["d99205c", "9671a3f"], indirect=True)
def test_release_clean_copy(repo, cli):
    base = git(repo, "rev-parse", "HEAD")
    cli("sync", "--write")
    git(repo, "add", "research", "tests/library", "AGENTS.md", "README.md")
    git(repo, "commit", "-qm", "fixture candidate")
    assert git(repo, "status", "--porcelain") == ""
    before = state(repo)
    report = cli("doctor", "--release", "--base", base)
    assert report["result"]["base_commit"] == base
    assert report["coverage"]["history"]["checked"] == 110
    assert report["coverage"]["history"]["failed"] == 0
    assert report["coverage"]["release"]["external"]["verified"] is False
    assert report["coverage"]["release"]["untracked"] == []
    assert all(i["level"] == "review" for i in report["issues"])
    assert state(repo) == before
    # A91 两份历史资料都应在移除派生 HTML 后可重复生成。
    pages = ("research/index.html", "research/interactive/index.html")
    for name in pages:
        (repo / name).unlink()
    cli("sync", "--write")
    after = state(repo)
    assert all(before[p] == after[p] for p in pages)
    cli("doctor", "--release", "--base", base)
    page = repo / "research/views/home.html"
    page.write_text(page.read_text() + "\n")
    before = state(repo)
    report = cli("doctor", "--release", "--base", base, code=3)
    assert "VIEW_STALE" in {i["code"] for i in report["issues"]}
    assert state(repo) == before


def test_release_missing_inputs(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    paths = ["research/local.csv", "output/research/data.csv"]
    for name in paths:
        path = repo / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("id\n1\n")
    topic.write_text(topic.read_text().replace("calculation: [", "calculation: [" + ", ".join(paths) + ", "))
    cli("sync", "--write")
    before = state(repo)
    report = cli("doctor", "--release", "--base", "HEAD", code=3)
    coverage = report["coverage"]["release"]
    assert set(paths) <= set(coverage["untracked"])
    assert coverage["ignored"] == ["output/research/data.csv"]
    assert coverage["external"]["verified"] is False and "SWING_RAW_DATA_ROOT" in str(coverage["external"])
    assert state(repo) == before


def test_empty_baseline_and_rebuild(repo, cli):
    empty = subprocess.check_output(
        ["git", "mktree"], cwd=repo, input=b"").decode().strip()
    base = git(repo, "commit-tree", empty, "-m", "before archive")
    cli("sync", "--write")
    page = repo / "research/index.html"
    original = page.read_bytes()
    page.unlink()
    cli("sync", "--write")
    assert page.read_bytes() == original
    report = cli("doctor", "--release", "--base", base, code=3)
    assert not report["coverage"]["history"]["available"]
    assert "RELEASE_BASE_UNAVAILABLE" in str(report["issues"])


def test_restore_only_generated_files(repo, cli):
    originals = {name: (repo / name).read_bytes() for name in
                 ("research/index.html", "research/interactive/index.html", "research/README.md")}
    cli("sync", "--write")
    cmd = [sys.executable, "-B", "-c",
           "from research import manage as m; print(m.run(m.EXPERIMENTS/'E-S3-011-003','verify')['run'])"]
    rid = subprocess.check_output(cmd, cwd=repo, text=True).strip()
    decision = repo / "research/decisions/D-S3-099-new.md"
    previous = next(repo.glob("research/decisions/D-S3-003*.md"))
    decision.write_text(previous.read_text().replace("D-S3-003", "D-S3-099"))
    text = "\n手写补充\n"
    readme = repo / "research/README.md"
    readme.write_text(readme.read_text() + text)
    restore(repo)
    assert decision.is_file() and (repo / "research/experiments/E-S3-011-003/runs" / rid / "result.json").is_file()
    for name, raw in originals.items():
        assert (repo / name).read_bytes() == raw + (text.encode() if name.endswith(".md") else b"")
    assert not (repo / "research/generated/view.json").exists()


def test_missing_backup_preserves_everything(repo, cli):
    cli("sync", "--write")
    next(repo.glob("research/.sync/batch-*/before/research/index.html")).unlink()
    before = state(repo)
    with pytest.raises(ValueError, match="恢复副本"):
        restore(repo)
    assert state(repo) == before


def test_no_transfer_after_lost_csv(repo, cli):
    source = repo / "research/datasets/DS-S3-011-003/live.csv"
    source.unlink()
    report = cli("doctor", "--release", "--base", "HEAD", code=1)
    assert any("live.csv" in i["path"] and "恢复" in i["action"] for i in report["issues"])


@pytest.mark.parametrize("contents", ["", "<html><body>空页面</body></html>"])
def test_62_blank_figure(repo, cli, contents):
    page = repo / "research/interactive/rubber-rebound-pace.html"
    page.write_text(contents)
    assert "FIGURE_INVALID" in str(cli("doctor")["issues"])
    cli("sync", "--write", code=1)
    assert "FIGURE_INVALID" in str(cli("doctor", "--release", "--base", "HEAD", code=3)["issues"])


def test_63_committed_deletion_and_index(repo, cli):
    base = git(repo, "rev-parse", "HEAD")
    cli("sync", "--write")
    git(repo, "add", "research")
    assert "INDEX_ONLY" in str(cli("doctor", "--release", "--base", base, code=3)["issues"])
    git(repo, "commit", "-qm", "sync")
    (repo / "unrelated.txt").write_text("local")
    git(repo, "add", "unrelated.txt")
    cli("doctor", "--release", "--base", base)
    (repo / "requirements-research.txt").unlink()
    git(repo, "commit", "-qam", "drop dependency")
    r = cli("doctor", "--release", "--base", base, code=3)
    assert "requirements-research.txt" in r["coverage"]["release"]["missing"]


def test_88_ai_and_offline_entries(repo, cli):
    base = git(repo, "rev-parse", "HEAD")
    for name in ("AGENTS.md", "tests/library/offline.cjs", "tests/library/test_usage.py"):
        path = repo / name
        if path.exists():
            path.unlink()
    report = cli("doctor", "--release", "--base", base, code=3)
    assert {"AGENTS.md", "tests/library/offline.cjs", "tests/library/test_usage.py"} <= set(
        report["coverage"]["release"]["missing"])
