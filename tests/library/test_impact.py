"""P0 A21–A23。影响按已记录路径和用途区分。"""
from research.library import impact, scan

ENTRIES = "research/step3_confirmation/entries.csv"
WINDOW = "research/step3_confirmation/window.py"


def test_input_roles_and_provenance(cli, repo):
    result = cli("impact", ENTRIES)["result"]
    direct = result["direct"]
    assert direct["sealed.archive"] == ["E-S3-011-001"]
    assert direct["dataset.reference"] == ["DS-S012-001", "DS-S345-001"]
    assert direct["topic.calculation"] == ["R-S1-003", "R-S3-011", "R-S4-002", "R-S5-004"]
    assert {id.split("/")[0] for id in direct["run.reference"]} == {"E-S3-011-002"}
    assert {id.split("/")[0] for id in direct["run.dataset"]} == {"E-S3-011-003"}
    assert result["indirect"]["experiment.run"] == ["E-S3-011-002", "E-S3-011-003"]
    assert any(p["nodes"] == [ENTRIES, direct["run.dataset"][0], "E-S3-011-003", "R-S3-011"]
               for p in result["paths"])
    for path in result["paths"]:
        assert path["action"] and path["nodes"][0] == ENTRIES
        for edge in path["edges"]:
            assert (repo/edge["source_path"]).is_file()
            assert edge["field"] and edge["role"]


def test_window_and_report_versions(cli, repo):
    for path, role, count in [(WINDOW, "calculation", 4), ("research/step3_cases/report.py", "presentation", 2)]:
        file = repo/path
        with file.open("a") as stream:
            stream.write("\n# review\n")
        result = cli("impact", path)["result"]
        assert len(result["direct"]["run."+role]) == count
        if role == "calculation":
            assert len(result["direct"]["topic.calculation"]) == 6
        else:
            assert "run.calculation" not in result["direct"]
            assert result["indirect"]["experiment.run"] == ["E-S3-011-003"]


def test_broad_and_narrow_roles(repo):
    c = scan.scan(repo)
    assert len(impact.impact(c, "docs/entry-sop.md")["direct"]["topic.theory"]) == 22
    direct = impact.impact(c, "D-S3-003")["direct"]
    assert direct["decision.topics"] == ["R-S3-003", "R-S3-004"]
    assert direct["topic.decision"] == ["R-S3-003", "R-S3-004", "R-S3-011"]
    direct = impact.impact(c, "src/exit_engine.py")["direct"]
    assert {row.split("/")[0] for row in direct["run.rebuild"]} == {"E-S3-011-002", "E-S3-011-003"}
    assert {row.split("/")[0] for row in direct["run.calculation"]} == {"E-EXIT-001-001"}
    assert len(impact.impact(c, "DS-S345-001")["direct"]["topic.calculation"]) == 11
    narrow = impact.impact(c, "research/datasets/DS-S345-001/windows.csv")
    assert narrow["direct"]["table.topics"] == ["R-S3-011", "R-S4-002"]
    assert "R-S5-002" not in str(narrow["indirect"])


def test_object_queries_and_unknown(repo, cli):
    c = scan.scan(repo)
    latest = c.experiments["E-S3-011-003"]["runs"][-1]
    for key in ("R-S3-011", "E-S3-011-003", "E-S3-011-003/"+latest):
        result = impact.impact(c, key)
        assert result["matched"] and key in impact.render(result)
    assert not cli("impact", "missing-x", code=2)["result"]["matched"]


def test_invalid_declaration_does_not_hide_other_paths(repo):
    c = scan.scan(repo)
    ds = c.datasets["DS-S345-001"]
    ds["tables"]["windows.csv"] = []
    ds["parent"] = {}
    assert len(impact.impact(c, WINDOW)["direct"]["run.calculation"]) == 4
