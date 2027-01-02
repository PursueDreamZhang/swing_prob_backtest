"""P2 A42–A45 在独立副本验证复核、依赖、正文并发和决定范围。"""

import hashlib
import json
import subprocess
import sys

TOPIC = "R-S3-011"
WINDOW = "research/step3_confirmation/window.py"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_version_bound_review():
    from research.library.reviews import covers
    change = dict(subject=TOPIC, role="run.calculation", before_digest="v1", after_digest="v2")
    record = dict(change, outcome="一致")
    assert covers(record, change, True)
    assert not covers(record, dict(change, after_digest="v3"), True)
    assert not covers(record, dict(change, role="run.rebuild"), True)
    assert not covers(record, change, False)


def test_reopen_on_change_or_missing_evidence(repo, cli):
    source = repo / WINDOW
    prior = digest(source)
    source.write_text(source.read_text() + "\n# v2\n")
    changes = cli("doctor")["result"]["changes"]
    matches = [ch for ch in changes if ch["path"] == WINDOW and ch["role"] == "run.calculation"]
    assert len(matches) == 4
    target = matches[0]
    assert target["before_digest"] == prior and target["after_digest"] == digest(source)
    proof = repo / "research/reviews" / TOPIC / "proof.md"
    proof.parent.mkdir(parents=True)
    proof.write_text("核对依据")
    record = {k: target[k] for k in ("subject", "role", "before_digest", "after_digest", "path")}
    record.update(reviewer="甲", reviewed_at="2026-12-31T12:00:00Z", outcome="一致", method="逐行对照",
                  limitations="仅此输入", evidence_refs={str(proof.relative_to(repo)): digest(proof)})
    proof.with_suffix(".json").write_text(json.dumps(record))

    def closed():
        report = cli("doctor")
        assert WINDOW in str(report["result"]["drift"])
        return [v for v in report["result"]["changes"] if v["closed"]]

    assert [x["subject"] for x in closed()] == [target["subject"]]
    assert "逐行对照" in str(cli("handoff", TOPIC)["result"]["reviews"])
    source.write_text(source.read_text() + "# v3")
    assert not closed()
    source.write_text(source.read_text()[:-4])
    assert closed()
    proof.write_text("被修改")
    assert not closed()
    proof.unlink()
    assert not closed()
    assert "REVIEW_EVIDENCE" in str(cli("doctor")["issues"])


def test_multilevel_roles_and_cycles(repo, cli):
    source = repo / "research/datasets/DS-S3-011-001/dataset.json"
    graph = cli("impact", "DS-S3-011-001")["result"]
    assert any(p["nodes"][:3] == ["DS-S3-011-001", "DS-S3-011-002", "DS-S3-011-003"]
               and p["nodes"][-1] == TOPIC and not p["recompute"] for p in graph["paths"])
    paths = cli("impact", WINDOW)["result"]["paths"]
    assert any(p["other_sources"] > 0 for p in paths)
    assert not any(p["recompute"] for p in paths)
    (repo / WINDOW).write_text((repo / WINDOW).read_text() + "\n")
    assert any(p["recompute"] and p["nodes"][-1] == TOPIC for p in cli("impact", WINDOW)["result"]["paths"])
    doc = json.loads(source.read_text())
    doc["parent"] = "DS-S3-011-003"
    source.write_text(json.dumps(doc))
    assert "DATASET_CYCLE" in str(cli("doctor", code=1)["issues"])


def test_theory_links_are_not_calculation_cycles(repo, cli):
    for key, other in [(TOPIC, "R-S3-004"), ("R-S3-004", TOPIC)]:
        f = next(repo.glob(f"research/topics/*/{key}*.md"))
        f.write_text(f.read_text().replace("theory: [", f"theory: [{other}, "))
    paths = cli("impact", TOPIC)["result"]["paths"]
    assert any(x["nodes"] == [TOPIC, "R-S3-004"] for x in paths)
    assert all(len(p["nodes"]) == len(set(p["nodes"])) for p in paths)


