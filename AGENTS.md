# AGENTS.md

## 项目定位

老雕「回转波段概率交易系统」的国内期货回测底座（目标初始资金 `100,000` 元）。负责全市场 Tick 降维聚合、每日主力/ATR 元数据构建与纯机械出场/资金风控模拟，并为后续候选池扫描器与人工盲测复盘器提供底层引擎。

## 核心架构

数据流主链路：`1d_futures` 日线与日/月 Tick zip（只读） → `atr_and_universe` 与 `tick_aggregator` 并发聚合输出至 `/Users/zhangchunfu/my/mac/python/data`（Parquet） → `exit_engine` 在单一真实月度合约上逐 bar 模拟出场（单根歧义 K 线通过回调按需读 Tick 裁决） → `output/` 回测明细 CSV。

内部模块严格保持有向无环图（DAG，0 循环依赖），设计图、策略规则与模型规范见 `docs/`：

- 策略进出场逻辑规范：[docs/strategy-logic.md](docs/strategy-logic.md)
- 6 步入场指标与数据决策 SOP：[docs/entry-sop.md](docs/entry-sop.md)
- 系统架构图：[docs/architecture.svg](docs/architecture.svg)
- 内部模块依赖图：[docs/module-deps.svg](docs/module-deps.svg)
- 核心数据模型说明：[docs/data-model.md](docs/data-model.md)
- 核心数据模型 ER 图：[docs/data-model-er.svg](docs/data-model-er.svg)

## 关键模块

| 模块 | 一句话职责 |
|---|---|
| `config/contract_specs.json` | 维护品种经济乘数、跳价、常规保证金率、手续费、板块分组（含化工 4+1 组）与夜盘时间 |
| `src/paths.py` | 公共基座：集中定义原始数据与输出路径常量、`ContractSpec` 结构及配置加载 |
| `src/atr_and_universe.py` | 合约 3/4 位代码标准化、每日真实主力/次主力映射、文华 26 周期相对 ATR 与 10W 品种过滤 |
| `src/tick_aggregator.py` | 兼容日 zip（2026）与月 zip（<=2025）的并发流式分钟 K 线聚合及原始 Tick 按需读取 |
| `src/exit_engine.py` | 执行 8/10/12% 止损、1:2 止赢、1R 推平保、过线回破/限价模式、涨跌停顺延与阶梯资金风控 |
| `scripts/build_bars.py` | CLI：编排每日元数据生成与多周期（`3m/5m/30m/60m`）分钟 K 线批量聚合 |
| `scripts/run_exit_smoke.py` | CLI：用零指标裸 K 基准信号驱动机械出场底座做冒烟对比并导出 CSV |
| `tests/` | `pytest` 单元测试，覆盖时间切分、ATR 分档、出场逻辑、涨跌停与 Tick 裁决 |

## 关键约定

1. **只用真实月度合约**：聚合与回测均跳过 `*主力连续*`；郑商所 3 位合约统一归一化为 4 位年份大写（如 `MA605 → MA2605`），持仓在同一合约上跟踪平仓，避免换月假跳空。
2. **独立经济参数，不套乌龙指黑名单**：盈亏与保证金严禁使用 `fat_finger_error` 中的 `turnover_scale`；亦不套用其 `tick_data_quality_blocklist.json`。
3. **时间与 ATR 口径**：文华 26 周期相对 ATR 自动预热上一年末 60 个交易日（默认剔除国债 `T/TF/TL/TS`）；集合竞价归入开盘首分钟，丢弃盘后延迟快照，累计成交量差分还原增量成交量。
4. **保持 DAG 解耦与止错扩展位**：`src/exit_engine.py` 不得静态导入 `src/tick_aggregator.py`，歧义 bar 读 Tick 必须通过 `TickLoader` 回调注入；保留 `manual_exit_idx` 止错接口。
5. **存储职责分离**：原始数据只读。聚合 Parquet 默认写入 `/Users/zhangchunfu/my/mac/python/data`（`meta/` 与 `bars/`），迁移路径见 [README](README.md)。回测明细输出至 `output/`。

## 研究交接

1. 从仓库根执行 `.venv/bin/python -B -m research.library handoff '用户的问题或专题号'`。有多个候选时先核对问题，不能只按更新时间选择。
2. 阅读相关专题、用户决定和引用原件。策略研究先看[索引](research/README.md)和[规范](research/GUIDE.md)。研究结论、用户决定、复现与收益各自取证，未经明确确认不改正式规则。
3. 已有问题沿用原专题。文字研究只写结论、依据、反例与限制、下一步，交接段落可选。并行、暂停、首次验证和独立复现按需查规范。
4. 量化研究保留选样版本、代码、每次运行的独立证据和可复用的离线交互页。用 `research.manage run` 追加，不覆盖。普通一致复算无需补写运行号。
5. 文字更新后执行 `research.library sync --write`，再用 `sync --check` 核对。实验归档成功后自动同步，页面失败只重试同步。
6. 查全库用 `doctor`，查依赖用 `impact 路径或编号`。正式交接执行 `doctor --release --base 上次已接受的提交号`。命令前缀与依赖见 [README](README.md)，退出码见[规范](research/GUIDE.md)。

## 怎么跑

在项目根目录使用按 [README](README.md) 安装依赖的 Python 3.13 环境。

```bash
PY=.venv/bin/python

# 1. 运行全量单元测试
$PY -m pytest tests/ -v

# 2. 聚合指定年份 10W 可交易品种分钟 K 线与每日元数据（可传 2025,2026）
$PY scripts/build_bars.py --years 2026 --symbols FEASIBLE_10W --workers 6

# 3. 运行机械出场底座冒烟回测（对比过线回破 vs 普通限价）
$PY scripts/run_exit_smoke.py --year 2026 --capital 100000
```
