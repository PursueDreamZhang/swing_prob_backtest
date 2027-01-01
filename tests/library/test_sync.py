"""派生视图只在副本写入。同步不会替用户裁决版本冲突。"""

import hashlib
import json
import subprocess
import sys



def inventory(repo):
    return {p.relative_to(repo).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts}


def test_repeatable(repo, cli):
    before = inventory(repo)
    for flags in ([], ["--check", "--write"]):
        cli("sync", *flags, code=2)
    preview = cli("sync", "--check", code=3)["result"]
    assert not preview["written"] and inventory(repo) == before
    result = cli("sync", "--write")["result"]
    assert result["changed_paths"] == preview["changed_paths"] and result["written"]
    after = inventory(repo)
    assert {p for p, h in after.items() if before.get(p) != h and not p.startswith("research/.sync/")} == {
        "research/README.md", "research/index.html", "research/interactive/index.html",
        "research/generated/view.json"
    }
    assert cli("sync", "--write")["result"]["changed_paths"] == []
    assert cli("sync", "--check")["result"]["input_digest"] == preview["input_digest"]
    assert inventory(repo) == after
    home = cli("doctor")["result"]["home"]
    assert not home["changed_fields"] and not home["changed_documents"]
    for k, count in {"topics": 23, "decisions": 11, "experiments": 4, "runs": 8, "gallery": 12}.items():
        assert home[k] == [count, count]


def test_protect_edits(repo, cli):
    cli("sync", "--write")
    readme = repo / "research/README.md"
    text = readme.read_text() + "\n新增手写说明\n"
    readme.write_text(text)
    cli("sync", "--write")
    assert readme.read_text() == text
    for bad in (text.replace("<!-- catalog:end -->", ""), text + "<!-- catalog:start -->",
                text.replace("## 研究目录", "## 手改标题")):
        readme.write_text(bad)
        doc = cli("sync", "--write", code=1)
        assert "README.md" in str(doc["issues"]) and readme.read_text() == bad
    readme.write_text(text)
    page = repo / "research/index.html"
    page.write_text("不可覆盖")
    cli("sync", "--write", code=1)
    assert page.read_text() == "不可覆盖"


def test_unknown_initial_page(repo, cli):
    page = repo / "research/index.html"
    page.write_text(page.read_text() + "\n新导读")
    before = inventory(repo)
    cli("sync", "--write", code=1)
    assert inventory(repo) == before


def test_detect_edit_while_rendering(repo, monkeypatch):
    from research.library import sync
    from research.library.scan import scan
    guide = repo / "research/GUIDE.md"
    raw = (repo / "research/index.html").read_bytes()
    original = sync.render

    def edit(c):
        out = original(c)
        guide.write_text(guide.read_text() + "\n新增说明\n")
        return out

    monkeypatch.setattr(sync, "render", edit)
    c = scan(repo)
    sync.synchronize(c, True, sync.fingerprints(c))
    assert any(i["code"] == "SYNC_CONFLICT" for i in c.issues)
    assert (repo / "research/index.html").read_bytes() == raw


def test_parallel_writers(repo, cli):
    cmd = [sys.executable, "-B", "-m", "research.library", "sync", "--write", "--format", "json"]
    workers = [subprocess.Popen(cmd, cwd=repo, stdout=subprocess.PIPE) for _ in range(2)]
    results = [json.loads(w.communicate(timeout=40)[0]) for w in workers]
    assert sum(bool(r["result"]["written"]) for r in results) == 1
    assert all(w.returncode == 0 or (w.returncode == 1 and "SYNC_CONFLICT" in str(r["issues"]))
               for w, r in zip(workers, results))
    cli("sync", "--check")


def interrupt(repo):
    script = """
from research.library import sync, __main__
import os
original = os.replace
def stop(src, dst):
    original(src, dst)
    if str(dst).endswith('/research/index.html'):
        os._exit(86)
os.replace = stop
raise SystemExit(__main__.main(['sync','--write']))
"""
    assert subprocess.run([sys.executable, "-B", "-c", script], cwd=repo).returncode == 86


def test_interrupted_sync_rebuild(repo, cli):
    interrupt(repo)
    doc = cli("sync", "--check", code=3)
    assert "SYNC_INTERRUPTED" in str(doc["issues"])
    readme = repo / "research/README.md"
    readme.write_text(readme.read_text() + "\n中断后人工说明\n")
    script = "from research import manage as m; print(m.run(m.EXPERIMENTS/'E-S3-011-003','test')['run'])"
    rid = subprocess.check_output([sys.executable, "-B", "-c", script], cwd=repo, text=True).strip()
    cli("sync", "--write")
    assert (repo / "research/experiments/E-S3-011-003/runs" / rid / "result.json").is_file()
    assert rid in (repo / "research/index.html").read_text()
    cli("sync", "--check")
    assert "中断后人工说明" in readme.read_text()
    assert "中断后人工说明" in (repo / "research/index.html").read_text()


def test_interrupted_unknown_edit(repo, cli):
    interrupt(repo)
    page = repo / "research/index.html"
    page.write_text("中断后修改了首页")
    cli("sync", "--write", code=1)
    assert page.read_text() == "中断后修改了首页"


def test_recovery_keeps_original_rollback_point(repo, cli):
    from research.library.sync import restore

    originals = {name: (repo / name).read_bytes() for name in
                 ("research/index.html", "research/interactive/index.html", "research/README.md")}
    interrupt(repo)
    assert "SYNC_INTERRUPTED" in str(cli("doctor")["issues"])
    cli("sync", "--write")
    restore(repo)
    for name, data in originals.items():
        assert (repo / name).read_bytes() == data
    assert not (repo / "research/generated/view.json").exists()


def test_65_only_superseded_backups(repo, cli, monkeypatch):
    from research.library import sync
    from research.library.__main__ import options, run
    sync_root = repo / "research/.sync"
    guide = repo / "research/GUIDE.md"
    page = repo / "research/index.html"
    from research.library import __main__

    with monkeypatch.context() as patch:
        patch.setattr(__main__, "ROOT", repo)
        for n in range(20):
            before = page.read_bytes()
            guide.write_text(guide.read_text() + f"\n第 {n} 次编辑\n")
            assert run(options(["sync", "--write"]))[3] == 0
            assert len(list(sync_root.glob("batch-*"))) == 1
    sync.restore(repo)
    assert page.read_bytes() == before
    cli("sync", "--write")
    name = json.loads((sync_root / "previous.json").read_text())["directory"]
    unknown = sync_root / name / "manual.txt"
    unknown.write_text("keep")
    guide.write_text(guide.read_text() + "\n另一次编辑")
    assert "SYNC_BACKUP" in str(cli("sync", "--write")["issues"])
    assert unknown.read_text() == "keep"


def test_66_minimal_theory_and_rebuild(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S1-001*.md"))
    topic.write_text(topic.read_text() + "\n## 当前交接\n\n- 下一步：检查阶段边界\n")
    assert "检查阶段边界" in cli("handoff", "R-S1-001")["result"]["next"]
    cli("sync", "--write")
    pages = [repo / "research" / p for p in ["index.html", "interactive/index.html"]]
    before = [p.read_bytes() for p in pages]
    for p in pages:
        p.unlink()
    cli("sync", "--write")
    assert [p.read_bytes() for p in pages] == before
    assert not any((repo / "research" / name).exists() for name in ["work", "usage", "reviews"])