def test_parallel_work_and_conflicting_drafts(repo, cli):
    topic = next(repo.glob(f"research/topics/*/{TOPIC}*.md"))
    original = topic.read_text()
    a, b = [cli("work", "start", TOPIC, "--owner", owner, "--goal", "核对转向")["result"]["id"]
            for owner in ("甲", "乙")]
    assert a != b
    first = "E-S3-011-002"
    second = "E-S3-011-003"
    # 两个独立进程仅向临时副本添加 RUN，每人使用自己的实验。
    script = ("from research import manage as m; import sys; "
              "print(m.run(m.EXPERIMENTS / sys.argv[1], 'collaboration')['run'])")
    jobs = [subprocess.Popen([sys.executable, "-B", "-c", script, exp], cwd=repo,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for exp in (first, second)]
    runs = [job.communicate(timeout=60) for job in jobs]
    assert all(job.returncode == 0 for job in jobs), runs
    cli("work", "save", TOPIC, b, "--status", "暂停", "--experiment", second, "--next", "补反例")
    handoff = cli("handoff", TOPIC)
    assert len(handoff["result"]["work"]) == 2
    assert "补反例" in str(handoff["result"]["work"])
    assert "PARALLEL_WORK" in str(handoff["issues"])
    for ident, exp, owner, code in ((a, first, "甲", 0), (b, second, "乙", 1)):
        path = repo / f"{owner}.md"
        path.write_text(original + f"\n{owner}的草稿\n")
        cli("work", "save", TOPIC, ident, "--experiment", exp, "--draft", path.name, "--status", "完成", code=code)
        path.unlink()
    assert topic.read_text() == original + "\n甲的草稿\n"
    report = cli("handoff", TOPIC)["result"]
    assert {r["owner"] for r in report["work"]} == {"甲", "乙"}
    conflict = next(r for r in report["work"] if r["id"] == b)
    assert conflict["status"] == "中断待核对" and second in conflict["experiments"]
    assert "乙的草稿" in (repo / conflict["draft"]).read_text()
    for (rid, _), exp in zip(runs, (first, second)):
        assert (repo / "research/experiments" / exp / "runs" / rid.strip() / "result.json").is_file()
        assert any(e["id"] == rid.strip() and e["experiment"] == exp for e in report["evidence"])


def decision(repo, key, *, status="已生效", supersedes=(), scope="窗口"):
    path = repo / f"research/decisions/{key}-extra.md"
    text = next(repo.glob("research/decisions/D-S3-003-*.md")).read_text()
    text = text.replace("id: D-S3-003", f"id: {key}").replace("status: 已生效", f"status: {status}")
    text = text.replace("topics: [R-S3-003, R-S3-004]", f"topics: [{TOPIC}]")
    text = text.replace("\n---\n\n#", f"\ndecision_type: 交易规则\neffective_refs: [docs/entry-sop.md]\napplies_to: [{TOPIC}#{scope}]\nsupersedes: {json.dumps(supersedes)}\n---\n\n#")
    path.write_text(text)
    return path


def test_decisions_scope_conflict_chain_and_pending(repo, cli):
    for key in ("D-S3-101", "D-S3-102"):
        decision(repo, key)
    decision(repo, "D-S3-103", status="待同步", supersedes=["D-S3-102"])
    result = cli("handoff", TOPIC)["result"]
    assert set(result["decision_groups"]["conflicts"]) == {"D-S3-101", "D-S3-102"}
    assert result["decision_groups"]["pending"] == ["D-S3-103"]
    assert result["states"]["decision_status"] == "决定冲突待核对"
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    topic.write_text(topic.read_text().replace("decision_status: 未决定", "decision_status: 用户采纳")
                     .replace("decision: [", "decision: [D-S3-102, "))
    decision(repo, "D-S3-102", supersedes=["D-S3-101"])
    groups = cli("handoff", TOPIC)["result"]["decision_groups"]
    assert not groups["conflicts"] and groups["superseded"] == ["D-S3-101"]
    assert "D-S3-102" in groups["active"] and "D-S3-103" not in groups["active"]
    decision(repo, "D-S3-101", supersedes=["D-S3-102"])
    assert "DECISION_CYCLE" in str(cli("doctor", code=1)["issues"])


def test_schedule_only(cli):
    report = cli("handoff", "R-S5-004")["result"]
    assert report["decision_groups"]["schedule"] == ["D-S5-001"]
    assert "D-S5-001" not in report["decision_groups"]["active"]
    assert report["states"]["decision_status"] == "未决定"


def test_concurrent_save_keeps_both_drafts(repo, cli):
    topic = next(repo.glob(f"research/topics/*/{TOPIC}*.md"))
    original = topic.read_text()
    ids = [cli("work", "start", TOPIC, "--owner", owner, "--goal", "同时提交")["result"]["id"]
           for owner in ("甲", "乙")]
    jobs = []
    for ident in ids:
        draft = repo / (ident + ".md")
        draft.write_text(original + ident)
        cmd = [sys.executable, "-B", "-m", "research.library", "work", "save", TOPIC, ident,
               "--status", "完成", "--draft", draft.name, "--format", "json"]
        jobs.append(subprocess.Popen(cmd, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    reports = [json.loads(job.communicate(timeout=60)[0])["result"] for job in jobs]
    assert sorted(job.returncode for job in jobs) == [0, 1]
    for row in reports:
        assert (repo / row["draft"]).read_text() == original + row["id"]
        if row["status"] == "完成":
            assert topic.read_text() == original + row["id"]
        else:
            assert all(ident in row["diff"] for ident in ids)


def test_shared_upstream_only_recomputes_actual_input(repo, cli):
    path = "research/datasets/DS-S3-011-001/pushes.csv"
    file = repo / path
    file.write_bytes(file.read_bytes() + b"\n")
    graph = cli("impact", path, code=1)["result"]
    recalculations = [p for p in graph["paths"] if p["recompute"]]
    assert recalculations and all(p["nodes"][1].startswith("E-S3-011-002/") for p in recalculations)
    assert any("DS-S3-011-003" in p["nodes"] and not p["recompute"] for p in graph["paths"])


def test_review_and_usage_history_are_append_only(repo, cli):
    folder = repo / "research/usage/evidence"
    folder.mkdir(parents=True)
    (folder / "before.json").write_text("{}")
    directory = repo / "research/reviews" / TOPIC
    directory.mkdir(parents=True)
    source = repo / WINDOW
    old = digest(source)
    source.write_text(source.read_text() + "\n")
    change = next(v for v in cli("doctor")["result"]["changes"] if v["path"] == WINDOW)
    assert change["before_digest"] == old
    proof = directory / "check.json"
    proof.write_text(json.dumps(dict(change, reviewer="甲", reviewed_at="2026-12-31T12:00:00Z", outcome="一致",
                                     method="逐项核对", limitations="仅本版",
                                     evidence_refs={"research/usage/evidence/before.json": digest(folder/"before.json")})))
    subprocess.run(["git", "add", "research/usage", "research/reviews"], check=True, cwd=repo)
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                    "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "evidence"], check=True, cwd=repo)
    proof.write_text(proof.read_text() + "\n")
    (folder / "before.json").unlink()
    report = cli("doctor", code=1)
    assert {"HISTORICAL_MISSING", "HISTORICAL_OVERWRITE"} <= {i["code"] for i in report["issues"]}
    assert not any(r["closed"] for r in report["result"]["changes"])


def test_55_disagreement_needs_explicit_resolution(repo, cli):
    src = repo / WINDOW
    src.write_text(src.read_text() + "\n")
    folder = repo / "research/reviews" / TOPIC
    folder.mkdir(parents=True)
    change = next(x for x in cli("doctor")["result"]["changes"] if x["path"] == WINDOW)

    def append(name, outcome, resolves=()):
        proof = folder / (name + ".md")
        proof.write_text(outcome)
        row = dict(change, outcome=outcome, method="复核", limitations="本版本", reviewer=name,
                   reviewed_at="2027-01-01T12:0" + str(ord(name)-97) + ":00Z", evidence_refs={str(proof.relative_to(repo)): digest(proof)},
                   resolves=resolves)
        (folder / (name + ".json")).write_text(json.dumps(row))

    def status():
        return next(x for x in cli("doctor")["result"]["changes"] if x["subject"] == change["subject"]
                    and x["path"] == WINDOW)
    for a, b in [("一致", "存在差异"), ("存在差异", "一致"), ("一致", "无法验证")]:
        append("a", a)
        append("b", b)
        check = status()
        assert not check["closed"] and len(check["reviews"]) == 2
    append("b", "存在差异")
    assert "复核结论冲突" in str(cli("handoff", TOPIC)["issues"])
    cli("sync", "--write")
    assert "复核结论冲突" in (repo / "research/index.html").read_text()
    append("c", "一致", ["b.json"])
    assert not status()["closed"]
    append("c", "一致", ["a.json", "b.json"])
    assert status()["closed"]
    (folder / "c.md").unlink()
    assert not status()["closed"]


def test_56_l4_header_is_not_proof(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    topic.write_text(topic.read_text().replace("reproduction: L3", "reproduction: L4"))
    result = cli("handoff", TOPIC, code=1)
    assert result["result"]["states"]["reproduction"] != "L4"
    assert "REPRODUCTION_UNVERIFIED" in str(result["issues"])
    cli("sync", "--write", code=1)
    cli("doctor", "--release", "--base", "HEAD", code=1)


def test_57_schedule_copy_and_real_decision(repo, cli):
    from pathlib import Path
    for key in ("R-S1-002", "R-S2-004"):
        assert cli("handoff", key)["result"]["states"]["decision_status"] == "未决定"
    orig = next(repo.glob("research/decisions/D-S5-001*.md"))
    orig.with_name("D-S5-099-copy.md").write_text(orig.read_text().replace("D-S5-001", "D-S5-099"))
    topic = next(repo.glob("research/topics/*/R-S5-004*.md"))
    raw = topic.read_text()
    topic.write_text(raw.replace("未决定", "用户采纳").replace("decision: [", "decision: [D-S5-099, "))
    assert "UNSUPPORTED_ADOPTION" in str(cli("handoff", "R-S5-004", code=1)["issues"])
    topic.write_text(raw)
    root = Path(__file__).resolve().parents[2]
    for pat in ("research/decisions/D-S3-004-*.md", "research/topics/*/R-S3-011-*.md",
                "docs/entry-sop.md", "docs/backtest-parameters.md"):
        source = next(root.glob(pat))
        target = repo / source.relative_to(root)
        target.write_bytes(source.read_bytes())
    assert cli("handoff", TOPIC)["result"]["states"]["decision_status"] == "用户采纳"
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    topic.write_text(topic.read_text().replace("decision_status: 用户采纳", "decision_status: 未决定"))
    assert "DECISION_STATE" in str(cli("handoff", TOPIC, code=1)["issues"])


def test_56_independent_evidence_and_scope(repo, cli):
    import sys
    eid = "E-EXIT-001-001"
    tid = "R-EXIT-001"
    folder = repo / "research/experiments" / eid / "runs"
    first = sorted(folder.iterdir())[0]
    baseline = json.loads((first / "result.json").read_text())
    cmd = [sys.executable, "-B", "-m", "research.manage", "run", eid, "fixture-B", "--compare", first.name]
    r = json.loads(subprocess.check_output(cmd, cwd=repo))[eid]
    topic = next(repo.glob("research/topics/*/R-EXIT-001-*.md"))
    topic.write_text(topic.read_text().replace("reproduction: L3", "reproduction: L4"))
    proof = repo / "research/reviews" / tid / "evidence.md"
    proof.parent.mkdir(parents=True)
    proof.write_text(f"隔离测试凭据，仅供构造场景 {eid} {first.name} {r['run']} fixture-B")
    row = dict(kind="reproduction", subject=eid, baseline_run=first.name, reproduction_run=r["run"],
               executor="fixture-B", reviewer="fixture-reviewer", reviewed_at="2027-01-02T00:00:00Z",
               independence_basis="隔离测试执行记录", input_digest=baseline["dataset_sha256"],
               comparison=r["matched"], limitations="仅当前实验",
               evidence_refs={str(proof.relative_to(repo)): digest(proof)})
    def record(**changes):
        proof.with_suffix(".json").write_text(json.dumps(dict(row, **changes)))
    for bad in [dict(executor=baseline["executor"]), dict(input_digest="a"*64), dict(independence_basis=""),
                dict(comparison={"calculation": False})]:
        record(**bad)
        assert cli("handoff", tid, code=1)["result"]["states"]["reproduction"] != "L4"
    record()
    assert cli("handoff", tid)["result"]["states"]["reproduction"] == "L4"
    cli("sync", "--write")
    proof.write_text("被改变")
    assert cli("handoff", tid, code=1)["result"]["states"]["reproduction"] != "L4"


def test_58_resolve_conflict_from_new_work(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    original = topic.read_text()

    def start(key=TOPIC):
        return cli("work", "start", key, "--owner", "测试", "--goal", "合并")["result"]["id"]

    old = start()
    topic.write_text(original + "\n甲\n")
    draft = repo / "new.md"
    draft.write_text(original + "\n乙\n")
    base = ("work", "save", TOPIC)
    done = ("--status", "完成", "--draft", "new.md")
    conflict = cli(*base, old, *done, code=1)["result"]
    backup = (repo / conflict["draft"]).read_bytes()
    merge = start()
    draft.write_text(original + "\n甲与乙\n")
    cli(*base, merge, *done, "--resolves", start("R-S1-001"), code=1)
    assert "WORK_UNFINISHED" in str(cli("handoff", TOPIC)["issues"])
    cli(*base, merge, *done, "--resolves", old)
    topic.write_text(topic.read_text() + "\n下一次编辑\n")
    r = cli("handoff", TOPIC)
    assert "WORK_UNFINISHED" not in str(r["issues"])
    assert next(w for w in r["result"]["work"] if w["id"] == old)["resolved_by"] == merge
    assert (repo / conflict["draft"]).read_bytes() == backup
    cli(*base, old, *done, code=1)


def test_59_validate_before_replacing(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    raw = topic.read_text()
    draft = repo / "candidate.md"
    ident = cli("work", "start", TOPIC, "--owner", "甲", "--goal", "检查草稿")["result"]["id"]
    save = ("work", "save", TOPIC, ident, "--status", "完成", "--draft", draft.name)
    for broken in (raw.replace("未决定", "用户采纳"), raw.replace("L3", "L4"),
                   raw + "\n[坏链接](missing.csv)", raw.replace("E-S3-011-003", "E-S3-999-000")):
        draft.write_text(broken)
        result = cli(*save, code=1)["result"]
        assert result["status"] != "完成" and (repo / result["draft"]).read_text() == broken
        assert topic.read_text() == raw
    next(repo.glob("research/experiments/E-EXIT-*/runs/*/trades.csv")).write_text("坏数据")
    draft.write_text(raw + "\n[研究索引](../../README.md)\n")
    assert cli(*save)["result"]["status"] == "完成"
    assert topic.read_bytes() == draft.read_bytes()
    cli("handoff", TOPIC)


def test_56_same_executor_and_partial_coverage(repo, cli):
    eid = "E-S3-011-003"
    original, other = sorted((repo / "research/experiments" / eid / "runs").iterdir())
    first = json.loads((original / "result.json").read_bytes())
    second = json.loads((other / "result.json").read_bytes())
    assert first["executor"] == second["executor"] and first["environment"] == second["environment"]
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    topic.write_text(topic.read_text().replace("reproduction: L3", "reproduction: L4"))
    proof = repo / "research/reviews" / TOPIC / "same.md"
    proof.parent.mkdir(parents=True)
    proof.write_text(f"{eid} {original.name} {other.name} {first['executor']}")
    row = dict(kind="reproduction", subject=eid, baseline_run=original.name, reproduction_run=other.name,
               executor=first["executor"], reviewer="fixture-reviewer", reviewed_at="2027-01-02T00:00:00Z",
               independence_basis="同一个人原样重复", input_digest=first["dataset_sha256"],
               comparison=second["matched"], limitations="局部实验",
               evidence_refs={str(proof.relative_to(repo)): digest(proof)})
    proof.with_suffix(".json").write_text(json.dumps(row))
    assert "独立执行者或独立环境" in str(cli("handoff", TOPIC, code=1)["issues"])

    cmd = [sys.executable, "-B", "-c",
           "from research import manage as m; print(m.run(m.EXPERIMENTS / "
           f"'{eid}', 'fixture-B', '{original.name}')['run'])"]
    rid = subprocess.check_output(cmd, cwd=repo, text=True).strip()
    proof.write_text(f"{eid} {original.name} {rid} fixture-B")
    row.update(executor="fixture-B", reproduction_run=rid, independence_basis="隔离测试",
               evidence_refs={str(proof.relative_to(repo)): digest(proof)})
    proof.with_suffix(".json").write_text(json.dumps(row))
    report = cli("handoff", TOPIC, code=1)
    missing = next(i["missing"] for i in report["issues"] if i["code"] == "REPRODUCTION_UNVERIFIED")
    assert missing == ["E-S3-011-002"]


def test_72_73_effect_requires_evidence_and_examples_remain_valid(repo, cli):
    key = "R-S0-001"
    topic = next(repo.glob(f"research/topics/*/{key}-*.md"))
    text = topic.read_text()
    assert cli("handoff", "R-S0-003")["result"]["states"]["reproduction"] == "L3"
    ident = cli("work", "start", key, "--owner", "甲", "--goal", "检查等级")["result"]["id"]
    for field, old, new in (("effect_validation", "过程指标", "独立样本外账户结果"),
                            ("effect_validation", "过程指标", "样本内账户结果"),
                            ("reproduction", "L2", "L3")):
        draft = text.replace(f"{field}: {old}", f"{field}: {new}")
        (repo / "draft.md").write_text(draft)
        cli("work", "save", key, ident, "--status", "完成", "--draft", "draft.md", code=1)
        assert topic.read_text() == text
        topic.write_text(draft)
        report = cli("handoff", key, code=1)
        assert report["result"]["states"][field] != new
        assert cli("doctor", code=1)["result"]["states"][key] == report["result"]["states"]
        topic.write_text(text)


def test_74_partial_replacement(repo, cli):
    a, b, d = "D-S3-101", "D-S3-102", "D-S3-103"
    path = decision(repo, a)
    path.write_text(path.read_text().replace(f"{TOPIC}#窗口]", f"{TOPIC}#窗口, {TOPIC}#价格]"))
    decision(repo, b, supersedes=[a])
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    topic.write_text(topic.read_text().replace("未决定", "用户采纳").replace("decision: [", f"decision: [{a}, "))
    result = cli("handoff", TOPIC)["result"]
    assert result["decision_groups"]["active"] == [a, b]
    assert result["decision_scopes"] == {"价格": [a], "窗口": [b]}
    decision(repo, d)
    result = cli("handoff", TOPIC)["result"]
    assert result["decision_groups"]["active"] == [a]
    assert result["decision_groups"]["conflicts"] == [b, d]
    assert result["decision_scopes"]["价格"] == [a]


def test_76_79_dependency_membership_and_review(repo, cli):
    module = "research/engines.py"
    report = cli("doctor")["result"]
    adds = [c for c in report["changes"] if c["path"] == module]
    assert len(adds) == 6 and all(c["before_digest"] is None for c in adds)
    graph = cli("impact", module)["result"]
    assert set(graph["direct"]["current.calculation"]) == {
        "E-EXIT-001-001", "E-S3-011-002", "E-S3-011-003"}
    assert "run.calculation" not in graph["direct"]
    proof = repo / "research/reviews/R-EXIT-001/proof.md"
    proof.parent.mkdir(parents=True)
    proof.write_text("仅覆盖这一个依赖变更")
    change = next(c for c in adds if c["subject"].startswith("E-EXIT-"))
    review = dict(change, reviewer="甲", method="对照", outcome="一致", limitations="仅本版",
                  reviewed_at="2027-01-01T00:00:00Z",
                  evidence_refs={str(proof.relative_to(repo)): digest(proof)})
    proof.with_suffix(".json").write_text(json.dumps(review))
    assert [c["subject"] for c in cli("doctor")["result"]["changes"] if c["closed"]] == [change["subject"]]
    (repo / module).write_text((repo / module).read_text() + "\n")
    assert not any(c["closed"] for c in cli("doctor")["result"]["changes"])
    manage = repo / "research/manage.py"
    manage.write_text(manage.read_text().replace('            "research/manage.py",', '')
                      .replace('"presentation": [', '"presentation": ["research/manage.py", '))
    delta = [c for c in cli("doctor")["result"]["changes"] if c["path"] == "research/manage.py"]
    assert {c["role"] for c in delta if c["after_digest"] is None} == {"dependency.calculation"}
    assert {c["role"] for c in delta if c["before_digest"] is None} == {"dependency.presentation"}


def test_85_interrupted_work_recovery(repo, cli):
    topic = next(repo.glob("research/topics/*/R-S3-011-*.md"))
    for phase in ("before", "after", "other"):
        ident = cli("work", "start", TOPIC, "--owner", "甲", "--goal", phase)["result"]["id"]
        draft = repo / "draft.md"
        raw = topic.read_text()
        draft.write_text(raw + f"\n{phase}\n")
        args = ["work", "save", TOPIC, ident, "--status", "完成"]
        inject = f"""
from research.library import work, __main__
import os
replace = work._replace
def stop(path, data):
    body = path.name == {topic.name!r}
    if body and {phase!r} == 'before':
        os._exit(77)
    replace(path, data)
    if body:
        os._exit(77)
work._replace = stop
raise SystemExit(__main__.main({args!r} + ['--draft', 'draft.md']))
"""
        proc = subprocess.run([sys.executable, "-B", "-c", inject], cwd=repo)
        assert proc.returncode == 77
        assert topic.read_text() == (raw if phase == "before" else draft.read_text())
        if phase == "other":
            topic.write_text("".join([raw, "\n独立修改\n"]))
        assert "WORK_INTERRUPTED" in str(cli("handoff", TOPIC)["issues"])
        before = topic.stat().st_mtime_ns
        result = cli(*args, code=1 if phase == "other" else 0)["result"]
        assert (repo / result["draft"]).read_bytes() == draft.read_bytes()
        if phase == "other":
            assert result["conflict"] and topic.read_text().endswith("独立修改\n")
        else:
            assert result["status"] == "完成" and topic.read_bytes() == draft.read_bytes()
        if phase != "before":
            assert before == topic.stat().st_mtime_ns
