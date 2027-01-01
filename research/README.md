# 研究索引与交接清单

[打开研究首页](index.html) · [交互图册](interactive/index.html) · [研究管理规范](GUIDE.md) · [当前入场 SOP](../docs/entry-sop.md) · [策略原理](../docs/strategy-logic.md) · [回测参数手册](../docs/backtest-parameters.md) · [数据模型](../docs/data-model.md)

<!-- catalog:start -->
## 研究目录

24 个专题 · 12 条决定 · 4 个实验 · 8 次运行 · [交互图册（12）](interactive/index.html)

| 专题 | 决定状态 | 实验与运行次数 |
|---|---|---|
| [R-S0-001　盘前可用哪个合约，哪一天的波动率可以用？](topics/step-0/R-S0-001-market-calendar.md) | 用户采纳 | — |
| [R-S0-002　收盘相同，为什么转向时刻仍可能不同？](topics/step-0/R-S0-002-trade-snapshots.md) | 未决定 | — |
| [R-S0-003　权益跨档后，次日预算和手数怎样确定？](topics/step-0/R-S0-003-capital-sizing.md) | 用户采纳 | — |
| [R-S0-004　已选中一个品种，账户是否还能发单？](topics/step-0/R-S0-004-account-occupancy.md) | 用户采纳 | — |
| [R-S1-001　日线方向何时暂停，区间与趋势冲突时听谁的？](topics/step-1/R-S1-001-daily-direction.md) | 未决定 | — |
| [R-S1-002　缩短确认等待，看到的是同一段推动吗？](topics/step-1/R-S1-002-swing-identity.md) | 未决定 | — |
| [R-S1-003　2/4、1/5 和 3/3 的机会差在哪里？](topics/step-1/R-S1-003-fractal-grid.md) | 未决定 | — |
| [R-S2-001　支撑压力带改变的是触带还是失效？](topics/step-2/R-S2-001-support-resistance.md) | 用户采纳 | — |
| [R-S2-002　触带后多等一根 30m，能过滤掉什么？](topics/step-2/R-S2-002-close-turn.md) | 用户采纳 | — |
| [R-S2-003　什么情况下结束旧推动，什么进度可以带到次日？](topics/step-2/R-S2-003-pool-lifetime.md) | 用户采纳 | [E-S3-011-002 × 2](experiments/E-S3-011-002/experiment.json) |
| [R-S2-004　哪些条件只适合提醒，哪些会排除有效观察？](topics/step-2/R-S2-004-pullback-alerts.md) | 未决定 | — |
| [R-S3-001　板块何时开始比较，恢复一根后要不要换起点？](topics/step-3/R-S3-001-common-window.md) | 用户采纳 | — |
| [R-S3-002　只剩部分成员交易时，哪个收盘还能用来比较？](topics/step-3/R-S3-002-sessions.md) | 用户采纳 | — |
| [R-S3-003　谁先转向、谁回调浅、谁还在继续恢复？](topics/step-3/R-S3-003-strength.md) | 用户采纳 | — |
| [R-S3-004　回试、转向、深浅和恢复指向不同品种时怎样取舍？](topics/step-3/R-S3-004-priority.md) | 用户采纳 | [E-S3-011-002 × 2](experiments/E-S3-011-002/experiment.json) · [E-S3-011-003 × 2](experiments/E-S3-011-003/experiment.json) |
| [R-S3-011　已经入池，还要等板块窗口再次确认转向吗](topics/step-3/R-S3-011-turn-confirmation.md) | 用户采纳 | [E-S3-011-001 × 2](experiments/E-S3-011-001/experiment.json) · [E-S3-011-002 × 2](experiments/E-S3-011-002/experiment.json) · [E-S3-011-003 × 2](experiments/E-S3-011-003/experiment.json) |
| [R-S3-012　成交前，强弱优势能保留多久，何时重新选品或撤单？](topics/step-3/R-S3-012-reselection.md) | 未决定 | [E-S3-011-002 × 2](experiments/E-S3-011-002/experiment.json) · [E-S3-011-003 × 2](experiments/E-S3-011-003/experiment.json) |
| [R-S4-001　哪些挂价能同时放下止损和 2R 目标？](topics/step-4/R-S4-001-price-space.md) | 未决定 | — |
| [R-S4-002　等待板块转向期间，有多少合格报价被提前穿过？](topics/step-4/R-S4-002-static-crossing.md) | 未决定 | [E-S3-011-002 × 2](experiments/E-S3-011-002/experiment.json) |
| [R-S5-001　静态价格被穿过之前，是否已形成可挂的买卖点？](topics/step-5/R-S5-001-first-crossing.md) | 未决定 | — |
| [R-S5-002　第一买卖点在哪一步被挡住，提前入池或重画箱体能改变什么？](topics/step-5/R-S5-002-early-and-boxes.md) | 未决定 | — |
| [R-S5-003　两个周期各有 13 个穿价信号，遇到的是同一批机会吗？](topics/step-5/R-S5-003-micro-period.md) | 未决定 | — |
| [R-S5-004　43 条穿价记录能追到哪些在池候选和模拟成交？](topics/step-5/R-S5-004-order-evidence.md) | 未决定 | [E-EXIT-001-001 × 2](experiments/E-EXIT-001-001/experiment.json) |
| [R-EXIT-001　同一批成交在什么时点推平保](topics/exit/R-EXIT-001-breakeven.md) | 未决定 | [E-EXIT-001-001 × 2](experiments/E-EXIT-001-001/experiment.json) |
<!-- catalog:end -->

