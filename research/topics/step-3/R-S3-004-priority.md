---
id: R-S3-004
title: 回试、转向、深浅和恢复指向不同品种时怎样取舍？
step: 3
updated: "2026-12-31"
research_status: 阶段结论
decision_status: 用户采纳
implementation_status: 研究脚本
reproduction: L2
effect_validation: 过程指标
experiments: [E-S3-011-002, E-S3-011-003]
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S345-001, research/step3_confirmation/study.py, research/step3_confirmation/window.py, research/step3_confirmation/mixed.csv]
  decision: [D-S3-003, D-S3-004, D-S0-003]
---

# 回试、转向、深浅和恢复指向不同品种时怎样取舍？

[研究索引](../../README.md) · [数据说明](../../datasets/DS-S345-001/dataset.json) · [恢复速度与强弱判断顺序](../../decisions/D-S3-003-priority.md) · [全板块先选优，资金后检查](../../decisions/D-S0-003-sector-before-funding.md)

先看最近回试和转向有效性，再比较深浅、恢复和确认先后。3/3 样本的 11 个分歧时点只来自两对推动。

[六类冲突](../../datasets/DS-S345-001/conflicts.csv)

## 单项之间的冲突

[正式顺序](../../../docs/entry-sop.md#怎样取舍)先看最近共同回试谁守住旧极值，再检查有效转向。按[方案 A](../../decisions/D-S3-004-turn-evidence.md)，条件相近时优先已确认者，有其他明确相对优势的未确认者也可入选。结构相近时优先看浅回调，随后把力度和后续速度放在一起看，确认时间只作辅助。证据不清就等。全板块先比较，选定后才查账户，无法执行不递补。

[六类冲突](../../../docs/backtest-parameters.md#强弱证据冲突时怎样取舍)从首次共同恢复到再承压前，取第一次全员 N ≥ 1 且至少两者已转向的收盘，有 2,287 组。其中 1,857 组有下一根完整共同 30m。只比较全板块两项各自唯一领先、彼此不同且都已转向的品种，每行分母不同，允许重叠。

**反例。** 浅回调与力度大冲突的 1,043 组中，下一根标准化顺向变化分别占优 573、463 组，持平 7 组。只一方守住原极值时却分别是 7、24 组。力度与速度冲突的 478 组中各占优 238、234 组，6 组持平。换一个评价指标就可能改变比较结果。见[三胶冲突图](../../interactive/rubber-strength-conflicts.html)。

## 实际在池的分歧另查

[在池冲突明细](../../step3_confirmation/mixed.csv)只在同一组合、板块、交易日、共同收盘序号和方向内同时存在已确认与未确认时保留成员。跨 25 组有 231 行，拿掉组合后按 sector、day、ix、sg 去重为 30 个时点，分布于 12 日。这里统计的是转向状态有分歧，和六种单项排名冲突定义不同。

只取 3/3 的 22 行，BR2604 与 RU2605 占 6 个时点，BU2601 与 FU2601 占 5 个时点。连续状态不能当成 11 次独立交易。参考[转向专题](R-S3-011-turn-confirmation.md)和[菜粕回放](../../interactive/meal-retest-window.html)，旧回试优势、自身在池资格、重置后新转向各有失效时刻。

## 复核与交接

按[资料核验](../../README.md#复核补录资料)检查来源。用[范围对照](../../experiments/E-S3-011-002/runs/RUN-20261230T015137480565Z/comparison.html)区分首轮与再入池。L2 仅覆盖在池分歧，六类冲突仍只有汇总。

**未完成。** 当时的人工优选、切换及放弃理由未留存。[分歧回放](../../experiments/E-S3-011-003/runs/RUN-20261230T073454274057Z/comparison.html)可遮住后续行情，在同一组合中对照 A、B、C。[32 个配对](R-S3-011-turn-confirmation.md#同板块的真实分歧)中，仅一组由未确认者单独守住旧极值。未记录的旧判断保持未知。
