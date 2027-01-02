# swing_prob_backtest

老雕「回转波段概率交易系统」回测底座与数据聚合工具。

接手已有研究请从下方的只读命令定位原件，再看[研究索引](research/README.md)、[交接规范](research/GUIDE.md)和[离线交互图册](research/interactive/index.html)。离线首页是生成时的快照，可能没有最新实验。

## 目录结构

- `config/contract_specs.json`：经济合约乘数、最小变动价位、常规保证金率、手续费、板块分组与夜盘收盘时间。
- `src/paths.py`：原始数据路径、项目路径与聚合输出路径（`/Users/zhangchunfu/my/mac/python/data`）。
- `src/atr_and_universe.py`：读取 `1d_futures` 计算真实主力映射表、文华 26 周期相对 ATR 与 10W 资金可交易品种过滤。
- `src/tick_aggregator.py`：兼容日 zip（`tick2026`）与月 zip（`tick2011-2025/2025`），跳过连续合约，仅聚合真实月度合约的 `3m/5m/30m/60m` K 线，并支持歧义 bar 原始 Tick 按需读取。
- `src/exit_engine.py`：纯机械出场引擎（固定 8/10/12% 止损、1:2 止赢、浮盈 1 倍止损额推平保、过线回破/限价模式、跳空击穿与涨跌停处理、阶梯资金管理与止错接口）。
- `scripts/build_bars.py`：生成元数据表与分钟 K 线 Parquet。
- `scripts/run_exit_smoke.py`：用极简裸 K 基准信号跑通机械出场引擎并输出对比报告。

## 环境搭建（Python 3.13）

在项目根目录执行（macOS / Linux）：

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-research.txt
```

研究依赖包括原 `requirements.txt`。只用回测和原有实验命令时，可单独安装 `requirements.txt`。如果用 uv 创建环境且没有 pip，可执行 `uv pip install --python .venv/bin/python -r requirements-research.txt`。

冻结研究可直接复算。聚合、从原始行情重建或运行完整回测还需外部数据。原机沿用 [src/paths.py](src/paths.py) 中的默认目录，迁移时在当前终端设置实际路径。

```bash
export SWING_RAW_DATA_ROOT="/path/to/raw"      # 含 1d_futures、tick2011-2025、tick2026
export SWING_OUTPUT_DATA_DIR="/path/to/data"  # 含 meta、bars
```

## 研究交接与核对

在仓库根运行。三个入口默认输出 Markdown，末尾加 `--format json` 便于脚本读取。均不写研究文件，不启动回测。

```bash
PY=.venv/bin/python
"$PY" -B -m research.library handoff '继续研究 Step 3 的板块转向确认问题'
"$PY" -B -m research.library handoff R-S3-011 --format json
"$PY" -B -m research.library doctor
"$PY" -B -m research.library impact research/step3_confirmation/entries.csv
"$PY" -B -m research.library impact D-S3-003
```

`doctor` 默认以 HEAD 对照工作区。核查历史删除时加 `--base` 和此前可信提交号，例如 `--base d99205c` 可对照首批档案。缺少可信基准时，现有文件仍可查，历史是否完整无法判定。只检查已有实验输出可继续使用 `research.manage check`。

### 更新研究目录与交接

`research.manage run` 在本项目成功归档后自动同步。文字研究完成或页面刷新失败时，单独运行以下命令。已有运行无需重复计算。

```bash
"$PY" -B -m research.library sync --write
"$PY" -B -m research.library sync --check
```

交接时使用 `"$PY" -B -m research.library doctor --release --base "$ACCEPTED_COMMIT"`。基准由接收方提供。`sync --check` 和交接检查只读，退出 3 表示有待同步或待移交内容。写入位置、恢复与本机可选检查见[交接规范](research/GUIDE.md#保存研究与同步页面)。

### 离线页面专项验收

普通研究无需 Node。验收机另备 Node、Google Chrome 及 Playwright。在仓库根执行以下操作，依赖安装在独立临时目录。已有可解析的 Playwright 时可直接运行最后一行。

```bash
TOOLS="$(mktemp -d)"
npm install --prefix "$TOOLS" --ignore-scripts playwright@1.57.0
export NODE_PATH="$TOOLS/node_modules"
node tests/library/offline.cjs
```

浏览器在断网模式下以 1440 和 390 两种宽度操作交互原件。缺依赖或没有对应操作断言时保留未验收状态。日常研究步骤和异常恢复见[交接规范](research/GUIDE.md)。

## 常用命令

```bash
PY=.venv/bin/python

# 1. 运行单元测试
$PY -m pytest tests/ -v

# 2. 聚合全部配置品种的分钟 K 线与每日元数据，按交易周锁定相对 ATR 及止损档位
$PY scripts/build_bars.py --years 2025,2026 --symbols ALL --workers 6

# 3. 跑机械出场底座冒烟回测（对比过线回破 vs 普通限价）
$PY scripts/run_exit_smoke.py --year 2026
```
