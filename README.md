# swing_prob_backtest

老雕「回转波段概率交易系统」回测底座与数据聚合工具。

## 目录结构

- `config/contract_specs.json`：经济合约乘数、最小变动价位、常规保证金率、手续费、板块分组与夜盘收盘时间。
- `src/paths.py`：原始数据路径、项目路径与聚合输出路径（`/Users/zhangchunfu/my/mac/python/data`）。
- `src/atr_and_universe.py`：读取 `1d_futures` 计算真实主力映射表、文华 26 周期相对 ATR 与 10W 资金可交易品种过滤。
- `src/tick_aggregator.py`：兼容日 zip（`tick2026`）与月 zip（`tick2011-2025/2025`），跳过连续合约，仅聚合真实月度合约的 `3m/5m/30m/60m` K 线，并支持歧义 bar 原始 Tick 按需读取。
- `src/exit_engine.py`：纯机械出场引擎（固定 8/10/12% 止损、1:2 止赢、浮盈 1 倍止损额推平保、过线回破/限价模式、跳空击穿与涨跌停处理、阶梯资金管理与止错接口）。
- `scripts/build_bars.py`：生成元数据表与分钟 K 线 Parquet。
- `scripts/run_exit_smoke.py`：用极简裸 K 基准信号跑通机械出场引擎并输出对比报告。

## 常用命令（使用 `fat_finger_error/venv`）

```bash
PY=/Users/zhangchunfu/my/mac/python/fat_finger_error/venv/bin/python

# 1. 运行单元测试
$PY -m pytest tests/ -v

# 2. 聚合全部配置品种的分钟 K 线与每日元数据，按交易周锁定相对 ATR 及止损档位
$PY scripts/build_bars.py --years 2025,2026 --symbols ALL --workers 6

# 3. 跑机械出场底座冒烟回测（对比过线回破 vs 普通限价）
$PY scripts/run_exit_smoke.py --year 2026
```
