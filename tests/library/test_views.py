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
