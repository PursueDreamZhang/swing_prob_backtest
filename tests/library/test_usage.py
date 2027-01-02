"""P2 A46–A49 用真实旧推动和独立副本中的构造记录检查泄露边界。"""

import csv
import hashlib
import json

import pytest

EID = "E-S3-011-003"
QUESTION = "继续研究 Step 3 的板块转向确认问题"
SCOPE = ("contract_scope", "identity_keys", "signal_range")


def put(repo, name, value):
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False))
    return hashlib.sha256(target.read_bytes()).hexdigest()


def sample():
    return dict(dataset_id="DS-S3-011-099", experiment_id=EID, purpose="验证",
                contract_scope=["C2701"], warmup_from="20260515", signal_range=["20260701", "20260702"],
                identity_keys=[dict(inst="C2701", sg=1, b_day="20260629", b_60m_end="10:00", B="2225",
                                    e_day="20260630", e_30m_end="22:30", E="2257")],
                observed_to="20260703 15:00", known_at="20260703 09:30",
                revealed_at="2026-07-04T12:30:00+08:00", evidence_refs={})


def files(repo, row, **changes):
    validation(repo, row)
    keys = {k: row[k] for k in SCOPE}
    refs = row["evidence_refs"]
    path = row["source_ref"] = "research/usage/evidence/new-sample.json"
    refs[path] = put(repo, path, dict(dataset_id=row["dataset_id"], identity_keys=row["identity_keys"]))
    path = row["prior_record"] = "research/usage/evidence/prior.json"
    plan = dict(keys, candidates=["C2701", "CS2701"], visible_to="20260701 10:00", choice="C2701",
                reason="守住极值", rejected={"CS2701": "恢复慢"}, recorded_at="2026-07-04T10:00:00+08:00",
                unfinished_policy="观察期末单列")
    refs[path] = put(repo, path, dict(plan, **changes))
    path = row["scope_ref"] = "research/usage/evidence/scope.json"
    refs[path] = put(repo, path, dict(keys, observed_to=row["observed_to"], known_at=row["known_at"],
                                      revealed_at=row["revealed_at"], prior_digest=refs[row["prior_record"]]))


def inspect(repo, cli, row):
    put(repo, "research/usage/single.json", row)
    report = cli("handoff", QUESTION)
    return next(r for r in report["result"]["usage"] if r.get("record") == "research/usage/single.json")


def test_exposure():
    from research.library.usage import eligibility
    assert eligibility(True, True, True) == "已使用"
    assert eligibility(None, True, True) == "未知"
    assert eligibility(False, True, False) == "缺少事前记录"
    assert eligibility(False, True, True) == "可提交独立性复核"


def test_actual_push_ignores_pid_pair_and_dataset_number(repo, cli):
    row = sample()
    with (repo / "research/step3_confirmation/entries.csv").open(encoding="utf-8-sig") as stream:
        old = next(csv.DictReader(stream))
    key = {k: old[k] for k in row["identity_keys"][0]}
    key.update(pid=999999, pair="9/9", B="2225.00")
    row.update(contract_scope=["C2601"], signal_range=["20251125", "20251127"],
               warmup_from="20250102", identity_keys=[key])
    found = inspect(repo, cli, row)
    assert found["eligibility"] == "已使用" and "entries.csv" in str(found["matches"])
    assert "SAMPLE_USED" in str(cli("doctor")["issues"])
    key.update(pid=6, E="2260")
    assert inspect(repo, cli, row)["eligibility"] == "未知"


def test_missing_contract_or_key_warmup_and_unseen(repo, cli):
    row = sample()
    found = inspect(repo, cli, row)
    assert found["warmup_overlap"] and found["eligibility"] == "未知" and not found["matches"]
    for field in ("contract_scope", "identity_keys"):
        missing = dict(row, signal_range=["20260515", "20260517"], limitations="旧档案缺失", **{field: None})
        assert inspect(repo, cli, missing)["eligibility"] == "未知"
    previous = dict(row, purpose="探索", revealed_at="2026-07-03T13:00:00+08:00")
    put(repo, "research/usage/earlier.json", previous)
    assert inspect(repo, cli, row)["eligibility"] == "已使用"


