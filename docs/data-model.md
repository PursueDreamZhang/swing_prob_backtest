# 核心数据模型说明

本文档梳理 `swing_prob_backtest` 的 **7 个核心数据模型**（配置主数据、每日元数据、分钟 K 线、运行参数与交易风控/结算模型），涵盖字段类型、主键（`PK`）、外键（`FK`）、枚举值及实体关系。

![核心数据模型 ER 图](./data-model-er.svg)

---

## 模型总览

| 模型 | 载体 / 路径 | 主键（PK） | 角色 |
|---|---|---|---|
| `ContractSpec` | `config/contract_specs.json` ↔ `src/paths.py` | `symbol` | 品种经济参数、交易时段与板块主数据 |
| `MainContractMap` | `/Users/zhangchunfu/my/mac/python/data/meta/main_contract_map.parquet` | `(trade_date, symbol)` | 每日真实主力与次主力合约映射 |
| `DailyAtr` | `/Users/zhangchunfu/my/mac/python/data/meta/daily_atr.parquet` | `(trade_date, symbol)` | 文华 26 周期相对 ATR 与止损档位 |
| `MinuteBar` | `/Users/zhangchunfu/my/mac/python/data/bars/{3m\|5m\|30m\|60m}/{year}/{SYMBOL}.parquet` | `(trade_date, instrument_id, is_day, bar_bucket)` | 真实月度合约多周期 OHLCV 行情 |
| `AccountConfig` | `src/exit_engine.py`（内存值对象） | 无（单次回测运行全局唯一） | 资金规模、仓位比例、止盈止损与滑点规则 |
| `TradePlan` | `src/exit_engine.py`（内存值对象） | `(symbol, instrument_id, entry_bar)`（逻辑键） | 开仓前生成的标准化手数与止损/平保/止赢价位计划 |
| `TradeResult` | `src/exit_engine.py` ↔ `output/smoke_trades_{year}_{mode}.csv` | `(symbol, instrument_id, entry_date, entry_time)` | 单笔完整交易执行结果、成本与盈亏结算明细 |

---

## 1. `ContractSpec`（品种合约规格）

- **来源**：[contract_specs.json](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/config/contract_specs.json) / [paths.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/paths.py)
- **主键**：`symbol`

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `symbol` | `str` | **PK** | 大写期货品种代码（如 `RB`、`MA`、`FG`） |
| `name` | `str` | — | 品种中文名称（如 `螺纹钢`、`甲醇`） |
| `exchange` | `str` | **ENUM**: `SHFE` \| `DCE` \| `CZCE` \| `INE` \| `GFEX` | 所属期货交易所代码 |
| `sector` | `str` | **ENUM**: 16 个比较组、7 个独立观察品种 | 品种所属产业链板块（用于同板块只开 1 单约束与强弱对比） |
| `multiplier` | `int` | `> 0` | 真实经济合约乘数（如每手吨数，绝不使用 `turnover_scale`） |
| `tick_size` | `float` | `> 0` | 最小变动价位 |
| `margin_rate` | `float` | `(0, 1)` | 常规参考保证金比例 |
| `fee_mode` | `str` | **ENUM**: `fixed` \| `ratio` | 手续费计费方式（按手固定金额 / 按成交额比例） |
| `fee_value` | `float` | `>= 0` | 单边手续费参数（`fixed` 为元/手，`ratio` 为费率小数） |
| `min_open_lots` | `int` | `>= 1` | 交易所最小开仓手数限制（默认 `1`） |
| `night_end` | `str \| None` | **ENUM**: `23:00` \| `01:00` \| `02:30` \| `null` | 夜盘连续交易结束时间，`null` 表示无夜盘 |

> **`sector` 枚举清单**：
> - 化工 4+1 组：`chem_oil`（原油馏分）、`chem_olefin_arom`（烯烃芳烃）、`chem_polyester`（聚酯全链）、`chem_chlor_alkali_bm`（氯碱盐化工建材）、`rubber`（独立橡胶链）
> - 其余比较组为 `black`、`black_alloy`、`black_coal`、`agri_grain`、`agri_meal`、`agri_oil`、`agri_cotton`、`metal_nickel`、`metal_aluminum`、`metal_lead_zinc`、`new_energy`。
> - `PK`、`SR`、`AP`、`CJ`、`JD`、`LH`、`SP` 各自使用独立的 `independent_品种代码`，相互之间不参与同组排名。

---

## 2. `MainContractMap`（每日真实主力映射）

