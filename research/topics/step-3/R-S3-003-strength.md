---
id: R-S3-003
title: 谁先转向、谁回调浅、谁还在继续恢复？
step: 3
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 用户采纳
implementation_status: 研究脚本
reproduction: L1
effect_validation: 过程指标
experiments: []
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S345-001, research/step3_confirmation/study.py, research/step3_confirmation/window.py]
  decision: [D-S3-002, D-S3-003]
---

# 谁先转向、谁回调浅、谁还在继续恢复？

[研究索引](../../README.md) · [数据说明](../../datasets/DS-S345-001/dataset.json) · [共同交易时段、幅度与转向](../../decisions/D-S3-002-common-sessions.md) · [恢复速度与强弱判断顺序](../../decisions/D-S3-003-priority.md)

三胶案例中 BR 从低点恢复最多，极值根收盘后却回吐了 100 点。转向时间、力度和后续速度要分开看。

[幅度与速度](../../datasets/DS-S345-001/rank.csv) · [有效转向](../../datasets/DS-S345-001/turn.csv) · [三胶算例](../../datasets/DS-S345-001/rebound.csv)

## 回调深浅先统一分母

按[正式比较口径](../../../docs/entry-sop.md#在同一窗口比较强弱)，P0 取各品种共同起点的收盘，A = P0 × W−1 锁定的 26 周期日线相对 ATR。做多取 max(0, P0 − Lw) / A，做空取 max(0, Uw − P0) / A。Lw、Uw 来自板块窗口，和 Step 2 从各自推动终点起算的极值分开。

在 14 板块日盘 7,423 组首次承压时，百分比与 ATR 领先集合无交集的有 1,622 组。两法都唯一领先的 7,418 组中，领先者向不利方向移动一跳后，分别有 1,754 和 1,816 组被反超。改按各自推动回吐比，60m 分形 3 时全员有可比推动的仅 112 组。此项用旧聚合，不能混入成交快照复核的转向表。

## 先见极值和先确认是两件事

[转向](../../../docs/entry-sop.md#谁先企稳或滞涨)最早在极值根之后的完整共同收盘确认。做多须严格高于低点根最高价，做空反向。退回或相等取消，重新越过重新计时。只有严格刷新才更换极值根。比较当前连续有效的首次确认时刻，同时确认保留并列。

从日盘首次承压后还有三根的 6,131 组取 18,784 个品种观察。第一根未刷新极值的有 7,280 个。收盘严格越过的 1,881 个中，302 个在随后两根再破极值。盘中越过但收盘没有越过的 1,676 个中，687 个再破。各判法有重叠。另有 498 个虽收过旧转向价但同根刷新极值，不能当根确认。

## 力度和速度的起点不同

做多力度 F = (C − Lw) / A，速度 V = (C − Ce) / A / N。做空分别用 Uw − C 与 Ce − C。Ce 是首次形成当前极值那根的收盘。N 数到当前，N_turn 只数到确认。极值根或重置当根 V 留空。退回转向价不会改写 Ce。

2026-03-27 日盘，三胶均于 14:15 形成窗口最低价。14:45 的 BR2605 从 17620 恢复到 17820，F 为 0.248，但比 Ce 17920 低 100 点，V 为 −0.124。NR2605 的 F 为 0.218，V 为 +0.095。对照[回调排名](../../interactive/rubber-pullback-metrics.html)、[转向时间](../../interactive/rubber-turning-times.html)与[反弹幅度](../../interactive/rubber-rebound-pace.html)，后者切换起算价即可看出回吐。

## 复核与交接

7,423 组中有 5,879 组共同恢复，在再次承压前第一次全员 N ≥ 1 的有 4,185 组。去掉全员速度非正的 39 组，对照旧式 F/N，4,146 组中 1,231 组换人。能再看一根的 1,013 组中，新旧各占优 504 组，5 组持平。全员具备速度是本次取样限制。

**未完成。** 缺全体逐点排名和被排除样本。参考[快照差异](../../../docs/backtest-parameters.md#板块样本的数据边界)，123,460 根历史行情有 620 根高低价不同。复核时固定同一版本、同一时刻，每次只换一个判断。