def test_night_and_censored_calibration(repo, cli):
    from research.library.usage import trading_mark
    marks = ["20260701 15:00", "20260702 21:30", "20260702 00:30", "20260702 10:00"]
    assert sorted(reversed(marks), key=trading_mark) == marks
    row = dict(sample(), purpose="校准", observed_to="20260702 10:00")
    assert inspect(repo, cli, row)["calibration"] == "截止后才可知"
    row.update(known_at="20260702 00:30")
    assert inspect(repo, cli, row)["calibration"] == "截止时已可知"
    row.update(known_at=None, limitations="观察末尾仍持仓")
    files(repo, row)
    tail = inspect(repo, cli, row)
    assert tail["calibration"] == "未完结单列" and tail["unfinished_policy"] == "观察期末单列"
    assert inspect(repo, cli, dict(row, known_at="20260702 10:01"))["calibration"] == "截止后才可知"


@pytest.mark.parametrize(("override", "expected"), [
    ({"recorded_at": "2026-07-04T12:31:00+08:00"}, "缺少事前记录"),
    ({"rejected": {}}, "缺少事前记录"),
    ({"visible_to": "20260703 09:31"}, "缺少事前记录"),
    ({"choice": None, "rejected": {"C2701": "优势不明显", "CS2701": "恢复慢"}}, "可提交独立性复核"),
    ({}, "可提交独立性复核"),
])
def test_prereveal(repo, cli, override, expected):
    row = sample()
    files(repo, row, **override)
    assert inspect(repo, cli, row)["eligibility"] == expected
    assert inspect(repo, cli, dict(row, purpose="历史重放"))["eligibility"] == "已使用"


def test_evidence_must_match_scope_and_stay_available(repo, cli):
    row = sample()
    files(repo, row)
    row["identity_keys"][0]["B"] = "2210"
    assert inspect(repo, cli, row)["eligibility"] == "未知"
    files(repo, row)
    (repo / row["prior_record"]).write_text("{}")
    assert inspect(repo, cli, row)["eligibility"] != "可提交独立性复核"


def test_existing_exploration_is_visible(cli):
    usage = cli("doctor")["result"]["usage"]
    assert {u["dataset_id"] for u in usage} == {"DS-S3-011-001", "DS-S3-011-002", "DS-S3-011-003",
                                                 "DS-EXIT-001-001", "DS-S012-001", "DS-S345-001"}
    assert all(u["eligibility"] == "已使用" for u in usage)
    report = cli("handoff", QUESTION)["result"]
    by_id = {u["experiment_id"]: u for u in report["usage"]}
    assert by_id[EID]["distinct_keys"] == 654
    assert by_id[EID]["distinct_fills"] == 28
    assert by_id[EID]["signal_range"] == ["2025-04-07", "2026-06-04"]
    assert report["states"]["reproduction"] == "L3"


def test_same_split_and_reveal_time_binding(repo, cli):
    row = dict(sample(), split_id="同一批")
    files(repo, row)
    assert inspect(repo, cli, dict(row, revealed_at="2026-08-01T12:00:00+08:00"))["eligibility"] == "未知"
    put(repo, "research/usage/variant.json", dict(row, signal_range=["20260701", "20260703"]))
    found = inspect(repo, cli, row)
    assert found["split_consistent"] is False
    assert "SPLIT_MISMATCH" in str(cli("doctor")["issues"])


def test_offline_handoff_and_exploration_review(repo, cli):
    row = sample()
    files(repo, row, rejected={})
    inspect(repo, cli, row)
    cli("sync", "--write")
    page = (repo / "research/index.html").read_text()
    assert "缺少事前记录" in page and "research/usage/single.json" in page
    assert "去重推动 654 段" in page and "去重成交 28 笔" in page
    cli("sync", "--check")


def test_observation_tail_and_disjoint_warmup(repo, cli):
    row = sample()
    files(repo, row)
    historical = dict(row, signal_range=["20260611", "20260630"], identity_keys=None, contract_scope=None,
                      revealed_at="2026-07-02T10:00:00+08:00", observed_to="20260701 14:00",
                      known_at="20260701 10:00", purpose="探索", evidence_refs={}, limitations="未保存主键")
    put(repo, "research/usage/earlier.json", historical)
    assert inspect(repo, cli, row)["eligibility"] == "未知"
    historical.update(observed_to="20260630 15:00", known_at="20260630 10:00")
    put(repo, "research/usage/earlier.json", historical)
    assert inspect(repo, cli, row)["eligibility"] == "可提交独立性复核"


