---
id: R-S0-003
title: 权益跨档后，次日预算和手数怎样确定？
step: 0
updated: "2026-12-30"
research_status: 阶段结论
decision_status: 用户采纳
implementation_status: 已完成程序验证
reproduction: L3
effect_validation: 未验证
experiments: []
depends_on:
  theory: [docs/entry-sop.md, docs/backtest-parameters.md]
  calculation: [DS-S012-001, src/exit_engine.py, src/paths.py, tests/test_exit_engine.py, config/contract_specs.json]
  decision: [D-S0-002]
---

# 权益跨档后，次日预算和手数怎样确定？

[研究索引](../../README.md) · [归档数据说明](../../datasets/DS-S012-001/dataset.json) · [资金档位、手数与账户上限](../../decisions/D-S0-002-account-limits.md)

每档 10 万元，升降按每个目标档连续 5 个交易日独立确认，次日生效。预算取档位的 5%，单手上限为预算的 1.5 倍。

## 五天记录说明什么

[五组独立算例](../../datasets/DS-S012-001/equity.csv)从 [SOP 0.1～0.2](../../../docs/entry-sop.md#01-确定今天的资金档位)取值。开市无交易也记收盘，夜盘、日盘合记一个交易日。第五天收盘确认的新档第六天才用，不调整原仓。

| 当前档与五次收盘，单位万元 | 次日档 | 判断 |
|---|---:|---|
| 10 → 20、20、20、20、30 | 20 | 30 万只达到一天 |
| 30 → 20、20、20、20、10 | 20 | 10 万只达到一天 |
| 10 → 20、20、19、20、20 | 10 | 第三天中断 |
| 20 → 连续五天 10 | 10 | 降档满五天 |
| 10 → 连续五天 8 | 10 | 10 万为最低正档 |

连续五天达到更高的多个档位时，取满足条件的最高档。10 万与 20 万的预算分别为 5,000 和 10,000 元，单手上限相应为 7,500 和 15,000 元。

## 盘前与发单之间

盘前用锁定合约昨收估算，计划阶段再按拟挂价和常规保证金复核。取经济乘数，单手保证金须为正，恰等于上限也可以。比值为 2.5 手时取 2 手。RB2605 价格 3100、预算 5000 的测试得到 2 手，占用 6200 元，目标预算没有限制最终实际占用。总额再交给[账户额度](../../topics/step-0/R-S0-004-account-occupancy.md)检查。

**边界待定。** [档位程序](../../../src/exit_engine.py)在连续五次收盘权益为零的输入下会得到零档。现行文字只举了正权益低于 10 万的情形。零或负权益单列，未据此新增停手、恢复或清算规则。

## 复核与交接

用[项目环境](../../../README.md)在根目录复查。参数化测试覆盖升降、中断、单手边界及半手取偶。

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_exit_engine.py -k 'step_tracker or equity_level or interrupted or lot_limit or exact_margin'
```

**未完成。** 缺真实逐日权益及跨档后订单变化记录。程序算例不覆盖完整交易账户与收益。
