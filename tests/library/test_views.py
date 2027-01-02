"""离线快照只作对照，不能作为交接的事实来源。"""

import json

import pytest


def edit_archive(repo, edit):
    page = repo / "research/index.html"
    prefix, data = page.read_text().split('id="archive">', 1)
    data, suffix = data.split("</script>", 1)
    archive = json.loads(data)
    edit(archive)
    page.write_text(prefix + 'id="archive">' + json.dumps(archive, ensure_ascii=False) + "</script>" + suffix)


def test_stale_snapshot(cli):
    report = cli("doctor")
    home = report["result"]["home"]
    assert report["coverage"]["views"]["checked"] == 2
    assert home["missing_experiments"] == ["E-S3-011-003"]
    assert home["missing_runs"] == ["RUN-20261230T073454274057Z", "RUN-20261230T073500708828Z"]
    assert home["missing_gallery"] == [
        "experiments/E-S3-011-003/runs/RUN-20261230T073454274057Z/comparison.html"
    ]
    assert home["missing_topics"] == home["extra_topics"] == []
    assert home["missing_decisions"] == []
    assert set(home["changed_documents"]) == {"R-S3-011", "R-S3-004", "research/README.md"}
    assert not home["changed_fields"]  # 已采纳、用户采纳含义相同
    missing = [i for i in report["issues"] if i["code"] == "VIEW_MISSING_RUNS"]
    assert len(missing) == 2 and all("E-S3-011-003" in i["scope"] for i in missing)
    assert not any(i["code"].startswith("GALLERY_") for i in report["issues"])
    assert all("运行" in i["message"] for i in missing)


@pytest.mark.parametrize("bad_page, code", [(None, "HOME_MISSING"), ("<body/>", "HOME_INVALID")])
def test_handoff_without_snapshot(repo, cli, bad_page, code):
    path = repo / "research/index.html"
    if bad_page is None:
        path.unlink()
    else:
        path.write_text(bad_page)
    report = cli("doctor")
    assert any(x["code"] == code and x["level"] == "view" for x in report["issues"])
    assert report["coverage"]["views"]["failed"] == 1
    assert cli("handoff", "R-S3-011")["result"]["topic"]["id"] == "R-S3-011"


def test_display_fields_same_date(repo, cli):
    def change(data):
        next(t for t in data["topics"] if t["rid"] == "R-S0-001")["review"] = "未决定"
        data["experiments"][0]["spec"]["question"] = "错误展示"
        next(t for t in data["docs"] if t["id"] == "window")["html"] += "<p>错误正文</p>"
        data["experiments"][1]["runs"], data["experiments"][0]["runs"] = (
            data["experiments"][0]["runs"], data["experiments"][1]["runs"]
        )

    edit_archive(repo, change)
    home = cli("doctor")["result"]["home"]
    assert "decision_status" in home["changed_fields"]["R-S0-001"]
    assert "spec.question" in home["changed_fields"]["E-S3-011-002"]
    assert "R-S3-001" in home["changed_documents"]
    assert "runs" in home["changed_fields"]["E-EXIT-001-001"]


def test_gallery_reconciles_actual_files(repo, cli):
    gallery = repo / "research/interactive/index.html"
    gallery.write_text(gallery.read_text().replace('href="lc-swing-points.html"', 'href="absent.html"'))
    issues = cli("doctor")["issues"]
    assert any(i["code"] == "GALLERY_LINK" and "absent.html" in i["subject"] for i in issues)
    assert any(i["code"] == "GALLERY_OMISSION" and "lc-swing-points" in i["subject"] for i in issues)


def preview(repo):
    from research.library.render import render
    from research.library.scan import scan
    files = render(scan(repo))
    text = files["research/index.html"].decode()
    data = json.loads(text.split('id="archive">', 1)[1].split("</script>", 1)[0])
    return files, data


def test_migrate_views(repo):
    files, data = preview(repo)
    assert len(data["topics"]) == 24 and sum(bool(t.get("rid")) for t in data["topics"]) == 23
    assert any(t["title"] == "账户收益与验证" for t in data["topics"])
    assert len([d for d in data["docs"] if d["id"].startswith("d-")]) == 11
    assert len(data["experiments"]) == 4 and sum(len(e["runs"]) for e in data["experiments"]) == 8
    assert len(data["gallery"]) == 12
    assert len(data["cases"]) == 96 and len([r for r in data["cases"] if r[4] == "extra"]) == 2
    assert len(data["params"]) == 25
    assert any(t["id"] == "turn" and "25 段" in t["summary"] for t in data["topics"])
    assert any(d["id"] == "s197" and "板块" in d["html"] for d in data["docs"])
    assert "E-S3-011-003" in files["research/README.md"].decode()
    for g in data["gallery"]:
        assert (repo / "research" / g["url"]).is_file()
        assert g["url"].split("/")[-1] in files["research/interactive/index.html"].decode()
    cases = next(e for e in data["experiments"] if e["id"] == "E-S3-011-003")
    assert ["分形组合", 25] in cases["stats"]
    assert ["分歧时点", 30] in cases["stats"] and ["去重配对", 32] in cases["stats"]
    for e in data["experiments"]:
        for r in e["runs"]:
            for name in r["outputs"]:
                assert (repo / "research/experiments" / e["id"] / "runs" / r["evidence"] / name).is_file()