- **来源**：[atr_and_universe.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/atr_and_universe.py) → `meta/main_contract_map.parquet`
- **主键**：`(trade_date, symbol)`；**外键**：`symbol` → `ContractSpec.symbol`

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `trade_date` | `str` (`object`) | **PK** (`YYYYMMDD`) | 交易日期 |
| `symbol` | `str` (`object`) | **PK**, **FK** → `ContractSpec.symbol` | 大写品种代码 |
| `prev_main_contract` | `str` 或空 | 前一交易日的真实主力 | 当日盘前锁定，首个上市日为空 |
| `main_contract` | `str` (`object`) | 4 位年份大写合约 | 当日成交量最大的真实月度主力合约（如 `RB2605`、`MA2605`） |
| `second_contract` | `str \| None` (`object`) | 4 位年份大写合约或空 | 当日成交量第二大的真实月度合约（用于提前覆盖换月期行情） |
| `close` | `float64` | `> 0` | 当日主力合约日线收盘价 |
| `vol` | `float64` | `>= 0` | 当日主力合约日线成交量 |
| `oi` | `float64` | `>= 0` | 当日主力合约日线持仓量 |

---

## 3. `DailyAtr`（每日相对 ATR 与止损档位）

- **来源**：[atr_and_universe.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/atr_and_universe.py) → `meta/daily_atr.parquet`
- **主键**：`(trade_date, symbol)`；**外键**：`symbol` → `ContractSpec.symbol`

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `trade_date` | `str` (`object`) | **PK** (`YYYYMMDD`) | 交易日期 |
| `symbol` | `str` (`object`) | **PK**, **FK** → `ContractSpec.symbol` | 大写品种代码 |
| `open` | `float64` | `> 0` | 连续主力合约当日开盘价 |
| `high` | `float64` | `> 0` | 连续主力合约当日最高价 |
| `low` | `float64` | `> 0` | 连续主力合约当日最低价 |
| `close` | `float64` | `> 0` | 连续主力合约当日收盘价 |
| `vol` | `float64` | `>= 0` | 连续主力合约当日成交量 |
| `atr26` | `float64` | 可为空（预热前） | 文华口径 26 周期简单移动平均真实波幅 `TR.rolling(26).mean()` |
| `rel_atr` | `float64` | `atr26 / close` | 当日收盘后得到的相对波幅 |
| `week_ref_date` | `str` 或空 | `YYYYMMDD` | 本周首个交易日的前一交易日，跨年可回溯 |
| `weekly_rel_atr` | `float64` | 可为空 | 该品种在 `week_ref_date` 的 `rel_atr`，全周用于强弱比较和分档 |
| `stop_pct` | `float64` | **ENUM**: `0.08` \| `0.10` \| `0.12` | 按 `weekly_rel_atr` 分档，预热不足或基准值缺失时留空（`<1% → 0.08`，`1%~2.5% → 0.10`，`>2.5% → 0.12`） |

---

## 4. `MinuteBar`（真实月度合约分钟 K 线）

- **来源**：[tick_aggregator.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/tick_aggregator.py) → `bars/{timeframe}/{year}/{SYMBOL}.parquet`
- **主键**：`(trade_date, instrument_id, is_day, bar_bucket)`（目录隐含周期 `timeframe` ∈ `{3m, 5m, 30m, 60m}`）
- **关联**：`symbol` → `ContractSpec.symbol`。覆盖期内按 `(trade_date, symbol)` 关联 `MainContractMap`，跨年预热行情可早于映射表首日。

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `trade_date` | `str` (`object`) | **PK** (`YYYYMMDD`) | 所属交易日（夜盘已归属下一交易日） |
| `symbol` | `str` (`object`) | **FK** → `ContractSpec.symbol` | 大写品种代码 |
| `instrument_id` | `str` (`object`) | **PK** | 标准化 4 位年份真实月度合约代码（不含连续合约） |
| `bar_time` | `str` (`object`) | `HH:MM` | 该根 K 线起始分钟时钟时间 |
| `is_day` | `int64` | **PK**, **ENUM**: `0` \| `1` | 时段标记：`0` = 夜盘，`1` = 日盘 |
| `bar_bucket` | `int64` | **PK** (`>= 0`) | 当前时段内按 `timeframe` 切分的固定分钟桶序号 |
| `open` | `float64` | `> 0` | K 线开盘价 |
| `high` | `float64` | `> 0` | K 线最高价 |
| `low` | `float64` | `> 0` | K 线最低价 |
| `close` | `float64` | `> 0` | K 线收盘价 |
| `volume` | `float64` | `>= 0` | 由 Tick 累计成交量差分还原的本根增量成交量 |
| `open_interest` | `float64` | `>= 0` | K 线结束时最新持仓量 |
| `upper_limit` | `float64` | `>= 0` | 涨停板价格（用于封板无法平仓判定） |
| `lower_limit` | `float64` | `>= 0` | 跌停板价格（用于封板无法平仓判定） |
| `bar_seq` | `int32` | `>= 0` | 该合约在当日内的 K 线连续递增序号（夜盘在前、日盘在后） |

