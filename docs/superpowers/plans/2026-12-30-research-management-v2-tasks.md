# 研究管理系统 2.1 开发实施计划

**目标**　分三批实现可靠交接，每批都能单独验证、暂停和回退。

**架构**　新增 `research/library/`。读取层只依赖标准库与独立的文档解析依赖。依赖图和诊断层消费读取结果，呈现层消费诊断结果。命令层负责调用旧的只读核验。保留交易引擎与研究工具之间的单向依赖。

**技术栈**　Python 3.13，Git，pytest，PyYAML，markdown-it-py，原生离线 HTML。

---

[主方案](./2026-12-30-research-management-v2.md) · [契约](./2026-12-30-research-management-v2-contracts.md) · [验收编号](./2026-12-30-research-management-v2-acceptance.md)

**2027-01-01**　T01–T04 已在本地完成，见[P0 验收记录](./2026-12-31-research-management-p0-verification.md)。T05–T08 已完成，见[P1 验收](./2026-12-30-research-management-v2-acceptance.md#p1页面运行与发布)。T09–T10 已实现，A50 的独立交接尚未完成，见[P2 验收](./2026-12-30-research-management-v2-acceptance.md#p2持续协作与样本边界)。T11–T13 已完成，[A51–A66 通过](./2026-12-30-research-management-v2-acceptance.md#21新增验收)。下文保留原设计的步骤和代码示例，实际实现与复核命令见验收记录。

任务依赖为 T01 → T02 → T03 → T04，再顺序完成 T05 → T06 → T07 → T08，再完成 T09、T10 和 2.1 的 T11–T13。每个任务先验证失败原因，再补实现，最后执行其全部验收行。无授权不提交、不推送、不改远端配置。每个任务列出的建议提交标题仅用于以后获授权时按范围独立提交。

## 共用环境与隔离约束

从仓库根运行。优先独立 3.13 环境。原研究 `requirements.txt` 保持不变。T01 新建 `requirements-research.txt`，内容如下。

```text
-r requirements.txt
PyYAML==6.0.3
markdown-it-py==4.0.0
mdurl==0.1.2
```

```bash
PY=.venv/bin/python
uv pip install --python "$PY" -r requirements-research.txt
"$PY" -B -m pytest -q -p no:cacheprovider tests
"$PY" -B -m research.manage check
"$PY" -B -m research.manage status
```

原提交有 65 项测试。先记录结果和差异，防止归因到本次改造。只读测试禁写缓存。写入、删除、损坏、并发和恢复场景限制在临时仓库内。禁止直接在现有运行目录做破坏性演练。

创建 `tests/library/conftest.py`。使用固定提交的原件，叠加待测代码，保证后来研究数量增加时旧断言仍有确定分母。固定提交不存在时提示需要该提交的快照，不用当前仓库冒充。测试中“基准”指副本产生的原始提交。

```python
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import pytest

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "case"
    raw = subprocess.check_output(["git", "archive", "--format=tar", "d99205c"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        tar.extractall(root, filter="data")
    for relative in ("research/library", "research/views", "research/manage.py"):
        src = ROOT / relative
        if src.is_dir():
            shutil.copytree(src, root / relative, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, root / relative)
    def git(*args):
        subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)
    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
        "commit", "-qm", "fixture")
    return root

@pytest.fixture
def cli(repo):
    def call(*args, code=0):
        cmd = [sys.executable, "-B", "-m", "research.library", *args, "--format", "json"]
        p = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=60)
        assert p.returncode == code, (p.returncode, p.stdout, p.stderr)
        doc = json.loads(p.stdout)
        assert doc["exit_code"] == code
        return doc
    return call
```

## P0　先读清、查全、交得出去

### T01　扫描和标识　A01–A04

创建 `research/library/__init__.py`、`__main__.py`、`scan.py`、`formats.py`，测试在 `tests/library/test_scan.py`。测试文件路径一律以仓库根起算，后续模块路径以 `research/library/` 起算。

- [x] 写入首个测试和上述共用 fixture。运行 `$PY -B -m pytest tests/library/test_scan.py -q`，先看到缺少 research.library 入口或 doctor。
- [x] 在 formats.py 按契约区分封存、现行、补录。scan.py 逐目录建立 nodes 和 edges。空字段、重复编号、错目录、文件读取异常分别报告。命令入口接受 doctor，读入时禁止动态执行定义中的程序。
- [x] 增加 A02–A04 异常用例，重跑同一命令。应保留 23 个有编号专题，无编号的账户资料不参与计数。建议提交 `feat: scan research records with legacy readers`。

```python
def test_inventory(cli):
    data = cli("doctor")
    assert data["result"]["counts"] == {
        "topics": 23, "decisions": 11, "datasets": 6, "experiments": 4, "runs": 8
    }
```

核心插入规则只建立唯一索引，重复者不得覆盖先读到的来源。发生冲突的 ID 在交接中标为不可唯一定位。

```python
def put(nodes, key, item, collisions):
    if key in nodes:
        collisions.setdefault(key, [nodes[key]["path"]]).append(item["path"])
        return
    nodes[key] = item
```

### T02　历史基准和证据完整性　A05–A11

创建 `baseline.py`、`audit.py`，修改 `__main__.py`，测试在 `tests/library/test_baseline.py`。

- [x] 运行 `$PY -B -m pytest tests/library/test_baseline.py -q`，确认整次复算丢失时旧逻辑仍允许 7 次运行。
- [x] baseline.py 先验证提交号，用 `git ls-tree -r -z` 与 `git cat-file` 获取旧目录及受保护字节。独立对照本地工作区，不能只筛当前 E 目录。保留缺失项的原始归属。
- [x] audit.py 对各实验分别调用 manage.check 和 manage.status，捕获错误再检查其他实验。核对冻结定义、比较链、额外文件、实际快照成员和快照之外的 CSV 来源。封存身份从历史证据确认。先约束路径，再读取声明的文件。
- [x] 重跑本组及原 tests/test_research.py。旧 check 仍能独立运行，新入口同时发现删除目录、缺输出、重写历史三类错误。建议提交 `feat: compare research archives against an external git base`。

```python
def test_lost_repeat(repo, cli):
    import shutil
    runs = repo / "research/experiments/E-S3-011-003/runs"
    lost = sorted(runs.glob("RUN-*"))[-1]
    shutil.rmtree(lost)
    issues = cli("doctor", "--base", "HEAD", code=1)["issues"]
    assert any(x["code"] == "RUN_REMOVED" and lost.name in x["subject"] for x in issues)
```

必需的双向集合差，对历史清单按原路径保留摘要，避免当前扫描直接重写预期。

```python
def diff_files(before, after):
    return {
        "lost": sorted(before.keys() - after.keys()),
        "new": sorted(after.keys() - before.keys()),
        "changed": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
    }
```

### T03　补录、决定和视图检查　A12–A17

创建 `tables.py`、`relations.py`、`view_check.py`，接入 `audit.py`。测试在 `tests/library/test_relations.py`。

- [x] 运行 `$PY -B -m pytest tests/library/test_relations.py -q`，确认旧首页无漏项提示。
- [x] 用文件指纹及登记主键检查 35 张补录表，参考文件单列。受信任的跨表脚本以独立进程在项目根运行，禁止优化模式跳过断言。失败、不可执行、参考变化分开返回。
- [x] 建立专题到决定、实验、Markdown 证据和手册章节的关系。检查采纳依据时核对直接适用范围，不能仅看依赖数组。遍历内嵌 JSON、独立图册和实际文件，比较 ID 集合、运行归属、图链接、状态与来源。避免一个错误让其余检查失去结果。
- [x] 重跑该测试，基准应准确指出漏项。建议提交 `feat: verify historical tables decisions and view coverage`。

```python
def test_stale_page(cli):
    report = cli("doctor")
    assert report["result"]["home"]["missing_experiments"] == ["E-S3-011-003"]
    assert len(report["result"]["home"]["missing_runs"]) == 2
    assert len(report["result"]["home"]["missing_gallery"]) == 1
    assert report["coverage"]["tables"]["checked"] == 35
```

```python
def table_ok(rows, spec):
    keys = [tuple(row[col] for col in spec["key"]) for row in rows]
    return len(keys) == len(set(keys)) == spec["rows"]
```

### T04　问题检索、交接和直接影响　A18–A24

创建 `handoff.py`、`impact.py`，修改 `__main__.py`。测试在 `tests/library/test_handoff.py`。在 AGENTS.md 的研究交接段、README.md 和 research/GUIDE.md 加入只读入口，保留原命令。

- [x] 运行 `$PY -B -m pytest tests/library/test_handoff.py -q`，验证命令尚不支持 handoff 和 impact。
- [x] 匹配使用精确编号优先，其次完整原题名、唯一别名。再按阶段缩小候选，中文相邻字按专题名权重 2、主实验问题权重 1 计分。移除“继续研究”等通用词，不给“继续”二字加分。最高分至少 4 且领先第二名至少 2 才自动选择。输入只有阶段时直接返回阶段列表。
- [x] 分开呈现结论和用户决定。按引擎解释统计口径，缺少适配器只呈现原问题、输入定义与证据。正文提取后保留定位链接。以角色生成影响列表，采集短链，过滤无关损坏项对交接的阻塞。
- [x] 验证 23 个原题和编号，运行本批所有测试及原有 65 项测试。确认 P0 未改 manage.py 与原件。建议提交 `feat: build source-linked topic handoffs and impact reports`。

```python
def test_step_three(cli):
    r = cli("handoff", "继续研究 Step 3 的板块转向确认问题")["result"]
    assert r["topic"]["id"] == "R-S3-011"
    assert r["states"]["decision_status"] == "未决定"
    assert len(r["decisions"]) == 4
    assert {e["id"] for e in r["experiments"]} == {
        "E-S3-011-001", "E-S3-011-002", "E-S3-011-003"
    }
    assert len(cli("handoff", "继续研究 Step 3", code=2)["result"]["candidates"]) == 5
```

```python
def unique_winner(scores):
    ranking = sorted(scores, key=lambda k: (-scores[k], k))
    if not ranking or scores[ranking[0]] < 4:
        return None
    if len(ranking) > 1 and scores[ranking[0]] - scores[ranking[1]] < 2:
        return None
    return ranking[0]
```

## P1　自动生成与可靠写入

### T05　离线页面与目录生成　A25–A29

创建 `render.py`、`adapters.py`、`research/views/{home.html,gallery.html,editorial.json}`，测试在 `tests/library/test_views.py`。

- [x] 运行 `$PY -B -m pytest tests/library/test_views.py -q`，确认旧页面没有 003，且新引擎无法使用旧转向字段。
- [x] 提取原页面模板、路由别名、人工摘要、固定图说明、参数章节映射和无编号条目。将运行数、状态、文档正文、结论、表格与实验文件链接改为扫描生成。先在内存渲染 README 的自动区块，再生成两页。文档原文按本地路径解析，转义嵌入 JSON 和动态文本，禁用原始脚本注入。
- [x] 新实验默认显示通用卡，现有类型按 engine 拆分。每个实验展示所有运行，图册按实验和同内容图去重，封存图保留追溯链接。验证已存在的转向与平保筛选仍有效。
- [x] 重跑本组，检查 003 的 30 个时点、32 个配对。建议提交 `feat: generate offline research views by engine`。

```python
def test_cases_and_unknown():
    from research.library.adapters import metrics
    assert metrics("step3_cases", {"slot_count": 30, "unique_pairs": 32}) == [
        ("分歧时点", 30), ("去重配对", 32)
    ]
    assert metrics("new_engine", {}) == []
```

```python
def metrics(engine, summary):
    fields = {
        "step3_cases": (("分歧时点", "slot_count"), ("去重配对", "unique_pairs")),
        "step3_confirmation": (("首日首轮", "first_interval"), ("全部轮次", "all_intervals")),
        "breakeven": (("去重成交", "fills"), ("情形", "scenarios")),
    }
    source = summary.get("controls", {}) if engine == "breakeven" else summary
    return [(label, source[key]) for label, key in fields.get(engine, ()) if key in source]
```

### T06　视图写入、并发与回退　A30–A33

创建 `sync.py`，修改 `__main__.py`，测试在 `tests/library/test_sync.py`。仅本任务开始落地契约中的 4 份派生文件。首次输出前在副本审核手写区段差异。旧 README 没有标记，首迁只在当前摘要与审过的旧文本相符时插入目录边界，保留原手写段落。其后按标记校验。

- [x] 执行 `$PY -B -m pytest tests/library/test_sync.py -q`，验证缺少 sync 命令与写入保护。
- [x] 要求 --check 或 --write，先计算预期产物。首次迁移仅接受已提取导读的模板版本。后续以 view.json 的已生成摘要识别派生区被手改。README 只替换唯一一对受控标记内的内容。
- [x] 渲染完成后加锁，重新比较输入与目标摘要，输出临时文件并校验。写入发布日志，逐个替换，最后写 view.json。中断后优先报告不完整，不自动覆盖新手工内容。
- [x] 在副本重跑两次，检查没有文件漂移。在原件受保护时验证拒绝覆盖。建议提交 `feat: publish repeatable research indexes with recovery records`。

```python
def test_repeatable(cli, repo):
    cli("sync", "--check", code=3)
    cli("sync", "--write")
    page = repo / "research/index.html"
    previous = page.read_bytes()
    assert b"E-S3-011-003" in previous
    assert cli("sync", "--write")["result"]["changed_paths"] == []
    assert previous == page.read_bytes()
    cli("sync", "--check")
```

```python
def update_block(old, body):
    start, end = "<!-- catalog:start -->", "<!-- catalog:end -->"
    if old.count(start) != 1 or old.count(end) != 1 or old.index(start) >= old.index(end):
        raise ValueError("目录边界不唯一")
    return old.split(start)[0] + start + "\n" + body.strip() + "\n" + end + old.split(end)[1]
```

### T07　运行目录整批发布　A34–A38

修改 `research/manage.py` 中 inputs、run 和 main 的项目内归档路径，保留原 CLI 与函数返回值。测试在 `tests/library/test_publish.py`、`tests/test_research.py`。新增独立管理辅助文件时将其加入快照恢复清单。

- [x] 执行 `$PY -B -m pytest tests/library/test_publish.py -q`，由测试创建临时副本，模拟写第一个输出失败，确认原逻辑留下不完整 RUN。
- [x] 拒绝同名输入覆盖，计算前后核对定义与依赖。先在 .pending 下的同构路径写完，再调用 verify_run。所有正式归档均走同一发布锁，遇目标已存在立即停止。运行与视图用不同的锁，释放前者再开始后者。
- [x] 仅在项目内 CLI 成功落盘后尝试同步。让旧快照复算可独立使用标准库路径，隔离测试调用 manage.run 不得写主工作区首页。保留新增源版本差异并做复算对照，禁止重写旧版本摘要。
- [x] 执行 T07 及原测试，重复 3 个现行实验的空目录恢复。建议提交 `fix: stage verify and publish research runs safely`。

```python
def test_do_not_replace(tmp_path):
    import pytest
    from research.manage import promote
    staged, final = tmp_path / "new", tmp_path / "old"
    staged.mkdir()
    final.mkdir()
    with pytest.raises(FileExistsError):
        promote(staged, final)
    assert staged.exists() and final.exists()
```

以下函数只在同一实验的独占锁内调用，校验和同一文件系统检查在调用前完成。

```python
def promote(staged, final):
    if final.exists() or final.is_symlink():
        raise FileExistsError(final)
    staged.rename(final)
```

### T08　交接检查与异常恢复　A39–A41

修改 `__main__.py`、`audit.py`、`research/GUIDE.md`、`README.md` 及 `.gitignore`。测试在 `tests/library/test_release.py`。只忽略明确的暂存、锁和恢复副本，不忽略正式证据或生成记录。

- [x] 执行 `$PY -B -m pytest tests/library/test_release.py -q`。验证无基准时不能发布，检查器不写入。
- [x] 将交接检查实现为一个命令，聚合受保护路径、未跟踪输入、Git 忽略、外部可恢复性和派生版本。交接命令仅给出状态，不执行 Git 写操作。文档列出本机可选钩子和目标侧检查方法，不在安装时修改用户 Git 设置。
- [x] 在独立副本测试故障恢复、正常发布、独立副本缺失与运行成功但视图失败。建议提交 `feat: add a read-only release check for research handoffs`。

```python
def test_no_implicit_release_baseline(cli):
    r = cli("doctor", "--release", code=3)
    assert "BASE_REQUIRED" in {x["code"] for x in r["issues"]}
```

```python
def exit_code(levels, release=False, check_views=False):
    if "blocked" in levels:
        return 4
    if "usage" in levels:
        return 2
    if "error" in levels:
        return 1
    return 3 if (release and "release" in levels) or ((release or check_views) and "view" in levels) else 0
```

## P2　复核与持续协作

### T09　复核闭合与工作交接　A42–A45

创建 `reviews.py`、`work.py`，扩展 `impact.py` 和 `handoff.py`。测试在 `tests/library/test_reviews.py`。

- [x] 执行 `$PY -B -m pytest tests/library/test_reviews.py -q`，验证旧复核不能覆盖新版本。
- [x] 按契约读取 reviews 和 work 记录，生成受影响路径、截止版本、并行工作及中断提示。决定替代只采用明确生效链。正文初始版本不符时保留并列草稿，禁止无提示覆盖。
- [x] 重跑复核、交接和冲突测试，验证再次变化时重新提示。建议提交 `feat: scope verification and handoff records to exact inputs`。

```python
def test_version_bound_review():
    from research.library.reviews import covers
    change = dict(subject="R-S3-011", role="run.calculation", before_digest="v1", after_digest="v2")
    record = dict(change, outcome="一致")
    assert covers(record, change, True)
    assert not covers(record, dict(change, after_digest="v3"), True)
    assert not covers(record, change, False)
```

```python
def covers(record, change, evidence_valid):
    fields = ("subject", "role", "before_digest", "after_digest")
    return evidence_valid and record["outcome"] == "一致" and all(record[k] == change[k] for k in fields)
```

### T10　样本用途和验证资格　A46–A50

创建 `usage.py`，修改 `audit.py` 和 `handoff.py`。测试在 `tests/library/test_usage.py`。

- [x] 执行 `$PY -B -m pytest tests/library/test_usage.py -q`，验证仅改数据集号的旧区间仍被识别。
- [x] 分离探索、预热、校准、验证和重放。以真实合约、交易日、方向、推动身份和结果可知时间筛重。缺失关键信息只提示未知。把结果返回交接页与复核列表，不影响已有历史文档。
- [x] 重跑累计验收和全量测试。出具范围、失败和未覆盖项，明确无账户效果结论。建议提交 `feat: trace explored samples and pre-reveal evidence`。

```python
def test_exposure():
    from research.library.usage import eligibility
    assert eligibility(True, True, True) == "已使用"
    assert eligibility(None, True, True) == "未知"
    assert eligibility(False, True, False) == "缺少事前记录"
    assert eligibility(False, True, True) == "可提交独立性复核"
```

```python
def eligibility(overlap, coverage_complete, recorded_before_reveal):
    if overlap is True:
        return "已使用"
    if overlap is None or not coverage_complete:
        return "未知"
    if not recorded_before_reveal:
        return "缺少事前记录"
    return "可提交独立性复核"
```

- [ ] A50 由一位未看过原对话的执行者在干净副本上独立留证。当前仅完成了同一执行者的断网演练。

## 每批结束

- [x] 对照本批验收编号，记录使用的提交、命令、差异路径、退出状态和证据地址。
- [x] 执行 `$PY -B -m pytest -q -p no:cacheprovider tests`，`git diff --check` 和 `git status --short`。检查本批新增路径与受保护文件清单。
- [x] 用空目录按已记录的取回路径复核，无外部行情时明确标记重建未测。只在需要继续开发时进入下一批，不把审阅、提交与远端发布合并为一次授权。

## 2.1　修复任务

先以原工作区副本复现反例，再按同一套验收核对候选版本。保留固定历史副本和含最新决定的完整工作区副本。

- [x] T11 · A51–A57　在用途检查中区分合约、身份和时间，校验独立凭据。按版本汇总复核，核实独立复算证据，按议题核准决定，统一首页、目录和交接状态。
- [x] T12 · A58–A63　提交前在内存验证新正文，记录合并来源，区分发布与清理。核对运行表键、摘要和交互内容。正式交接核查必需文件与 HEAD、索引、工作区的差异。
- [x] T13 · A64–A66　集中管理实验依赖、表结构和展示定义。发布成功后仅移除可核实的旧恢复材料。用单专题和重复复算两种最小流程验证交接。
- [x] 每批补充隔离回归。最终复跑全套测试、断网浏览器、干净副本发布检查和工作区只读检查，复核受保护文件。A50 继续由独立执行者验收。
