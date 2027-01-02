"""P0 A18–A20、A24。只用固定副本，交接不依赖首页快照。"""
import json
import re
from pathlib import Path

import pytest

from research.library import handoff, scan

QUESTION = "继续研究 Step 3 的板块转向确认问题"


def test_step_three(cli):
    result = cli("handoff", QUESTION)["result"]
    assert result["topic"]["id"] == "R-S3-011"
    assert result["states"] == {
        "research_status": "阶段结论",
        "decision_status": "未决定",
        "implementation_status": "研究脚本",
        "reproduction": "L3",
        "effect_validation": "过程指标",
    }
    assert {d["id"] for d in result["decisions"]} == {"D-S0-003", "D-S3-001", "D-S3-002", "D-S3-003"}
    assert {e["id"] for e in result["experiments"]} == {"E-S3-011-001", "E-S3-011-002", "E-S3-011-003"}
    assert len(result["evidence"]) == 6
    assert "未见行情" in result["next"]
    message = handoff.render(result)
    assert all(text in message for text in ("SM2509", "PG2512", "2025-04-07", "2026-06-04", "2026-06-05"))
    assert "未决定" in message and "暂保留 A" in message


def test_scope_numbers(repo):
    catalog = scan.scan(repo)
    result = handoff.handoff(catalog, QUESTION)
    text = handoff.render(result)
    assert all(s in text for s in ("94 − 69 = 25", "96 − 71 = 25", "430 段", "113 段",
                                   "12 日", "30 个时点", "32 个配对", "timeline.csv"))
    assert "错失交易" not in text
    # 只有首跑的 timeline 能补齐 extra 两个在池轮次的首次状态。
    timeline = next((repo/"research/experiments/E-S3-011-002/runs").glob("*/timeline.csv"))
    for file in timeline.parent.parent.glob("*/timeline.csv"):
        file.unlink()
    text = handoff.render(handoff.handoff(catalog, QUESTION))
    assert "96 − 71 = 25" not in text
    assert "94 − 69 = 25" in text


def test_exact_queries_and_relative_evidence(repo):
    catalog = scan.scan(repo)
    assert len(catalog.topics) == 23
    for key, doc in catalog.topics.items():
        for query in (key, doc["title"]):
            result = handoff.handoff(catalog, query)
            assert result["topic"]["id"] == key
            assert result["next"] != "未记录"
            assert str(repo) not in json.dumps(result)
            links = re.findall(r'\]\(([^)#]+)', handoff.render(result))
            assert links and all(not Path(p).is_absolute() and (repo/p).is_file() for p in links)


def test_query_ambiguities(cli, repo):
    assert len(cli("handoff", "继续研究 Step 3", code=2)["result"]["candidates"]) == 5
    assert cli("handoff", "非洲企鹅", code=2)["result"]["candidates"] == []
    assert not cli("handoff", "板块", code=2)["result"]["matched"]
    catalog = scan.scan(repo)
    topic = catalog.topics["R-S3-011"]
    topic["aliases"] = ["窗口证据"]
    assert handoff.handoff(catalog, "窗口证据")["topic"]["id"] == "R-S3-011"
    catalog.topics["R-S3-004"]["aliases"] = ["窗口证据"]
    assert not handoff.handoff(catalog, "窗口证据")["matched"]
    assert not handoff.handoff(catalog, "step 4 R-S3-011")["matched"]
    assert not handoff.handoff(catalog, "Step 3 Step 4 板块转向确认")["matched"]
    catalog.collisions["R-S3-011"] = [topic["path"], "duplicate.md"]
    assert not handoff.handoff(catalog, "R-S3-011")["matched"]


def test_new_handoff_overrides_old_text_and_references_are_not_ownership(repo):
    catalog = scan.scan(repo)
    topic = catalog.topics["R-S3-004"]
    topic["body"] += "\n## 当前交接\n\n- 反例与限制：新反例。\n- 下一步：新工作。\n- 完成条件：逐笔可核。"
    r = handoff.handoff(catalog, "R-S3-004")
    assert r["next"] == "新工作。"
    assert "新反例。" in r["limitations"]
    text = handoff.render(r)
    assert "逐笔可核" in text and "引用自 R-S3-011" in text