---

## 5. `AccountConfig`（账户与出场规则配置）

- **来源**：[exit_engine.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/exit_engine.py)（内存冻结 dataclass）
- **主键**：无（单次回测会话的全局参数对象）

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `initial_capital` | `float` | `> 0`（默认 `100000.0`） | 回测初始总资金 |
| `per_symbol_ratio` | `float` | 默认 `0.05` | 单品种目标分配资金占当前档位基数的比例 |
| `max_margin_ratio` | `float` | 默认 `0.90` | 持仓、未成交开仓单冻结及本单保证金合计占当前权益的上限 |
| `step_up_increment` | `float` | 默认 `100000.0` | 升档和降档共用的资金档距 |
| `step_up_hold_days` | `int` | 默认 `5` | 每个目标档位独立要求的连续交易日数，升降档相同 |
| `stop_base_mode` | `str` | **ENUM**: `actual_margin` \| `budget` | 单笔止损额计算基数（实际占用保证金 / 单品预算） |
| `tp_ratio` | `float` | 默认 `2.0` | 固定目标盈亏比倍数 |
| `breakeven_trigger_r` | `float` | 默认 `1.0` | 触发推平保的浮盈 R 倍数阈值 |
| `tp_gap_mode` | `str` | **ENUM**: `cross_pullback` \| `limit` | 跳空越过止赢价的处理模式（过线回破跟踪 / 普通限价成交） |
| `slippage_ticks` | `int` | `>= 0`（默认 `1`） | 入场与市价类出场单边滑点跳数 |

---

## 6. `TradePlan`（单笔开仓风控计划）

- **来源**：[exit_engine.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/exit_engine.py) → `build_trade_plan()`
- **主键**：`(symbol, instrument_id, entry_bar)`（逻辑键）；**外键**：`symbol` → `ContractSpec.symbol`、`stop_pct` ← `DailyAtr.stop_pct`

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `symbol` | `str` | **PK**, **FK** → `ContractSpec.symbol` | 大写品种代码 |
| `instrument_id` | `str` | **PK** | 交易的真实月度合约代码 |
| `direction` | `int` | **ENUM**: `1` \| `-1` | 持仓方向：`1` = 做多，`-1` = 做空 |
| `lots` | `int` | `>= 1` | 单手常规保证金不超过 `budget × 1.5` 时，取 `max(1, round(budget / 单手常规保证金))` |
| `entry_price` | `float` | `> 0` | 计划开仓价格 |
| `used_margin` | `float` | `> 0` | 实际占用常规保证金（`lots * single_lot_margin`） |
| `budget` | `float` | `> 0` | 开仓时刻单品种可用资金预算（来自 `StepAccountTracker`） |
| `stop_pct` | `float` | **FK**, **ENUM**: `0.08` \| `0.10` \| `0.12` | 读取开仓日已按周锁定的 `DailyAtr.stop_pct` |
| `risk_amount` | `float` | `> 0` | 按跳价取整对齐后的实际单笔 1R 风险金额 |
| `stop_price` | `float` | `> 0` | 初始机械止损价位 |
| `be_trigger_price` | `float` | `> 0` | 浮盈达到 1R 时触发推平保的价位 |
| `tp_price` | `float` | `> 0` | 1:2 固定止赢目标价位 |
| `double_tp_price` | `float` | `> 0` | 跳空过线后跟踪的 4R 双倍止赢价位 |

---

## 7. `TradeResult`（单笔交易结算明细）