def test_one_replay_file_cannot_certify_pre_reveal(repo, cli):
    row = sample()
    files(repo, row)
    scope = json.loads((repo / row["scope_ref"]).read_text())
    prior = json.loads((repo / row["prior_record"]).read_text())
    path = row["prior_record"] = row["scope_ref"]
    row["evidence_refs"] = {path: put(repo, path, dict(prior, **scope))}
    assert inspect(repo, cli, row)["eligibility"] != "可提交独立性复核"


def test_51_structured_purpose_and_unknown(repo, cli):
    row = sample()
    files(repo, row)
    base = "research/datasets/DS-S3-011-097"
    file = base + "/entries.csv"
    key = row["identity_keys"][0]
    (repo / base).mkdir()
    (repo / file).write_text(",".join(key) + "\n" + ",".join(map(str, key.values())) + "\n")
    doc = dict(id="DS-S3-011-097", selection=dict(start="20260701", last_signal="20260702",
               last_observation="20260703"), files={file: hashlib.sha256((repo / file).read_bytes()).hexdigest()})
    for purpose, expected in [(None, "未知"), ("探索", "已使用"), ("校准", "已使用")]:
        put(repo, base + "/dataset.json", dict(doc, purpose=purpose, description="不同 AI 的自由文字"))
        assert inspect(repo, cli, row)["eligibility"] == expected


def test_52_partial_exposure_by_contract(repo, cli):
    row = sample()
    files(repo, row)
    old = dict(dataset_id="DS-old", purpose="探索", signal_range=row["signal_range"],
               contract_scope=["C2701", "CS2701"], identity_keys=[
                   dict(row["identity_keys"][0], inst="CS2701"), dict(inst="C2701", sg=1)])
    put(repo, "research/usage/old.json", old)
    result = inspect(repo, cli, row)
    assert result["eligibility"] == "未知" and "C2701" in result["incomplete_contracts"]
    old.update(contract_scope=["CS2701"], identity_keys=[dict(inst="CS2701", sg=1)])
    put(repo, "research/usage/old.json", old)
    assert inspect(repo, cli, row)["eligibility"] == "可提交独立性复核"


@pytest.mark.parametrize("case", ["alias", "copies", "mixed", "choice", "digest", "source", "policy"])
def test_53_distinct_bound_proofs(repo, cli, case):
    row = sample()
    files(repo, row)
    before, after = row["prior_record"], row["scope_ref"]
    refs = row["evidence_refs"]
    prior = json.loads((repo / before).read_text())
    post = json.loads((repo / after).read_text())
    if case == "alias":
        row["prior_record"] = "./" + after
        refs[row["prior_record"]] = refs[after] = put(repo, after, prior | post)
    elif case == "copies":
        for name in [before, after]:
            refs[name] = put(repo, name, prior | post)
    elif case == "mixed":
        files(repo, row, known_at=row["known_at"])
    elif case == "choice":
        files(repo, row, choice="CS2701", rejected={"C2701": "次选"})
    elif case == "digest":
        refs[after] = put(repo, after, dict(post, prior_digest="a"*64))
    elif case == "policy":
        files(repo, row, unfinished_policy="")
    else:
        row["source_ref"] = "research/usage/evidence/unknown.json"
    assert inspect(repo, cli, row)["eligibility"] != "可提交独立性复核"


