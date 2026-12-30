---
id: R-S0-004
title: 已选中一个品种，账户是否还能发单？
step: 0
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 用户采纳
implementation_status: 正式程序
reproduction: L2
effect_validation: 未验证
experiments: []
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S012-001, src/exit_engine.py, scripts/run_exit_smoke.py, tests/test_exit_engine.py, DS-S3-011-001]
  decision: [D-S0-002, D-S0-003]
---

# 已选中一个品种，账户是否还能发单？

[研究索引](../../README.md) · [归档数据说明](../../datasets/DS-S012-001/dataset.json) · [资金档位、手数与账户上限](../../decisions/D-S0-002-account-limits.md) · [全板块先选优，资金后检查](../../decisions/D-S0-003-sector-before-funding.md)

所有板块成员参与行情比较。选定后才检查准入、同向占用及当前权益 90% 的保证金额度，无法执行就结束本轮，不自动递补。

## 资金影响执行的时点

[Step 0 名单](../../../docs/entry-sop.md#02-计算单品种预算和单手上限)用于核对执行资格。资金档位尚未改变，当前权益也能独立改变[账户额度](../../../docs/entry-sop.md#03-检查账户剩余额度和板块占用)。同品种不加仓，同板块同向已有仓位或待成交开仓单不再重复发单。没有额外的品种数、总风险、回撤或连亏停手机制。

[测试](../../../tests/test_exit_engine.py)固定持仓 80,000 元和冻结 4,000 元。权益 100,000 元时，新单 6,000 元恰好允许，6,000.01 元被拒。权益降到 90,000 元时，占用已超过 81,000 元，新单 1 元仍被拒。被动超限按原计划管理已有持仓。

## 入池仍可能不能开仓

在[换月补齐记录](../../../docs/backtest-parameters.md#固定同一批波段比较带宽)中，PL2603 于 2025-11-04 入池。昨收 6074，乘数 20，常规保证金率 10%，每手 12,148 元，超过 10 万档单手上限。查[推动表](../../datasets/DS-S3-011-001/pushes.csv)可见 E 为 5991 的空头记录。可以入池参加比较，若优选则跳过，不能推定它当时胜出。

[冒烟脚本](../../../scripts/run_exit_smoke.py)使用占位信号，执行时按 5m 估值，检查持仓冲突和总额度，待成交冻结额传零。它不能检验真实挂单与其他机会的先后关系。

## 复核与交接

用 [Step 0 测试命令](../../README.md#复核补录资料)核对额度边界。完整订单回放须从发单前权益和占用开始，按真实时间记录冻结、部分成交转持仓、撤单释放及提保。

**未完成。** 需要同一行情下的事前优选、放弃理由和订单事件，才能核对变更资金后优选不变、超限不递补及冻结不重复。