- **来源**：[exit_engine.py](file:///Users/zhangchunfu/my/mac/python/swing_prob_backtest/src/exit_engine.py) → `simulate_trade()` / `output/smoke_trades_*.csv`
- **主键**：`(symbol, instrument_id, entry_date, entry_time)`；**外键**：`symbol` → `ContractSpec.symbol`，由 `TradePlan` 1:1 结算生成

| 字段 | 类型 | 约束 / 枚举 | 一句话说明 |
|---|---|---|---|
| `symbol` | `str` | **PK**, **FK** → `ContractSpec.symbol` | 大写品种代码 |
| `instrument_id` | `str` | **PK** | 真实月度合约代码 |
| `direction` | `int` (`int64`) | **ENUM**: `1` \| `-1` | 交易方向：`1` = 做多，`-1` = 做空 |
| `lots` | `int` (`int64`) | `>= 1` | 实际成交手数 |
| `entry_date` | `str` / `int64` | **PK** (`YYYYMMDD`) | 开仓交易日 |
| `entry_time` | `str` (`object`) | **PK** (`HH:MM`) | 开仓 K 线时间 |
| `entry_price` | `float` (`float64`) | `> 0` | 开仓成交参考价 |
| `exit_date` | `str` / `int64` | `YYYYMMDD` | 平仓交易日 |
| `exit_time` | `str` (`object`) | `HH:MM` | 平仓 K 线时间 |
| `exit_price` | `float` (`float64`) | `> 0` | 平仓原始成交价（未扣滑点与手续费） |
| `exit_reason` | `str` (`object`) | **ENUM**: 见下方 9 种出场原因 | 机械或人工触发的最终离场通道 |
| `used_margin` | `float` (`float64`) | `> 0` | 该笔交易占用保证金 |
| `risk_amount` | `float` (`float64`) | `> 0` | 该笔交易初始 1R 风险金额 |
| `be_activated` | `bool` | `True` \| `False` | 持仓期间是否曾触发推平保 |
| `tp_gap_passed` | `bool` | `True` \| `False` | 持仓期间是否曾触发跳空越过止赢价进入过线跟踪 |
| `used_tick_adjudication` | `bool` | `True` \| `False` | 是否曾拉取原始 Tick 裁决同根歧义 K 线顺序 |
| `gross_pnl` | `float` (`float64`) | — | 毛盈亏（元，未扣手续费和滑点） |
| `fee` | `float` (`float64`) | `>= 0` | 双边合计手续费（元） |
| `slippage_cost` | `float` (`float64`) | `>= 0` | 合计滑点成本（元，限价止赢出场计 0 滑点） |
| `net_pnl` | `float` (`float64`) | — | 净盈亏（`gross_pnl - fee - slippage_cost`） |
| `r_multiple` | `float` (`float64`) | `net_pnl / risk_amount` | 净盈亏对应的 R 倍数 |
| `bars_held` | `int` (`int64`) | `>= 0` | 持仓经历的 K 线根数 |

> **`exit_reason` 9 种枚举说明**：
> - `stop_loss`：盘中触及初始固定止损价平仓
> - `stop_loss_gap`：开盘不利跳空击穿初始止损价按开盘价强平
> - `breakeven_stop`：触发推平保后回落打中开仓成本价平仓
> - `take_profit`：盘中触及 1:2 挂单止赢价成交
> - `take_profit_gap`：`limit` 模式下开盘有利跳空越过止赢价按开盘价成交
> - `tp_gap_pullback`：`cross_pullback` 模式下跳空过线后回破止赢价平仓
> - `tp_double`：`cross_pullback` 模式下跳空过线未回破并达到 4R 双倍止赢
> - `manual_stop_wrong`：外部传入 `manual_exit_idx` 触发“止错”提前离场
> - `contract_expiry`：持有至该真实合约最后可用 K 线收盘强平

---

## 核心实体关系

| 关系 | 基数 | 关联键 / 语义说明 |
|---|---|---|
| `ContractSpec` → `MainContractMap` | `1 : N` | 通过 `symbol` 关联，每个品种按交易日产出唯一主力/次主力映射 |
| `ContractSpec` → `DailyAtr` | `1 : N` | 通过 `symbol` 关联，每个品种每日计算 26 周期相对 ATR，每周锁定一次止损档位 |
| `ContractSpec` → `MinuteBar` | `1 : N` | 通过 `symbol`（及 `night_end` 时段规则）关联多周期真实合约 K 线 |
| `MainContractMap` → `MinuteBar` | `1 : N` | 默认保留 `prev_main_contract`、`main_contract`、`second_contract`，另补[换月前同合约历史](entry-sop.md#回测数据前提)。盘前仅按 `prev_main_contract` 锁定合约 |
| `DailyAtr` → `TradePlan` | `1 : N` | 按[入场 SOP](entry-sop.md) 每周锁定一次 `stop_pct`（`8% / 10% / 12%`），用于本周新开仓计划 |
| `AccountConfig` → `TradePlan` | `1 : N` | 由资金档位计算 5% 单品种预算，生成计划后按当前权益复核账户 90% 上限 |
| `TradePlan` → `TradeResult` | `1 : 1` | 每份有效风控计划经模拟执行后唯一产出一笔结算结果 |
| `MinuteBar` → `TradeResult` | `N : M` | 同一 `instrument_id` 的连续分钟 K 线序列逐 bar 驱动交易开仓与离场 |