def test_cases_and_unknown():
    from research.library.adapters import metrics
    assert metrics("step3_cases", {"slot_count": 30, "unique_pairs": 32}) == [
        ("分歧时点", 30), ("去重配对", 32)
    ]
    assert metrics("new_engine", {}) == []


def test_generic_and_untrusted_text(repo, cli):
    exp = repo / "research/experiments/E-X-001"
    exp.mkdir()
    spec = json.loads((exp.parent / "E-S3-011-003/experiment.json").read_text())
    question = '引号 " </script><script>window.pwned=1</script><img src=x onerror=alert(1)>'
    spec.update(experiment_id=exp.name, engine="new_engine", question=question)
    (exp / "experiment.json").write_text(json.dumps(spec))
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    topic.write_text(topic.read_text().replace("experiments: [", "experiments: [E-X-001, ") + "\n" + question)
    files, data = preview(repo)
    card = next(e for e in data["experiments"] if e["id"] == exp.name)
    assert card["spec"]["question"] == question and card["files"] and not card["runs"]
    assert card["stats"] == [] and "未验证" in card["status"]
    assert b"<script>window.pwned" not in files["research/index.html"]
    assert "&lt;script&gt;" in next(d["html"] for d in data["docs"] if d["id"] == "turn")
    cli("sync", "--write")
    cli("sync", "--check")


def test_new_topic_shared_experiment_and_repeat(repo, cli):
    import subprocess
    import sys

    source = next(repo.glob("research/topics/*/R-S3-011*.md"))
    header = source.read_text().split("---")[1].replace("R-S3-011", "R-S3-099")
    header = header.replace("E-S3-011-001, E-S3-011-002, ", "")
    topic = source.with_name("R-S3-099-other.md")
    topic.write_text(f"---{header}---\n## 当前交接\n\n- 已完成：新增可搜索记录\n- 下一步：复查新证据\n")
    eid = "E-S3-011-003"
    previous = "RUN-20261230T073454274057Z"
    command = [sys.executable, "-B", "-m", "research.manage", "run", eid, "local", "--compare", previous]
    done = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=60, check=True)
    assert not done.stderr
    rid = json.loads(done.stdout)[eid]["run"]
    data = json.loads((repo / "research/index.html").read_text().split('id="archive">')[1].split("</script>")[0])
    card = next(t for t in data["topics"] if t.get("rid") == "R-S3-099")
    assert "新增可搜索记录" in card["summary"] and card["experiments"] == [eid] and rid not in card["pending"]
    assert len(data["gallery"]) == 12
    assert sum(len(e["runs"]) for e in data["experiments"]) == 9
    assert cli("doctor")["result"]["home"]["topics"] == [24, 24]
    cli("sync", "--check")


def test_83_84_ten_identical_repeats_no_manual_bookkeeping(repo, cli):
    import subprocess
    import sys
    eid = "E-EXIT-001-001"
    topic = next(repo.glob("research/topics/exit/R-EXIT-001*.md"))
    original = topic.read_bytes()
    code = f"""
from research import manage
d = manage.EXPERIMENTS / '{eid}'
base = sorted((d/'runs').iterdir())[0].name
for n in range(10):
    manage.run(d, '复算', base if n % 2 else None)
"""
    subprocess.run([sys.executable, "-B", "-c", code], cwd=repo, check=True, timeout=90)
    cli("sync", "--write")
    result = cli("handoff", "R-EXIT-001")["result"]
    assert len(result["evidence"]) == 12 and result["pending"] == []
    assert topic.read_bytes() == original and not (repo / "research/usage").exists()
    assert not next(t for t in preview(repo)[1]["topics"] if t.get("rid") == "R-EXIT-001")["pending"]
    from research.library import scan, handoff
    c = scan.scan(repo)
    first, *_, last = c.experiments[eid]["runs"]
    c.runs[eid, last]["outputs"]["comparison.html"] = "a"*64
    assert not handoff.pending(c, eid)
    c.runs[eid, last]["outputs"]["trades.csv"] = "b"*64
    assert handoff.pending(c, eid) == [last]
    c.topics["R-EXIT-001"]["body"] = "待评价。"
    assert handoff.pending(c, eid) == [first, last]
