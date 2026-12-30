---
id: R-S5-004
title: 43 条穿价记录能追到哪些在池候选和模拟成交？
step: 5
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 未决定
implementation_status: 研究脚本
reproduction: L2
effect_validation: 样本内逐笔结果
experiments: [E-EXIT-001-001]
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S345-001, research/step3_confirmation/entries.csv, DS-S012-001, DS-EXIT-001-001, output/entry_fills.csv, research/step3_confirmation/signals.csv, output/fill_trades.csv, output/breakeven_trades.csv, scripts/run_fill_exits.py]
  decision: [D-S0-003, D-S5-001]
---

# 43 条穿价记录能追到哪些在池候选和模拟成交？

[研究索引](../../README.md) · [数据说明](../../datasets/DS-S345-001/dataset.json) · [全板块先选优，资金后检查](../../decisions/D-S0-003-sector-before-funding.md) · [完整程序就绪后再做最终回测](../../decisions/D-S5-001-defer-backtest.md)

43 条方案记录按信号去重为 31 个，按成交去重为 28 笔。其中 6 条方案记录对应 4 个不同信号，触发时都还没有可比窗口。

[来源关联](../../datasets/DS-S345-001/sources.csv) · [逐方案汇总](../../datasets/DS-S345-001/fills.csv)

## 按问题选择关联键

[穿价清单](../../../output/entry_fills.csv)含 A、B、C 各 13、13、17 条。合约、方向、交易日、触发收盘时刻和挂价相同才算同一信号，共 31 个。将触发收盘换成实际穿价时刻得到 28 笔模拟成交，沿用[冻结信号](../../datasets/DS-EXIT-001-001/signals.csv)的 fill_id。看各方案要保留 43 行。

把每条 source_pairs 按完整组合展开，得到 23 种组合的 173 条关联。按组合、合约、方向、首次入池交易日查[现版入池表](../../step3_confirmation/entries.csv)，每条恰有一个候选，共涉及 95 个不同 pid。56 条与入池同收盘，117 条晚于入池。旧信号无 B/E 和轮次，14 组新旧计数有差异，不能据此确认历史身份，更不能证明当时已被优选。

| 按信号时已知信息划分 | 方案记录 | 不同信号 | 模拟成交去重 | 展开后的来源关联 |
|---|---:|---:|---:|---:|
| 在研究板块范围外 | 13 | 9 | 8 | 42 |
| 信号后才首次可比 | 6 | 4 | 4 | 30 |
| 信号时有可比窗口 | 24 | 18 | 16 | 101 |
| 合计 | 43 | 31 | 28 | 173 |

触发时尚无可比窗口的四个信号是 V2509 在 2025-07-17 交易日的 21:51 和 09:45、SH2601 在 2025-11-04 的 09:48、BU2603 在 2026-02-03 交易日的 22:00。后两者分别被 B 与 C 同时记录。

[信号状态表](../../step3_confirmation/signals.csv)按当时最近共同收盘取值。有窗口的 24 条中，已确认 10 条、刷新极值 7 条、尚未确认 5 条、重置 2 条。首次可比和触发前最后一次判断是两个时点。V2509 的 21:51 信号不能用日盘结果追认。A/B/C 在这里表示[微观参数](R-S5-003-micro-period.md)，与[板块转向方案](../step-3/R-S3-011-turn-confirmation.md)独立。

## 从哪一步可以复算

[发单与撮合](../../../docs/entry-sop.md#发单撤单与成交)使用触发收盘之后、撤单生效之前的新增成交，买价严格跌穿、卖价严格升穿才按挂价模拟成交。TA2509 在 14:25:15 只触及 4812，14:26:15 到 4810 才穿价。没有排队回报，无法判断部分成交。未能判断先后的事件保持未知。

[出场脚本](../../../scripts/run_fill_exits.py)从给定穿价清单开始。模拟引擎从下一行检查风险，prepare_fill 把入场时刻和成交当根余段拆开，避免使用此前高低点或遗漏当根风险。[相关测试](../../../tests/test_fill_exits.py)覆盖平触和成交后止损。原行的 exit_bar_time 是 5m 所在桶起点。

[逐笔结果](../../../output/fill_trades.csv)在 1R 推平保下各方案净额分别为 −763.65、+4,759.30、+1,177.07 元。按 10 万档逐笔独立核算。对照[四档明细](../../../output/breakeven_trades.csv)共 172 行，可打开[推平保交互页](../../experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/comparison.html)切换范围。该[出场试点](../exit/R-EXIT-001-breakeven.md)只复现给定成交之后的结果。

## 复核与交接

在项目根执行 `.venv/bin/python -B research/datasets/DS-S345-001/verify.py`。先按 scheme 与信号键查来源，再按 fill_id 看重复成交。脚本会核对 43 条输入、四档信号覆盖和 1R 基准逐笔字段。

**未完成。** 缺优选、发单生效、冻结、仅触价、目标先到、撤单与未成交记录。已确认的是[最终回测的安排](../../decisions/D-S5-001-defer-backtest.md)。具体入场与平保参数仍未选定，不能把各方案净额合并成账户收益。
