---
id: R-EXIT-001
title: 同一批成交在什么时点推平保
step: exit
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 未决定
implementation_status: 研究脚本
reproduction: L3
effect_validation: 样本内逐笔结果
experiments: [E-EXIT-001-001]
depends_on:
  theory: [docs/strategy-logic.md, docs/backtest-parameters.md]
  calculation: [DS-EXIT-001-001, src/exit_engine.py, src/paths.py, research/breakeven/analysis.py]
  decision: []
---

# 同一批成交在什么时点推平保

[离线逐笔对比](../../experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/comparison.html) · [实验定义](../../experiments/E-EXIT-001-001/experiment.json) · [冻结数据](../../datasets/DS-EXIT-001-001/dataset.json) · [首跑结果](../../experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/result.json) · [复算结果](../../experiments/E-EXIT-001-001/runs/RUN-20261230T015139668077Z/result.json) · [研究索引](../../README.md)

**这批样本里，不推平保的逐笔净额高于 1R，但差额对 BU2601 很敏感。** 去掉 2025-12-04 的 BU2601 后，三个入场方案的差额都变为负值。现有数据不足以据此改变平保规则，正式引擎的默认值仍为 1R。

## 怎么看结果

离线页默认按跨方案去重成交展示。选 A、B 或 C 可还原相应入场方案，点选平保规则查看相对 1R 的出场日期、价格、原因及净额差异。勾选「只看出场有变化的成交」仅筛选明细。可先选 B 和「不推平保」，查看 4 笔出场有变化的成交。

| 入场方案 | 笔数 | 不推平保 | 0.5R | 1R | 1.5R | 不推平保减 1R | 剔除 BU2601 后的差额 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A · 5m，分形 1 | 13 | 86.43 | −703.65 | −763.65 | −1,353.66 | +850.08 | −370.04 |
| B · 3m，分形 1 | 13 | 5,844.38 | 3,419.43 | 4,759.30 | 4,404.30 | +1,085.08 | −135.04 |
| C · 3m，分形 2 | 17 | 1,692.14 | 507.20 | 1,177.07 | 252.06 | +515.07 | −705.05 |
| 跨方案去重 | 28 | 4,350.38 | 1,895.40 | 2,565.27 | 2,530.26 | +1,785.11 | −655.13 |

单位为元。A/B/C 指入场微观周期和分形参数，与 [Step 3 的三个转向处理方案](../step-3/R-S3-011-turn-confirmation.md)含义不同。跨方案去重行用来看重复覆盖，不能当作可同时执行的账户组合。

**敏感性检查。** 这一天 A 在 10:30:04.500 以 2960 做空，B、C 都在 10:09:08.000 以 2961 做空。两种实际成交各贡献 +1,220.12 元的差额。按方案各扣一次，跨方案去重则扣两次。事后剔除只是检查结论对同一段行情的依赖，没有把剔除条件加入策略。

## 研究过程与证据

1. 从 [43 条穿价记录](../../../output/entry_fills.csv)开始。入场交易日为 2025-05-15 至 2026-05-28，结果最晚到 2026-06-01。原清单保留来源参数组合，本实验未重建上游从候选池生成信号的过程。
2. 用真实合约、方向、入场交易日、穿价时刻和挂价构成 `fill_id`。43 条方案记录对应 28 笔成交。按[取样程序](../../breakeven/build.py)从首次匹配的成交量递增快照开始，去掉 5m 入场根穿价前的行情，保留至四组均已出场。冻结 [19 份合约参数](../../datasets/DS-EXIT-001-001/specs.csv)、[43 条带止损档的信号](../../datasets/DS-EXIT-001-001/signals.csv)和 [3,920 根行情](../../datasets/DS-EXIT-001-001/paths.csv)。当前样本无须额外 Tick 裁决，新的歧义样本需另存相应成交证据。
3. [回放程序](../../breakeven/analysis.py)调用[正式出场引擎](../../../src/exit_engine.py)。初始资金 10 万元，单品种目标预算 5%，按实际保证金计算止损，目标 2R，使用过线回破模式及引擎的费用与滑点口径。仅改变推平保触发距离，关闭时保留原止损。推到入场价仍可能因费用、滑点或跳空产生损失。
4. [172 条逐笔结果](../../experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/trades.csv)按 `scheme + fill_id + be_rule` 核对唯一性。同一成交的不同方案保留归属。用[核验程序](../../breakeven/audit.py)按主键与[历史四组表](../../../output/breakeven_trades.csv)及 [1R 原表](../../../output/fill_trades.csv)逐字段对过，原有字段均一致。旧脚本 `scripts/compare_breakeven.py` 现在仅打印汇总，原表作为历史参照保留。
5. 1R 下 43 条记录有 41 条跨日，去重后为 26/28。四组间出场交易日有变化的为 22 条，去重后为 13 笔。`exit_bar_time` 取出场 5m 线起点，成交当根从穿价时刻开始。结果按 `known_by_date` 在出场交易日结束后使用。比较多条规则时按同一成交最晚的出场交易日隔离样本。

## 接手和复核

使用[项目环境](../../../README.md)在仓库根运行。前两条只读，第三条追加复算，执行者换成实际名称。最后一条要有本机 Tick、5m 行情、每日 ATR 和原表，重建过程只读。

```bash
PY=.venv/bin/python
$PY -B -m research.manage check E-EXIT-001-001
$PY -B -m research.manage status E-EXIT-001-001
$PY -B -m research.manage run E-EXIT-001-001 Codex --compare RUN-20261230T015138652598Z
$PY -B -m research.manage rebuild E-EXIT-001-001
```

同一台机器已从原行情重建并在无外部行情的临时副本中复算。离线页已检查切换方案、规则和变化筛选。独立研究者复现仍待完成。下一步等整体程序完成后，固定信号来源和样本切分，再检验持仓时长变化引起的资金占用及后续开仓差异。