def test_54_future_and_weekend_calendar(repo, cli):
    row = sample()
    files(repo, row, recorded_at="2026-02-01T12:30:00+08:00")
    assert inspect(repo, cli, row)["eligibility"] != "可提交独立性复核"
    row.update(revealed_at="2026-07-01T13:00:00+08:00")
    files(repo, row, recorded_at="2026-07-01T11:00:00+08:00")
    assert inspect(repo, cli, row)["eligibility"] != "可提交独立性复核"
    row.update(signal_range=["20260706", "20260706"], known_at="20260706 00:30",
               observed_to="20260706 15:00", revealed_at="2026-07-04T01:00:00+08:00")
    files(repo, row, visible_to="20260706 21:30", recorded_at="2026-07-03T22:00:00+08:00")
    assert inspect(repo, cli, row)["eligibility"] == "未知"
    name = row["calendar_ref"] = "research/usage/evidence/calendar.json"
    row["evidence_refs"][name] = put(repo, name, {"20260706": "20260703"})
    assert inspect(repo, cli, row)["eligibility"] == "可提交独立性复核"
    row["evidence_refs"][name] = put(repo, name, {"20260706": "20260706"})
    assert inspect(repo, cli, row)["eligibility"] == "未知"


def validation(repo, row, extra=()):
    """隔离副本里的新口径，不把旧 003 的输入冒充成验证数据。"""
    base = "research/datasets/" + row["dataset_id"]
    name = base + "/entries.csv"
    entry = row["identity_keys"][0]
    p = repo / name
    p.parent.mkdir(exist_ok=True)
    p.write_text(",".join(entry) + "\n" + "".join(
        ",".join(str(item[k]) for k in entry) + "\n" for item in (entry, *extra)))
    selection = dict(start=row["signal_range"][0], last_signal=row["signal_range"][1],
                     history_start=row["warmup_from"], last_observation=row["observed_to"].split()[0])
    digest = put(repo, base + "/dataset.json", dict(id=row["dataset_id"], purpose="验证",
                 selection=selection, files={name: hashlib.sha256(p.read_bytes()).hexdigest()}))
    eid = row["experiment_id"] = "E-S3-011-099"
    put(repo, f"research/experiments/{eid}/experiment.json",
        dict(experiment_id=eid, topic_id="R-S3-011", engine="fixture", question="验证",
             purpose="验证", dataset_id=row["dataset_id"], dataset_sha256=digest, selection=selection))
    topic = next(repo.glob("research/topics/*/R-S3-011*.md"))
    if eid not in topic.read_text():
        topic.write_text(topic.read_text().replace("experiments: [", f"experiments: [{eid}, "))


def test_67_70_validation_lifetime(repo):
    from research.library import scan, usage
    row = sample()
    files(repo, row)
    path = "research/usage/single.json"
    digest = put(repo, path, row)
    eid = row["experiment_id"]
    first = "RUN-20260704T050000000000Z"
    repeat = "RUN-20260704T060000000000Z"
    runs = {}

    def assess():
        c = scan.scan(repo)
        e = c.experiments[eid]
        e["runs"] = list(runs)
        for rid, run in runs.items():
            c.runs[eid, rid] = dict(id=rid, experiment=eid, dataset=row["dataset_id"],
                                     dataset_sha256=e["dataset_sha256"], **run)
        usage.check(c)
        return {r["record"]: r for r in c.usage}

    assert assess()[path]["eligibility"] == "可提交独立性复核"
    runs[first] = dict(comparison=None, usage={"path": path, "sha256": digest})
    result = assess()
    assert result[path]["eligibility"] == "可提交独立性复核"
    assert result[path]["current_exposure"] == "已使用"
    assert len([r for r in result.values() if r.get("experiment_id") == eid]) == 1
    runs[repeat] = dict(comparison=first, matched={"calculation": True})
    assert assess()[path]["eligibility"] == "可提交独立性复核"
    later = "research/usage/later.json"
    put(repo, later, dict(row, revealed_at="2026-07-05T14:00:00+08:00"))
    assert assess()[later]["eligibility"] == "已使用"
    assert assess()[path]["eligibility"] == "可提交独立性复核"
    put(repo, later, row)
    assert assess()[path]["eligibility"] != "可提交独立性复核"
    (repo / later).unlink()
    runs[first]["usage"]["sha256"] = "0"*64
    assert assess()[path]["eligibility"] != "可提交独立性复核"
    runs[first]["usage"]["sha256"] = digest
    runs["RUN-20260701T010000000000Z"] = runs.pop(first)
    assert assess()[path]["eligibility"] != "可提交独立性复核"


