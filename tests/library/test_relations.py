from pathlib import Path

S3 = Path("research/datasets/DS-S345-001")


def test_real_tables_and_relations(cli):
    doc = cli("doctor")
    coverage = doc["coverage"]
    assert coverage["tables"]["checked"] == 35 and coverage["tables"]["rows"] == 937
    assert coverage["cross_table"]["checked"] == 1
    assert "430 段首次可比" in coverage["cross_table"]["result"]
    assert coverage["relations"]["shared_experiments"] == 5
    assert coverage["relations"]["decision_dependencies_only"] == 14
    assert not [i for i in doc["issues"] if i["code"].startswith("LINK_")]


def test_missing_table_and_duplicate_key(repo, cli):
    (repo / S3 / "windows.csv").unlink()
    cases = repo / S3 / "pressure.csv"
    lines = cases.read_bytes().splitlines(keepends=True)
    lines[2] = lines[1]
    cases.write_bytes(b"".join(lines))
    doc = cli("doctor", code=1)
    missing = next(i for i in doc["issues"] if i["code"] == "DATASET_FILE"
                   and i["path"].endswith("windows.csv"))
    assert missing["scope"] == ["R-S3-011", "R-S4-002"]
    assert any(i["code"] == "TABLE_KEYS" for i in doc["issues"])
    assert doc["coverage"]["cross_table"]["skipped"]


def test_changed_reference_and_script_not_executed(repo, cli):
    runner = repo / S3 / "verify.py"
    runner.write_text("raise RuntimeError('untrusted')")
    doc = cli("doctor")
    assert doc["coverage"]["cross_table"]["skipped"] == 1
    assert any(i["code"] == "REFERENCE_DRIFT" and i["path"].endswith("verify.py") for i in doc["issues"])


def test_approval_requires_own_scope(repo, cli):
    path = next(repo.glob("research/topics/*/R-S3-011*.md"))
    path.write_text(path.read_text().replace("decision_status: 未决定", "decision_status: 用户采纳"))
    assert "UNSUPPORTED_ADOPTION" in {i["code"] for i in cli("doctor", code=1)["issues"]}
    dec = next(repo.glob("research/decisions/D-S3-003*.md"))
    dec.unlink()
    assert any(i["code"] == "DECISION_MISSING" and i["subject"] == "R-S3-011"
               for i in cli("doctor", code=1)["issues"])


def test_broken_target_and_anchor(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    topic.write_text(topic.read_text().replace("E-S3-011-003]", "E-S3-011-099]", 1)
                     + "\n[失效](gone.csv) · [章节](../../../docs/entry-sop.md#缺失)\n")
    issues = cli("doctor", code=1)["issues"]
    assert {"EXPERIMENT_MISSING", "LINK_TARGET", "LINK_ANCHOR"} <= {i["code"] for i in issues}
    assert all(i["path"].endswith(topic.name) for i in issues if i["code"].startswith("LINK_"))


def test_historical_table_failure_is_local(repo, cli):
    (repo / S3 / "windows.csv").unlink()
    assert cli("handoff", "R-S5-002")["result"]["matched"]
    assert cli("handoff", "R-S4-002", code=1)["result"]["matched"]


def test_display_alias_cannot_promote_research(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    topic.write_text(topic.read_text().replace("decision_status: 未决定", "decision_status: 已采纳"))
    report = cli("handoff", "R-S3-011", code=1)
    assert report["result"]["states"]["decision_status"] == "采纳依据待核实"
    assert any(i["code"] == "UNSUPPORTED_ADOPTION" for i in report["issues"])


def test_bad_nested_fields_do_not_crash(repo, cli):
    import json
    path = repo / S3 / "dataset.json"
    doc = json.loads(path.read_text())
    for attr in ["key", "topics"]:
        modified = json.loads(json.dumps(doc))
        modified["tables"]["windows.csv"][attr] = None
        path.write_text(json.dumps(modified))
        assert "INVALID_RECORD" in {i["code"] for i in cli("doctor", code=1)["issues"]}
    doc["parent"] = {}
    path.write_text(json.dumps(doc))
    assert "INVALID_RECORD" in {i["code"] for i in cli("doctor", code=1)["issues"]}


def test_schedule_only_does_not_approve_trading_parameters(repo, cli):
    path = next(repo.glob("research/topics/*/R-S5-004*.md"))
    path.write_text(path.read_text().replace("decision_status: 未决定", "decision_status: 用户采纳"))
    info = cli("handoff", "R-S5-004", code=1)
    assert info["result"]["states"]["decision_status"] == "采纳依据待核实"
    assert "UNSUPPORTED_ADOPTION" in {i["code"] for i in info["issues"]}


def test_duplicate_decision_never_grants_approval(repo, cli):
    original = next(repo.glob("research/decisions/D-S3-001*.md"))
    original.with_name("D-S3-001-zzcopy.md").write_text(
        original.read_text().replace("status: 已生效", "status: 作废")
    )
    report = cli("handoff", "R-S3-001", code=1)
    assert report["result"]["states"]["decision_status"] == "采纳依据待核实"
    assert any(i["code"] == "DUPLICATE_ID" for i in report["issues"])