## 从哪里接手

**先对齐 Step 1、2 的选样版本，再接 Step 4、5 的逐价与挂单证据。** 目前可以复核指定样本的转向状态，也能从给定穿价清单复算出场。两者之间还缺当时的全板块优选、真实障碍、未触发或被拒绝的机会，以及发单到撤单的完整记录。暂时不能用已成交清单判断六步策略的账户收益。

这份清单按 2026-12-30 项目内可见的代码、手册、表格和页面整理。共 20 项，分三类处理。

- **补录**指已有材料，补齐专题、数据版本、逐条证据或历史口径。找到原始记录即可归档，避免重复计算。
- **补算**列出缺失的比较或核验标准。先找回原样本和选样脚本，无法找回时另建实验并说明差异。手册中尚未验证的参数留待程序完整后统一比较。
- **交互**标明已有页面、可以扩展的内容与缺少的视图。下文每步提出一个新页面方向，均为待办。所有图只解释各自覆盖的案例或样本。

正式规则以 [SOP](../docs/entry-sop.md) 和已确认决定为准。历史对照和研究候选保持原标记。两个试点均为本机复现 L3。此次盘点及补录核对了归档、依赖及明细间的关系，没有重跑原始行情或新增回测。

## 已归档的 Step 0 至 Step 2

2026-12-30 补录 11 个专题，覆盖清单前 10 项。0-1 分成合约与波动、成交快照两题。专题头部记录研究、决策、程序、复现和效果验证各自的状态。[数据说明](datasets/DS-S012-001/dataset.json)登记了 11 张表、186 行算例或汇总的来源、主键、范围和版本。历史汇总未登记为新实验，缺少的原始证据仍列在各步清单中。

| 阶段 | 研究专题与可复核程度 | 用户已确认的决定 |
|---|---|---|
| Step 0 | [昨主力和周 ATR · L2](topics/step-0/R-S0-001-market-calendar.md) · [成交快照 · L1](topics/step-0/R-S0-002-trade-snapshots.md) · [资金与手数 · L3](topics/step-0/R-S0-003-capital-sizing.md) · [占用 · L2](topics/step-0/R-S0-004-account-occupancy.md) | [周锁档](decisions/D-S0-001-weekly-atr.md) · [换月预热](decisions/D-S0-004-roll-history.md) · [账户规则](decisions/D-S0-002-account-limits.md) · [优选后查资金](decisions/D-S0-003-sector-before-funding.md) |
| Step 1 | [日线趋势与区间 · L1](topics/step-1/R-S1-001-daily-direction.md) · [主波段单项 · L1](topics/step-1/R-S1-002-swing-identity.md) · [25 组分形 · L1](topics/step-1/R-S1-003-fractal-grid.md) | 与 Step 2 共用[旧轮失效与保留](decisions/D-S2-003-opportunity-lifetime.md)。趋势暂停和恢复、区间阈值、分形组合仍待决定 |
| Step 2 | [原影线 · L1](topics/step-2/R-S2-001-support-resistance.md) · [收盘转向 · L1](topics/step-2/R-S2-002-close-turn.md) · [跨日与再入池 · L2](topics/step-2/R-S2-003-pool-lifetime.md) · [深度与提示 · L1](topics/step-2/R-S2-004-pullback-alerts.md) | [原转折影线](decisions/D-S2-001-wick-zone.md) · [极值后收盘转向](decisions/D-S2-002-close-turn.md) · [旧轮失效与保留](decisions/D-S2-003-opportunity-lifetime.md) |