def test_71_actual_experiment_must_match(repo, cli):
    row = sample()
    files(repo, row)
    report = inspect(repo, cli, dict(row, experiment_id=EID))
    assert report["eligibility"] == "未知"
    assert "USAGE_BINDING" in str(cli("doctor")["issues"])
    # 事前凭据只覆盖其中一段推动时，首跑之前也不能宣称整个实验可以送审。
    validation(repo, row, extra=[dict(row["identity_keys"][0], E="2258")])
    assert inspect(repo, cli, row)["eligibility"] == "未知"


def test_67_end_to_end_frozen_validation(repo, cli):
    """仅测试副本新建单笔合成切片，真实执行 run、--compare、归档和重读。"""
    import subprocess
    import sys
    eid, ds = "E-EXIT-001-099", "DS-EXIT-001-099"
    source = repo / "research/datasets/DS-EXIT-001-001"
    base = f"research/datasets/{ds}"
    (repo / base).mkdir()
    spec = json.loads((repo / "research/experiments/E-EXIT-001-001/experiment.json").read_text())
    spec["selection"].update(first="20260701", last="20260701")
    inputs = {}
    for name in ("signals.csv", "paths.csv", "specs.csv"):
        header, *lines = (source / name).read_text().splitlines()
        if name == "signals.csv":
            lines = lines[:1]
        if name == "paths.csv":
            lines = [s for s in lines if s.startswith("TA2509/1/20250515/")]
        data = ("\n".join([header, *lines]) + "\n").replace("TA2509", "TA2609")
        for orig, day in zip(["20250515", "20250516", "20250519"], ["20260701", "20260702", "20260703"]):
            data = data.replace(orig, day)
        (repo / base / name).write_text(data)
        inputs[base + "/" + name] = hashlib.sha256(data.encode()).hexdigest()
    version = put(repo, base + "/dataset.json", dict(id=ds, selection=spec["selection"], purpose="验证", files=inputs))
    spec.update(experiment_id=eid, dataset_id=ds, dataset_sha256=version, purpose="验证",
                controls=dict(signals=1, fills=1, scenarios=4))
    put(repo, f"research/experiments/{eid}/experiment.json", spec)
    topic = next(repo.glob("research/topics/exit/R-EXIT-001*.md"))
    topic.write_text(topic.read_text().replace("experiments: [", f"experiments: [{eid}, "))
    identity = dict(instrument_id="TA2609", direction=1, entry_date="20260701",
                    entry_time="14:26:15.000", entry_price=4812)
    scope = dict(contract_scope=["TA2609"], signal_range=["20260701"]*2, identity_keys=[identity])
    prior, post, path = [f"research/usage/{s}.json" for s in ("evidence/plan", "evidence/post", "trial")]
    digest = put(repo, prior, dict(scope, recorded_at="2026-07-01T14:30:00+08:00", choice="TA2609",
                                   candidates=["TA2609"], rejected={}, reason="模拟", visible_to="20260701 14:27",
                                   unfinished_policy="单列"))
    timing = dict(revealed_at="2026-07-04T12:30:00+08:00", known_at="20260703 15:00", observed_to="20260703 15:00")
    after = put(repo, post, dict(scope, **timing, prior_digest=digest))
    put(repo, path, dict(scope, **timing, experiment_id=eid, dataset_id=ds, purpose="验证", prior_record=prior,
                         scope_ref=post, evidence_refs={prior: digest, post: after}))

    def check(n):
        data = cli("handoff", "R-EXIT-001")["result"]
        [item] = [r for r in data["usage"] if r.get("experiment_id") == eid]
        assert item["eligibility"] == "可提交独立性复核" and item["current_exposure"] == "已使用"
        assert len(item.get("archive_runs", [])) == n
        assert len([r for r in data["pending"] if r["experiment"] == eid]) == int(n > 0)

    check(0)
    cmd = [sys.executable, "-B", "-m", "research.manage", "run", eid, "fixture"]
    rid = json.loads(subprocess.check_output(cmd + ["--usage", path], cwd=repo))[eid]["run"]
    check(1)
    subprocess.check_output(cmd + ["--compare", rid], cwd=repo)
    check(2)
    cli("sync", "--check")
    (repo / path).write_bytes((repo / path).read_bytes() + b"\n")
    assert "RUN_USAGE" in str(cli("doctor", code=1)["issues"])