def test_unrelated_result_corruption_is_local(repo, cli):
    directory = repo/"research/experiments/E-EXIT-001-001/runs"
    next(directory.glob("*/trades.csv")).write_text("bad\n")
    assert cli("handoff", QUESTION)["result"]["topic"]["id"] == "R-S3-011"
    result = cli("handoff", "R-EXIT-001", code=1)
    assert result["result"]["topic"]["id"] == "R-EXIT-001"
    assert result["issues"]


def test_do_not_quote_corrupt_summary(repo, cli):
    path = sorted(repo.glob("research/experiments/E-S3-011-003/runs/*/result.json"))[0]
    path.write_text(path.read_text().replace('"slot_count": 30', '"slot_count": 999999'))
    report = cli("handoff", QUESTION, code=1)
    text = handoff.render(report["result"])
    assert "999999" not in text and "核验未通过" in text
    assert "94 − 69 = 25" in text


def test_experiment_recovered_via_owner_even_if_list_not_updated(repo):
    c = scan.scan(repo)
    c.topics["R-S3-011"]["experiments"].remove("E-S3-011-003")
    result = handoff.handoff(c, QUESTION)
    assert "E-S3-011-003" in {e["id"] for e in result["experiments"]}
    assert "E-S3-011-003" in handoff.related(c, "R-S3-011")


def test_80_82_limits_and_natural_headings(cli):
    report = cli("handoff", "R-EXIT-001")["result"]
    limits = " ".join(report["limitations"])
    assert "BU2601" in limits and "负值" in limits and "账户" in limits
    assert handoff.render(report).count(report["summary"]) == 1
    note = handoff._notes({"body": "# 研究\n\n## 当前结论\n\n守住。\n\n## 反例与限制\n\n反例甲。\n反例乙。\n\n## 下一步\n\n查样本。"})
    assert note["summary"] == "守住。" and note["next"] == "查样本。"
    assert "反例乙" in str(note["limitations"])
    assert "原文" in str(handoff._notes({"body": "内容"})["limitations"])


@pytest.mark.parametrize("repo", ["9671a3f"], indirect=True)
def test_75_81_82_current_decision_and_single_file_topic(repo, cli):
    step = cli("handoff", QUESTION)["result"]
    assert step["decision_groups"]["active"] == ["D-S3-004"]
    assert "方案 A" in step["summary"] and "B、C" in step["summary"] and "对照" in step["summary"]
    assert "未见行情" in step["next"] and "A、C" in step["next"]
    path = repo / "research/topics/step-3/R-S3-099-note.md"
    path.write_text("""---
id: R-S3-099
title: 仅有文字的研究
step: 3
updated: "2027-01-01"
research_status: 研究中
decision_status: 未决定
implementation_status: 仅文字
reproduction: L1
effect_validation: 未验证
experiments: []
depends_on: {theory: [], calculation: [], decision: []}
---
# 仅有文字的研究
## 当前结论
只作假设。
## 研究依据
依据甲。
## 反例与限制
例乙。
## 下一步
查原件。
""")
    cli("sync", "--write")
    r = cli("handoff", "R-S3-099")["result"]
    assert (r["summary"], r["basis"], r["limitations"], r["next"]) == ("只作假设。", "依据甲。", ["例乙。"], "查原件。")
    assert not any((repo / "research" / folder).exists() for folder in ("usage", "reviews", "work"))
    path.write_text(path.read_text().replace("仅文字", "已完成程序验证"))
    cli("sync", "--write")
    cli("sync", "--check")
    status = cli("doctor")["result"]["states"]["R-S3-099"]
    assert status["implementation_status"] == "程序依据待核实"
    assert status == cli("handoff", "R-S3-099")["result"]["states"]
    data = json.loads((repo / "research/index.html").read_text().split('id="archive">')[1].split("</script>")[0])
    card = next(t for t in data["topics"] if t.get("rid") == "R-S3-099")
    assert status["implementation_status"] in card["handoff"]