**先确认统计对象。** L1 可读原结论及汇总。L2 可追查相应明细，不涵盖所有历史分支。资金专题的 L3 限于本机规则算例。三个阶段均未验证账户收益。[检查补录文件](#复核补录资料)与[试点实验校验](#已有试点与检查入口)分开执行。

## 已归档的 Step 3 至 Step 5

2026-12-30 新增 10 个专题，补充既有转向专题，覆盖清单后 10 项。全套入场研究共 22 个专题，另有 1 个出场试点。[本批数据说明](datasets/DS-S345-001/dataset.json)登记 24 张表、751 行历史汇总、算例和明细。行数包含同一行情的不同统计口径，不能用作独立样本数。

| 阶段 | 研究专题与可复核程度 | 用户决定与待定事项 |
|---|---|---|
| Step 3 | [共同起点与重置 · L1](topics/step-3/R-S3-001-common-window.md) · [双品种与夜盘衔接 · L1](topics/step-3/R-S3-002-sessions.md) · [幅度、转向与恢复速度 · L1](topics/step-3/R-S3-003-strength.md) · [强弱证据冲突 · L2](topics/step-3/R-S3-004-priority.md) · [转向资格 · L3](topics/step-3/R-S3-011-turn-confirmation.md) | [共同起点与重置](decisions/D-S3-001-window-reset.md) · [共同交易时段、幅度与转向](decisions/D-S3-002-common-sessions.md) · [恢复速度与强弱判断顺序](decisions/D-S3-003-priority.md) · [采用方案 A，转向作为选优证据](decisions/D-S3-004-turn-evidence.md)。[B、C 及首根等待](../docs/backtest-parameters.md#入池后是否再等板块转向)待回测 |
| Step 4 | [挂单空间与障碍 · L2](topics/step-4/R-S4-001-price-space.md) · [首次可比与静态穿价 · L2](topics/step-4/R-S4-002-static-crossing.md) | 沿用[现行空间条件](../docs/entry-sop.md#每个候选价使用同一套风控计算)。障碍 E 只用于旧试算 |
| Step 5 | [5m 买卖点与首次穿价 · L1](topics/step-5/R-S5-001-first-crossing.md) · [提前确认与整理区 · L1](topics/step-5/R-S5-002-early-and-boxes.md) · [3m 与 5m 触发对照 · L2](topics/step-5/R-S5-003-micro-period.md) · [信号、订单与成交 · L2](topics/step-5/R-S5-004-order-evidence.md) | [完整程序就绪后再做最终回测](decisions/D-S5-001-defer-backtest.md)。微观周期、分形、整理时长与平保参数仍待统一验证 |

**按研究问题接手。** 核对板块转向先看[首次可比明细](datasets/DS-S345-001/windows.csv)，逐笔追查先按 [来源关联](datasets/DS-S345-001/sources.csv) 的 scheme 和 fill_id 定位。两张表均可用[只读脚本](datasets/DS-S345-001/verify.py)从现有 CSV 逐行核对。早期选样和未触发清单不完整，L2 只覆盖专题注明的明细。六步账户收益仍待验证。

## 先分清三套样本

| 材料 | 统计口径 | 可支持的判断 |
|---|---|---|
| [手册的 25 组分形对照](../docs/backtest-parameters.md#从推动到当日穿价) | 参数组合内相加，16,566 条推动、3,017 条首次入池、960 条有合格价、809 条留有一跳空间、246 条当日静态穿价 | [3m 与 5m 对照](../docs/backtest-parameters.md#两个周期各自重算什么)从 809 条开始，按推动去重得 153 段。静态穿价不要求已有微观买卖点 |
| [当前 25 组统计](step3_confirmation/samples.csv)与[逐条入池表](step3_confirmation/entries.csv) | 16,583 条推动、3,025 条首次入池。其中 696 条在板块范围外、12 条超期、320 条首日首轮无可比窗口，余 1,997 条按推动去重得 430 段 | 首次可比时 317 段已确认，113 段需等，其中 55 段后来确认、58 段到期仍未确认。不能将 430 当作 Step 5 的选样基数 |
| [穿价清单](../output/entry_fills.csv)、[信号对照](step3_confirmation/signals.csv)与[平保试点](topics/exit/R-EXIT-001-breakeven.md) | A/B/C 分别 13、13、17 条。合计 43 条方案记录，按触发信号去重为 31 个，按模拟成交去重为 28 笔。四种平保设置共 172 行 | 可核对给定信号的出场结果。这里的 A/B/C 是微观入场配置，与 Step 3 的三种转向处理方案分开 |

**25 组差异。** [历史汇总 CSV](datasets/DS-S012-001/combinations.csv)及[历史手册](../docs/backtest-parameters.md#从推动到当日穿价)与 `samples.csv` 的 `prior_push / prior_pool` 逐组一致。对比当前 `pushes / admitted`，11 组推动数不同，9 组入池数不同，合计涉及 14 组。下表左为手册，右为当前研究。差值是记录数净变化，同数也可能换样。

| 日线 k / 60m k | 推动数 | 首次入池数 |
|---|---:|---:|
| 1/1 | 658 → 660 | 81 → 82 |
| 1/2 | 636 → 637 | 105（相同） |
| 1/3 | 581（相同） | 126 → 125 |
| 1/4 | 570 → 569 | 131（相同） |
| 2/1 | 744 → 747 | 96 → 99 |
| 2/2 | 749 → 752 | 127 → 130 |
| 2/4 | 549 → 548 | 135（相同） |
| 3/1 | 832 → 833 | 114 → 115 |
| 3/2 | 830 → 833 | 141 → 143 |
| 4/1 | 921 → 922 | 110（相同） |
| 4/2 | 863 → 866 | 150 → 151 |
| 4/3 | 697（相同） | 142 → 141 |
| 5/2 | 820 → 822 | 144（相同） |
| 5/3 | 684（相同） | 137 → 136 |

优先从 3/2、2/4 入手，与 3/3、1/5 对照。按[推动身份定义](step3_confirmation/inputs.json)用合约、方向、B 和 E 的发生时价匹配，先分共同、新增、消失，再定位首次差异是在换月预热、分形确认、成交筛选、旧推动替代还是观察截止。现有档案不足以确定全部原因，不能直接将旧的穿价率套到新样本。

**43 条方案记录能接到哪里。** 展开 `source_pairs` 后得到 173 条来源关联，涉及 23 个分形组合。按组合、合约、方向、穿价交易日对应首次入池日查询，173 条均在当前入池表唯一匹配，首次入池均不晚于触发，其中 56 条同一收盘。这个核对缺少原信号的 B、E 主键，仍需补录。43 条记录中 13 条在本次 14 板块范围外。其余 30 条中，6 条对应 4 个不同信号，触发后才首次可比。另 24 条在触发时有窗口，只有 10 条当时已确认转向。详见[信号时点核对](topics/step-5/R-S5-004-order-evidence.md)。当时的实际优选仍未知。

信号去重使用合约、方向、交易日、触发收盘时间、挂价。成交去重把触发时间换成穿价时刻。只比较已成交样本无法核对被排除或未成交的机会。

## Step 0　盘前数据、预算与占用

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 0-1　[R-S0-001](topics/step-0/R-S0-001-market-calendar.md) · [R-S0-002](topics/step-0/R-S0-002-trade-snapshots.md)。[主力与 ATR](../src/atr_and_universe.py)、[Tick 聚合](../src/tick_aggregator.py)及[跨年测试](../tests/test_tick_aggregator.py)。[手册](../docs/backtest-parameters.md#板块样本的数据边界)记载 123,460 根中有 620 根高低价不同 | 已留甲醇跨周算例。补齐历史各版本每日主力、昨收、周 ATR26 与实际交易时段。列明 UR 夜盘、Y/P 历史跳价和缺失日，保留跨年预热与换月记录 | 找回 620 根差异表，或按同一合约和时段重建，拆分无增量快照对高低价、转向和入池的影响。复核换月及周中跨档不重算 | 在资金页查合约和周档位，差异按日期下钻 |
| 0-2　[R-S0-003](topics/step-0/R-S0-003-capital-sizing.md)。[账户规则](../docs/entry-sop.md#step-0账户准入与盘前准备)、[手数](../src/paths.py)和[资金测试](../tests/test_exit_engine.py)。10 万一档，升降均需连续 5 日，预算 5%，单手上限为预算的 1.5 倍 | 收盘权益序列、逐档满足天数、次日档位、按昨收和拟挂价的两次准入、手数取整 | 跨档、中断、临界保证金和半手取偶算例已核。待查休市与开市无交易、零权益边界及真实账本 | **新增「资金与准入」**，按天查看权益、档位和各品种拒绝原因 |
| 0-3　[R-S0-004](topics/step-0/R-S0-004-account-occupancy.md)。[引擎](../src/exit_engine.py)可检查持仓、冻结和新单合计不超过当前权益 90%。[冒烟脚本](../scripts/run_exit_smoke.py)按零待成交冻结调用 | 补发单、成交、撤单、提保、同板块同向占用及主动放弃记录 | 完整程序中逐事件核对冻结转持仓不重复、撤单释放、超限拒单和不递补。固定行情换资金，优选结果须一致 | 资金页联动订单时间线，分开看冻结与持仓 |

## Step 1　方向与推动

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 1-1　[R-S1-001](topics/step-1/R-S1-001-daily-direction.md)。[趋势与区间](../docs/backtest-parameters.md#日线环境)已有 16,000 个品种日的历史对照。[试点](step3_confirmation/study.py)使用四点趋势 | 补 D−1 可见的高低点、方向、破位与恢复日、区间边界和两类判断冲突时的处理 | 分开复核四点、收盘破位、盘中破位、宽幅震荡与趋势优先。区间宽度、边缘比例保持为候选，追踪哪些品种日改变资格 | 扩展[碳酸锂结构点](interactive/lc-swing-points.html)，逐日揭示失效和恢复 |
| 1-2　[R-S1-002](topics/step-1/R-S1-002-swing-identity.md)。[单项试验](../docs/backtest-parameters.md#step-1-单项对照)有回看长度、分形、持平、换周期与 2.5 ATR 推动幅度对照 | 对齐日线 40～60 根、60m 60～80 根、30m 替代时的实际覆盖时段，保存四点及右侧确认时间 | 逐段查 B、E 相同但确认早晚不同，区分提前确认和换入新推动。旧 D+1 结果与延长观察分开 | 复用结构点图，补 SA2609 与 CS2607 跨周期对照 |
| 1-3　[R-S1-003](topics/step-1/R-S1-003-fractal-grid.md)。[25 组统计](step3_confirmation/samples.csv)与[3/3 全部推动](datasets/DS-S3-011-001/pushes.csv)可查。其他组合主要留有已入池记录 | 补全各组未入池推动、确认时刻和排除原因，找回历史版逐段表，保留版本对应关系 | 按上表先查 14 组数量差异，再查同数异样。2/4 与 1/5 各 18 段静态穿价、重合 8 段属于旧试验 | **新增「分形组合差异」**，在首页已有 25 组表基础上选两组看共同、新增和消失的推动 |

## Step 2　触带、转向与在池轮次

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 2-1　[R-S2-001](topics/step-2/R-S2-001-support-resistance.md)。[带宽对照](../docs/backtest-parameters.md#固定同一批波段比较带宽)固定 666 段。原影线带截至 D+1 收盘有 289 段带内成交、118 段入池 | 补各画法的 Q、带边、首次带内成交和越界收盘。0.20 ATR 共同选样边界与实际影线分开 | 对比单价、原影线、跳价、ATR 对称带和只改一侧。固定样本与放宽选样另算 | 扩展[纯碱与玻璃](interactive/support-resistance-bands.html)，连到首次触带和越界明细 |
| 2-2　[R-S2-002](topics/step-2/R-S2-002-close-turn.md)。[企稳判法](../docs/backtest-parameters.md#企稳和滞涨怎样确认)比较收盘转向、回试、未刷新等。等 1 根与 2 根分别入池 118、117 段 | 补 L/U、转向价、首次触带与首次可确认时刻，平价保留与严格刷新分开 | 固定 D+1，按同一推动比较提前、延迟及错过。另记后两根刷新极值，避免当成止损或撤单 | **新增「入池全过程」**，在 30m 图逐根切换触带、确认、移出及再入池 |
| 2-3　[R-S2-003](topics/step-2/R-S2-003-pool-lifetime.md)。[在池表](datasets/DS-S3-011-001/membership.csv)有 1,424 条，[轮次表](datasets/DS-S3-011-002/cycles.csv)有 155 轮。3/3 累计入池 D 当日 69 段、D+1 为 118 段、样本截止 137 段 | 已核首日与再入池。补旧轮替代、平 E 与严格越 E、刷新极值、日终撤单的逐事件记录，查旧版与现版换月和样本末分类差异 | 复核不同截止日和 E 失效判法。现有移出边界到 K 线末，成交与失效同根须用增量 Tick 判先后 | 在入池页切换观察期限，复用[菜粕回试](interactive/meal-retest-window.html)，补 BR2605 两轮示例 |
| 2-4　[R-S2-004](topics/step-2/R-S2-004-pullback-alerts.md)。[回调与耗时](../docs/backtest-parameters.md#回调比例和耗时要不要设门槛)、接近及穿越提示、[5m 停顿](../docs/backtest-parameters.md#连续-3-根-5m-未刷新极值能提前多久提示)已有汇总 | 补回调比、耗时、距带 0.35 ATR、穿越 0.5 ATR、连续 3 根 5m 提示及未提示样本 | 复核 175 段提示、89 段随后入池，区分提示后刷新和未提示却到位。30%～75% 与 4 根仍属比较项 | 入池页叠加 Y2601 的提示、正式确认和失效时间 |

## Step 3　全板块比较与优选

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 3-1　[R-S3-001](topics/step-3/R-S3-001-common-window.md)、[R-S3-002](topics/step-3/R-S3-002-sessions.md) · [窗口规则](../docs/entry-sop.md#统一比较窗口)、[交易日历](datasets/DS-S3-011-002/calendar.csv)与[冻结行情](datasets/DS-S3-011-001/bars.csv)。5,712 根覆盖有在池记录的 161 个板块日 | 补全市场逐时成员、共同收盘、参照、恢复、回试和重置。独立品种的相关板块需事前确定 | 日盘单算与夜盘接日盘分开。对比双品种门槛、SC 单独时段、UR 休市、换月及跨日延续。区分真休市和整晚缺行情 | 扩展[板块相对强弱](interactive/sector-strength.html)与[共同起点](interactive/common-pullback-start.html)，切换时段及重置规则 |
| 3-2　[R-S3-003](topics/step-3/R-S3-003-strength.md) · [幅度](../docs/backtest-parameters.md#回调幅度用哪种尺度)、有效转向、恢复力度与速度已有案例和部分逐点数据。百分比与相对 ATR 在 7,423 组中有 1,622 组领先集合无交集 | 补每个成员的起点、极值、确认与取消、极值根收盘、有效根数、幅度、力度、速度及并列情况 | 同一时点只换一项，复核次序变化是否传给实际优选。速度在极值当根留空，严格刷新后重计 | 复用[回调排名](interactive/rubber-pullback-metrics.html)、[转向时间](interactive/rubber-turning-times.html)和[反弹幅度](interactive/rubber-rebound-pace.html)，补全样本定位 |
| 3-3　[R-S3-011 转向专题](topics/step-3/R-S3-011-turn-confirmation.md)有三版记录。3/3 首日首轮 94 段中 69 段已确认，另 25 段中 13 段随后确认、12 段到期。含再入池为 96 段、71 段已确认 | 25 组去重后 113 段待确认，55 段随后确认、41 段先离开原轮、17 段到日终未确认。待补全部轮次的移出原因 | 现有 3/3 基准无需重复跑。补查全部 25 组在首次移出及重置后的回试边界 | 复用[范围对照](experiments/E-S3-011-002/runs/RUN-20261230T015137480565Z/comparison.html)，扩展首次分歧定位 |
| 3-4　[R-S3-004 强弱取舍](topics/step-3/R-S3-004-priority.md) · [R-S3-012 优势期限、重选与撤单（待定）](topics/step-3/R-S3-012-reselection.md) · [冲突表](step3_confirmation/mixed.csv)跨 25 组有 231 行、30 个板块方向时点，分布在 12 日。3/3 单独只有 11 个冲突时点、3 日、2 对推动 | 先遮住后续行情，记录 A 与 C 当时会选谁、放弃理由、切换和撤单时刻。缺失的旧判断标未知 | 对照 B 过滤后的候选集合。验证全板块先选、资金后查、无法执行不递补。冲突时点不可按独立交易统计 | [同板块分歧回放](experiments/E-S3-011-003/runs/RUN-20261230T073454274057Z/comparison.html)，先选或放弃再揭示后续。已核 32 个配对，未存人工选择 |

## Step 4　可挂价格与障碍

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 4-1　[R-S4-001](topics/step-4/R-S4-001-price-space.md) · [SOP 多空算例](../docs/entry-sop.md#多空算例)、[交易计划](../src/exit_engine.py)和[静态空间试算](step3_confirmation/study.py)可查。历史研究固定 10 万档，盈利方向以 E 近似 | 补当时已经可见的支撑、压力、最近障碍及其来源和标注时间。真实障碍、E 近似和无法判断分别记录 | 按候选价逐跳复核手数、保证金、取整后风险、止损越界一跳和 2R 不越障碍。[四个算例](datasets/DS-S345-001/plans.csv)已核过，待查真实区间与档位变化 | **新增「逐价空间」**，同图显示结构边界、允许挂价、止损目标和逐价拒绝原因 |
| 4-2　[R-S4-002](topics/step-4/R-S4-002-static-crossing.md) · [首次可比记录](step3_confirmation/entries.csv)中 430 段分为 171 段昨收保证金不通过、166 段无一跳空间、93 段有空间。未确认的 113 段中有 27 段有空间 | 补首次入池、首次可比、实际发单三个时点的候选价集合，分别保留距离和失效时间 | 按相同报价重核严格穿价、先到目标与移出先后。当前 13 条静态提前穿价按合约、方向、日、穿价时刻、挂价去重为 12 次（BU2603 两行同一事件）。均缺实际发单证明 | 逐价页切换 E 与真实障碍，联动 Step 5 的实际箱沿和有效时间 |

## Step 5　微观触发、下单与成交

| 研究项与已有证据 | 待补录 | 待补算与验收 | 交互安排 |
|---|---|---|---|
| 5-1　[R-S5-001](topics/step-5/R-S5-001-first-crossing.md) · [5m 首穿与第一、第四点](../docs/backtest-parameters.md#5m-买卖点能否赶上首次穿价)。历史六组 225 条有一跳空间，去重 99 段。88 条静态首穿对应 39 段 | 补每段从 E 到微观分形、趋势线、反破、回试、画箱和突破的时间。保留没形成形态、形态过早和箱沿不合格的样本 | 恢复从观察池到形态的生成入口。查首穿前实际收完几根、错过后有无新结构、同刻确认是否允许，防止补挂 | **新增「触发与挂单时序」**，上方看 30m 入池，下方看微观形态及订单事件 |
| 5-2　[R-S5-002](topics/step-5/R-S5-002-early-and-boxes.md) · [提前确认](../docs/backtest-parameters.md#提前确认企稳能否赶上第一买卖点)与[整理区画法](../docs/backtest-parameters.md#第一买卖点的小整理区怎样划分)有对照表 | 补六组（2/4、1/5、1/4、2/5、3/2、3/3）30m 收过转向价的 779 条与 5m 收过转向价的 844 条对应关系，区分停顿提示、入池、有效突破 | 复核同刻 279、提前 500、仅 5m 入池 65 条。分别对照固定箱、动态分段和整理时长，保留第一点未通过后转第四点的记录 | 时序页切换形态边界和确认周期，补 TA2509、BR2602 |
| 5-3　[R-S5-003](topics/step-5/R-S5-003-micro-period.md) · [3m 与 5m 比较](../docs/backtest-parameters.md#3m-和-5m-的第一与第四买卖点对照)及[43 条穿价](../output/entry_fills.csv)。A 为 5m 分形 1，B 为 3m 分形 1，C 为 3m 分形 2，分别有 13、13、17 条 | 已展开 173 条来源关联。补原 809 条逐级去留、历史 B/E 及入池轮次，复核推动身份 | 先复核旧样本，再用对齐后的新版本另算。按相同根数和相同时长分别比较，查明哪些触发、挂价和成交实际重合 | 时序页联动 3m/5m，按 CJ2601 等案例区分不同触发、相同穿价 |
| 5-4　[R-S5-004](topics/step-5/R-S5-004-order-evidence.md) · [穿价后出场](../scripts/run_fill_exits.py)已处理成交当根余段，[测试](../tests/test_fill_exits.py)覆盖仅触价及成交后止损。完整下单清单仍缺 | 补挂单生效、冻结、首个严格穿价、仅触价、目标先到、资格失效、日终撤单和时序不明。保留未成交订单 | 按增量 Tick 核对发单后、撤单前的首个严格穿价。触发前高低价不参与成交，成交前高低价不参与出场。逐笔核对与原清单的增删 | 时序页逐笔回放同根成交、撤单及止损，跳转[推平保对照](experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/comparison.html) |

## 交接顺序与完成标准

1. **先找回选样版本。** 0-1、1-3、2-3 优先核对。旧手册只留汇总时，不能凭总数反推缺失的样本。每组交付共同、新增、消失以及无法归因的推动清单。
2. **再接通选优和订单。** 3-4、4-1、5-1 至 5-4 共用推动、在池轮次、比较时点、信号和订单的关联记录。从一条入池记录能追到成交或明确的终止原因，从一笔成交能反查到当时可见的依据。0-3 随订单事件一起核对。
3. **最后验证账户。** [出场与推平保](topics/exit/R-EXIT-001-breakeven.md)已有固定成交对照，保留四种规则和费用依据。[冒烟结果](../output/)使用简化信号。完整程序就绪后再按[出场参数](../docs/backtest-parameters.md#完整回测待验证的出场参数)与[验证方法](../docs/backtest-parameters.md#怎样判断改动有没有改善收益)核对收益和回撤。改变目标倍数要从 Step 4 重新核价。2025、2026 年已用区间标为探索样本，跨日结果按可知时点隔离。

每次补齐一项，在本表对应行链接专题或运行记录，注明已覆盖范围、尚未解释的差异及可执行的复核入口。现有 11 个离线页面继续复用，不覆盖历史运行。

## 复核补录资料

在项目根执行。第一段仅需 Python 标准库，核对资料版本和表内主键。若参考文件变化，先查差异，再决定原结论能否沿用。补录时的外部元数据指纹另见数据说明，未打包行情。第二段核对 Step 3～5 的跨表关联，第三段用项目环境验证 Step 0 相关算例，不读取真实账户或启动回测。

```bash
.venv/bin/python -B - <<'PY'
import csv, hashlib, json
from pathlib import Path

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

versions = {
    "DS-S012-001": "a7302c62b109ef66b59457d6a9331a4ed5b84815a6c159ff027977448f81667a",
    "DS-S345-001": "0ccba058fb906423880e59499f4adb7b1938e1badbfe95011d0ac3071d76e269"
}
for version, expected_hash in versions.items():
    manifest = Path("research/datasets") / version / "dataset.json"
    assert digest(manifest) == expected_hash, manifest
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for path, expected in data["files"].items():
        assert digest(path) == expected, path
        spec = data["tables"][Path(path).name]
        with open(path, encoding="utf-8", newline="") as stream:
            keys = [tuple(row[k] for k in spec["key"]) for row in csv.DictReader(stream)]
        assert len(keys) == len(set(keys)) == spec["rows"], path
    print(version, "已校验归档表数", len(data["files"]))
    print("变化或缺失的参考文件", [p for p, h in data["reference_at_archive"].items()
                               if not Path(p).is_file() or digest(p) != h])
PY
```

```bash
.venv/bin/python -B research/datasets/DS-S345-001/verify.py
```

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_atr_and_universe.py tests/test_tick_aggregator.py tests/test_exit_engine.py -k 'not breakeven and not tp_gap and not ambiguous'
```

本次另按 [3/3 冻结推动](datasets/DS-S3-011-001/pushes.csv)与[交易日历](datasets/DS-S3-011-002/calendar.csv)逐条核对首次入池时刻和交易日差，137 段首次入池均能在[在池表](datasets/DS-S3-011-001/membership.csv)和[轮次表](datasets/DS-S3-011-002/cycles.csv)找到。按样本和判法读[历史时限表](datasets/DS-S012-001/windows.csv)，确认前也计平 E 的早期试算需单列，不能代替手册的确认后触及对照。

## 已有试点与检查入口

| 专题 | 先看什么 | 下一步 |
|---|---|---|
| [Step 3 转向资格](topics/step-3/R-S3-011-turn-confirmation.md) | [离线范围对照](experiments/E-S3-011-002/runs/RUN-20261230T015137480565Z/comparison.html)切换「只看新增」，核对 94 段与 96 段的差别。[25 组对照](step3_confirmation/samples.csv)已重建 | [实际入池 A、B、C](experiments/E-S3-011-003/runs/RUN-20261230T073454274057Z/comparison.html)覆盖 12 日的 30 个时点。未见样本上仍需记录事前优选和放弃理由 |
| [推平保时点](topics/exit/R-EXIT-001-breakeven.md) | [离线逐笔对比](experiments/E-EXIT-001-001/runs/RUN-20261230T015138652598Z/comparison.html)按 28 笔去重成交或各入场方案比较四种规则 | 现有 43 条穿价清单是上游起点。后续待完整流程和独立样本验证 |

两个专题都用 A/B/C。Step 3 表示转向资格的处理顺序，推平保研究表示微观入场信号的不同周期和分形参数，不能用相同字母关联。

在项目根按[环境说明](../README.md)准备 Python。先执行只读核对，再按专题决定是否新建运行。

```bash
.venv/bin/python -B -m research.manage check
.venv/bin/python -B -m research.manage status
```

## 交互图归档约定

每项有复用价值的对照保存一份独立 HTML。固定案例放在 interactive 子目录，随实验生成的页面放在该次运行的证据目录，均链接进图册和对应专题。内嵌展示所需数据、算法、样式和绘图库，使用相对路径建立目录导航。单页可单独复制，刷新恢复默认选项。首次归档的九张图来自历史对话，其中四张使用内嵌的 Observable Plot 0.6.17，许可文本随页面保存。

新图附上问题、实验编号、样本时间、合约、数据口径和生成入口。有数值结论的研究同时保留可重算的脚本、参数、输入版本和逐条结果。交付前断网打开文件，切换关键选项并核对已知数值。历史图仅保留案例，缺失的生成入口按各步清单补齐。
