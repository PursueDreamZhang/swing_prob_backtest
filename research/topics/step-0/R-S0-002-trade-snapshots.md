---
id: R-S0-002
title: 收盘相同，为什么转向时刻仍可能不同？
step: 0
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 未决定
implementation_status: 研究脚本
reproduction: L1
effect_validation: 过程指标
experiments: []
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S012-001, DS-S3-011-001, src/tick_aggregator.py, research/step3_confirmation/study.py, config/contract_specs.json]
  decision: []
---

# 收盘相同，为什么转向时刻仍可能不同？

[研究索引](../../README.md) · [归档数据说明](../../datasets/DS-S012-001/dataset.json)

原 30m 聚合与新增成交快照的比较中，123,460 根有 620 根高低价不同。收盘都相同，极值根给出的转向价却可能改变。

## 哪些价格实际成交过

[原板块对照](../../../docs/backtest-parameters.md#板块样本的数据边界)按同一真实合约、同一交易日的时间顺序，只保留累计成交量比上一条增加的快照，第一条与零比。日盘 82,908 根有 367 根变化，共同夜盘 40,552 根有 253 根变化。按极值拆分则是高点 313、低点 307。两种分法都合计 620 根。共同夜盘只含 11 个板块、274 个交易日，排除非共同交易时段。

| 比较范围 | 首个转向领先者或确认时间变化 | 组数 |
|---|---:|---:|
| 日盘 | 4 | 7,423 |
| 夜盘接日盘 | 9 | 5,987 |

这是板块窗口的历史对照。不能直接换算成 Step 2 入池变化率或账户收益。

## 两个可追溯的分歧

- BR2509 在 2025-08-06 交易日 21:30～22:00 的原低点 11470 来自无新增成交快照，复核为 11475。做空时 23:00 收 11470，前一口径是相等，后一口径才满足严格下破。
- PL2605 的[预检记录](../../datasets/DS-S3-011-001/dataset.json)显示 2026-03-20 的极值根高点从 8696 变为 8678。11:15 收 8686，入池从时段 16 提前到 15。可在[在池表](../../datasets/DS-S3-011-001/membership.csv)查该日 15 号时段。这个案例与上表的板块统计分开使用。

[配置](../../../config/contract_specs.json)的 UR 夜盘与样本实际时段、Y/P 固定 2 元跳价与手册记载的 2026-04-10 起历史分段有差异。保留原研究口径，正式配置未在此次补录中变更。

## 复核与交接

[核验归档](../../README.md#复核补录资料)后，按真实合约、交易日、30m 收盘时段查[研究取数](../../step3_confirmation/study.py)。[菜粕回放](../../interactive/meal-retest-window.html)可看收盘判断，盘中成交顺序仍需 Tick。

**未完成。** 需找回逐根差异、当时的合约与交易时段版本。原始快照筛选对全部历史选样的影响待单独验证。
