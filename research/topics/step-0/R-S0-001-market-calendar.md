---
id: R-S0-001
title: 盘前可用哪个合约，哪一天的波动率可以用？
step: 0
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 用户采纳
implementation_status: 正式程序
reproduction: L2
effect_validation: 过程指标
experiments: []
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S012-001, src/atr_and_universe.py, src/tick_aggregator.py, config/contract_specs.json, tests/test_atr_and_universe.py, tests/test_tick_aggregator.py]
  decision: [D-S0-001, D-S0-003, D-S0-004]
---

# 盘前可用哪个合约，哪一天的波动率可以用？

[研究索引](../../README.md) · [归档数据说明](../../datasets/DS-S012-001/dataset.json) · [每周锁定相对 ATR](../../decisions/D-S0-001-weekly-atr.md) · [全板块先选优，资金后检查](../../decisions/D-S0-003-sector-before-funding.md) · [补齐换月后新合约的历史](../../decisions/D-S0-004-roll-history.md)

盘前锁定上一交易日的真实主力。日线背景更新到昨收，周相对 ATR 从本周首个交易时段起锁定。换月时回看新合约自己的行情。

## 数据覆盖与适用边界

[盘前边界](../../../docs/entry-sop.md#决策时点与数据边界)要求用 D−1 的主力，D 的全天主力只能在收盘后确定。日线普通连续序列可用于方向和波动率。实际结构、持仓和出场跟踪同一真实月度合约。盘前选定的合约当天可能已掉出前两位，仍须保留。丙烯只取 PL.ZCE，不能混入同名合约或带后缀的序列。

补录时核对[配置](../../../config/contract_specs.json)共 58 个品种、23 个分组。2025 和 2026 年的 3m、5m、30m、60m 各有 58 个文件，合计 464 个。主力映射和每日 ATR 到 2026-06-26，取 2025-01-02 至 2026-06-05 各有 19,538 个品种日，交易日共 343 个，品种日键没有重复。文件存在不能证明每个时段都有成交或全程持仓可追。Step 1～2 试验最后确认日为 6 月 4 日，后续观察只到 5 日。

## 两个会改变研究样本的例子

- **换月。** [跨年测试](../../../tests/test_tick_aggregator.py)里往前取 20 个交易日只得到 79 根，须再取第 21 天。补齐真实合约历史后，[原影线组](../../topics/step-2/R-S2-001-support-resistance.md)从 649 段扩至 666 段。缺失交易日不能跨过，不能拿旧合约的价格补新合约。
- **周中跨档。** [MA 六日切片](../../datasets/DS-S012-001/weekly.csv)记录 2026-03-02 至 06 均引用 02-27 的 2.3794%，止损档为 10%。03-04 收盘日值已到 2.7991%，03-09 才按 03-06 的 3.1204% 换到 12%。旧仓初始风险保持。日线绝对 ATR26 仍随 D−1 更新。

分档的 1% 和 2.5% 两端均属 10% 档，低于下界用 8%，高于上界用 12%。[SOP 0.4](../../../docs/entry-sop.md#04-每周锁定相对-atr-和止损档位)的 4% 异动标记不触发额外停手。

## 复核与交接

[核验归档](../../README.md#复核补录资料)后，按 [周锁定测试](../../../tests/test_atr_and_universe.py)复查节假日首日、周基准缺失和前主力掉出前两位。重看 MA 时按交易日、品种匹配元数据，先核周基准日，再核周值。

**未完成。** 历史研究使用的逐日主力、连续回看长度和缺口清单未完整留存。当前元数据指纹只说明归档时的文件状态。
