"""老雕概率交易系统纯机械出场引擎、阶梯资金管理与 Tick 歧义裁决。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from .paths import ContractSpec

TickLoader = Callable[[str, str, int, int], pd.DataFrame]


@dataclass(frozen=True)
class AccountConfig:
    """账户、仓位与出场规则配置。"""

    initial_capital: float = 100_000.0
    per_symbol_ratio: float = 0.05
    max_margin_ratio: float = 0.90
    step_up_increment: float = 100_000.0
    step_up_hold_days: int = 5
    stop_base_mode: str = "actual_margin"  # "actual_margin" | "budget"
    tp_ratio: float = 2.0
    breakeven_trigger_r: float | None = 1.0  # None 保留初始止损，全程不推平保
    tp_gap_mode: str = "cross_pullback"  # "cross_pullback" | "limit"
    slippage_ticks: int = 1

    def allows_open_margin(
        self, *, equity: float, position_margin: float, pending_margin: float, order_margin: float
    ) -> bool:
        """按下单时的权益检查持仓、未成交开仓单和本单的合计保证金。"""
        total = position_margin + pending_margin + order_margin
        return round(total, 8) <= round(equity * self.max_margin_ratio, 8)


@dataclass(frozen=True)
class TradePlan:
    """单笔交易的标准化风控与价位计划。"""

    symbol: str
    instrument_id: str
    direction: int
    lots: int
    entry_price: float
    used_margin: float
    budget: float
    stop_pct: float
    risk_amount: float
    stop_price: float
    be_trigger_price: float | None
    tp_price: float
    double_tp_price: float


@dataclass(frozen=True)
class TradeResult:
    """单笔交易完整执行与成本结算结果。"""

    symbol: str
    instrument_id: str
    direction: int
    lots: int
    entry_date: str
    entry_time: str
    entry_price: float
    exit_date: str
    exit_time: str
    exit_price: float
    exit_reason: str
    used_margin: float
    risk_amount: float
    be_activated: bool
    tp_gap_passed: bool
    used_tick_adjudication: bool
    gross_pnl: float
    fee: float
    slippage_cost: float
    net_pnl: float
    r_multiple: float
    bars_held: int


class StepAccountTracker:
    """逐档确认连续达标的收盘权益，升降档均从下一交易日起生效。"""

    def __init__(self, cfg: AccountConfig) -> None:
        self.cfg = cfg
        self.equity = cfg.initial_capital
        self.equity_base = cfg.initial_capital
        self._closes: deque[float] = deque(maxlen=cfg.step_up_hold_days)

    def current_budget(self) -> float:
        return self.equity_base * self.cfg.per_symbol_ratio

    def update_end_of_day(self, new_equity: float) -> float:
        """每个交易日收盘调用一次，返回下一交易日的资金基数。"""
        self.equity = float(new_equity)
        self._closes.append(self.equity)
        if len(self._closes) < self.cfg.step_up_hold_days:
            return self.equity_base

        # 升档看窗口内最低权益，降档看最高权益。保留重叠交易日供下一档独立判断。
        low, high = min(self._closes), max(self._closes)
        step = self.cfg.step_up_increment
        base = self.equity_base
        if low >= base + step:
            self.equity_base = base + ((low - base) // step) * step
        elif high <= base - step:
            self.equity_base = max(0.0, base - ((base - high) // step) * step)
        return self.equity_base


def round_to_tick(price: float, tick_size: float) -> float:
    return round(round(price / tick_size) * tick_size, 8)


def calc_side_fee(spec: ContractSpec, price: float, lots: int) -> float:
    if spec.fee_mode == "fixed":
        return spec.fee_value * lots
    if spec.fee_mode == "ratio":
        return price * spec.multiplier * lots * spec.fee_value
    raise ValueError(f"未知手续费模式: {spec.fee_mode}")


def build_trade_plan(
    spec: ContractSpec,
    instrument_id: str,
    direction: int,
    entry_price: float,
    stop_pct: float,
    budget: float,
    cfg: AccountConfig,
) -> TradePlan | None:
    """按单品资金预算、常规保证金与 ATR 止损档位计算开仓手数与止损止赢价位。"""
    if direction not in (1, -1) or entry_price <= 0 or np.isnan(stop_pct) or stop_pct <= 0:
        return None

    single_lot_margin, lots = spec.size_for_budget(entry_price, budget)
    if not lots:
        return None

    used_margin = lots * single_lot_margin
    if cfg.stop_base_mode == "actual_margin":
        risk_amount = used_margin * stop_pct
    elif cfg.stop_base_mode == "budget":
        risk_amount = budget * stop_pct
    else:
        raise ValueError(f"未知止损基数模式: {cfg.stop_base_mode}")

    stop_dist = max(spec.tick_size, risk_amount / (lots * spec.multiplier))
    stop_price = round_to_tick(entry_price - direction * stop_dist, spec.tick_size)
    if direction == 1 and stop_price >= entry_price:
        stop_price = round_to_tick(entry_price - spec.tick_size, spec.tick_size)
    elif direction == -1 and stop_price <= entry_price:
        stop_price = round_to_tick(entry_price + spec.tick_size, spec.tick_size)

    actual_dist = abs(entry_price - stop_price)
    actual_risk = actual_dist * lots * spec.multiplier
    be_trigger_price = None
    if cfg.breakeven_trigger_r is not None:
        be_trigger_price = round_to_tick(
            entry_price + direction * actual_dist * cfg.breakeven_trigger_r, spec.tick_size
        )
    tp_price = round_to_tick(entry_price + direction * actual_dist * cfg.tp_ratio, spec.tick_size)
    double_tp_price = round_to_tick(
        entry_price + direction * actual_dist * cfg.tp_ratio * 2.0, spec.tick_size
    )

    return TradePlan(
        symbol=spec.symbol,
        instrument_id=instrument_id,
        direction=direction,
        lots=lots,
        entry_price=entry_price,
        used_margin=used_margin,
        budget=budget,
        stop_pct=stop_pct,
        risk_amount=actual_risk,
        stop_price=stop_price,
        be_trigger_price=be_trigger_price,
        tp_price=tp_price,
        double_tp_price=double_tp_price,
    )


def _is_locked_for_exit(direction: int, price: float, upper_limit: float, lower_limit: float) -> bool:
    """平多(卖出)遇到跌停、平空(买入)遇到涨停时，无法按计划离场。"""
    if direction == 1 and lower_limit > 0 and price <= lower_limit + 1e-9:
        return True
    if direction == -1 and upper_limit > 0 and price >= upper_limit - 1e-9:
        return True
    return False


def _hit_level(direction: int, high: float, low: float, target: float, adverse: bool) -> bool:
    """判断 K 线极值是否触及目标价；adverse=True 表示不利方向止损价，False 表示有利方向目标价。"""
    if direction == 1:
        return (low <= target) if adverse else (high >= target)
    return (high >= target) if adverse else (low <= target)


def _gap_crossed(direction: int, open_price: float, target: float, adverse: bool) -> bool:
    if direction == 1:
        return (open_price <= target) if adverse else (open_price >= target)
    return (open_price >= target) if adverse else (open_price <= target)


def _adjudicate_with_ticks(
    ticks_df: pd.DataFrame,
    plan: TradePlan,
    active_stop: float,
    be_activated: bool,
    tp_gap_passed: bool,
) -> tuple[float | None, str | None, bool, bool]:
    """用原始 Tick 序列按时间顺序裁决单根歧义 K 线内的真实事件先后顺序。"""
    d = plan.direction
    for row in ticks_df.itertuples(index=False):
        p = float(row.LastPrice)
        up = float(getattr(row, "UpperLimitPrice", 0.0) or 0.0)
        dn = float(getattr(row, "LowerLimitPrice", 0.0) or 0.0)

        if tp_gap_passed:
            if ((d == 1 and p <= plan.tp_price) or (d == -1 and p >= plan.tp_price)) and not _is_locked_for_exit(d, p, up, dn):
                return plan.tp_price, "tp_gap_pullback", be_activated, True
            if ((d == 1 and p >= plan.double_tp_price) or (d == -1 and p <= plan.double_tp_price)) and not _is_locked_for_exit(d, p, up, dn):
                return plan.double_tp_price, "tp_double", be_activated, True
            continue

        if ((d == 1 and p <= active_stop) or (d == -1 and p >= active_stop)) and not _is_locked_for_exit(d, p, up, dn):
            reason = "breakeven_stop" if be_activated else "stop_loss"
            return active_stop, reason, be_activated, True

        if (
            not be_activated and plan.be_trigger_price is not None
            and _hit_level(d, p, p, plan.be_trigger_price, adverse=False)
        ):
            be_activated = True
            active_stop = plan.entry_price

        if ((d == 1 and p >= plan.tp_price) or (d == -1 and p <= plan.tp_price)) and not _is_locked_for_exit(d, p, up, dn):
            return plan.tp_price, "take_profit", be_activated, True

    return None, None, be_activated, tp_gap_passed


def _finalize_trade(
    spec: ContractSpec,
    plan: TradePlan,
    cfg: AccountConfig,
    entry_date: str,
    entry_time: str,
    exit_date: str,
    exit_time: str,
    exit_raw_price: float,
    exit_reason: str,
    be_activated: bool,
    tp_gap_passed: bool,
    used_tick_adjudication: bool,
    bars_held: int,
) -> TradeResult:
    is_limit_exit = exit_reason in ("take_profit", "tp_double")
    exit_slip_ticks = 0 if is_limit_exit else cfg.slippage_ticks
    total_slip_ticks = cfg.slippage_ticks + exit_slip_ticks
    slippage_cost = total_slip_ticks * spec.tick_size * plan.lots * spec.multiplier

    gross_pnl = (exit_raw_price - plan.entry_price) * plan.direction * plan.lots * spec.multiplier
    fee = calc_side_fee(spec, plan.entry_price, plan.lots) + calc_side_fee(spec, exit_raw_price, plan.lots)
    net_pnl = gross_pnl - slippage_cost - fee
    r_mult = net_pnl / plan.risk_amount if plan.risk_amount > 0 else 0.0

    return TradeResult(
        symbol=plan.symbol,
        instrument_id=plan.instrument_id,
        direction=plan.direction,
        lots=plan.lots,
        entry_date=entry_date,
        entry_time=entry_time,
        entry_price=plan.entry_price,
        exit_date=exit_date,
        exit_time=exit_time,
        exit_price=exit_raw_price,
        exit_reason=exit_reason,
        used_margin=plan.used_margin,
        risk_amount=plan.risk_amount,
        be_activated=be_activated,
        tp_gap_passed=tp_gap_passed,
        used_tick_adjudication=used_tick_adjudication,
        gross_pnl=round(gross_pnl, 2),
        fee=round(fee, 2),
        slippage_cost=round(slippage_cost, 2),
        net_pnl=round(net_pnl, 2),
        r_multiple=round(r_mult, 4),
        bars_held=bars_held,
    )


def simulate_trade(
    bars_df: pd.DataFrame,
    entry_idx: int,
    plan: TradePlan,
    spec: ContractSpec,
    cfg: AccountConfig,
    tick_loader: TickLoader | None = None,
    manual_exit_idx: int | None = None,
) -> TradeResult:
    """
    在单个真实月度合约的 K 线序列上按机械规则模拟一笔完整交易直至平仓或合约结束。
    bars_df 必须仅包含同一个 instrument_id 且已按时间顺序排序。
    """
    entry_row = bars_df.iloc[entry_idx]
    entry_date = str(entry_row["trade_date"])
    entry_time = str(entry_row["bar_time"])

    active_stop = plan.stop_price
    be_activated = False
    tp_gap_passed = False
    used_tick = False

    n = len(bars_df)
    for idx in range(entry_idx + 1, n):
        row = bars_df.iloc[idx]
        td = str(row["trade_date"])
        bt = str(row["bar_time"])
        o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
        up = float(row["upper_limit"]) if "upper_limit" in bars_df.columns else 0.0
        dn = float(row["lower_limit"]) if "lower_limit" in bars_df.columns else 0.0
        bars_held = idx - entry_idx

        # 1. 已处于过线跟踪状态（cross_pullback）
        if tp_gap_passed:
            if _gap_crossed(plan.direction, o, plan.tp_price, adverse=True) and not _is_locked_for_exit(plan.direction, o, up, dn):
                return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, o, "tp_gap_pullback", be_activated, True, used_tick, bars_held)

            hit_pullback = _hit_level(plan.direction, h, l, plan.tp_price, adverse=True)
            hit_double = _hit_level(plan.direction, h, l, plan.double_tp_price, adverse=False)
            if hit_pullback and hit_double and tick_loader is not None:
                ticks = tick_loader(td, plan.instrument_id, int(row["is_day"]), int(row["bar_bucket"]))
                if not ticks.empty:
                    used_tick = True
                    px, reason, be_activated, tp_gap_passed = _adjudicate_with_ticks(ticks, plan, active_stop, be_activated, True)
                    if px is not None and reason is not None:
                        return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, px, reason, be_activated, True, True, bars_held)

            if hit_pullback and not _is_locked_for_exit(plan.direction, plan.tp_price, up, dn):
                return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, plan.tp_price, "tp_gap_pullback", be_activated, True, used_tick, bars_held)
            if hit_double and not _is_locked_for_exit(plan.direction, plan.double_tp_price, up, dn):
                return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, plan.double_tp_price, "tp_double", be_activated, True, used_tick, bars_held)

            if manual_exit_idx is not None and idx == manual_exit_idx and not _is_locked_for_exit(plan.direction, c, up, dn):
                return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, c, "manual_stop_wrong", be_activated, True, used_tick, bars_held)
            continue

        # 2. 开盘跳空检测
        if _gap_crossed(plan.direction, o, active_stop, adverse=True):
            if not _is_locked_for_exit(plan.direction, o, up, dn):
                reason = "breakeven_stop" if be_activated else "stop_loss_gap"
                return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, o, reason, be_activated, tp_gap_passed, used_tick, bars_held)
            # 封板顺延到后续可成交 bar
            continue

        if _gap_crossed(plan.direction, o, plan.tp_price, adverse=False):
            if cfg.tp_gap_mode == "limit":
                if not _is_locked_for_exit(plan.direction, o, up, dn):
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, o, "take_profit_gap", be_activated, False, used_tick, bars_held)
            else:
                tp_gap_passed = True
                hit_pullback = _hit_level(plan.direction, h, l, plan.tp_price, adverse=True)
                hit_double = _hit_level(plan.direction, h, l, plan.double_tp_price, adverse=False)
                if hit_pullback and hit_double and tick_loader is not None:
                    ticks = tick_loader(td, plan.instrument_id, int(row["is_day"]), int(row["bar_bucket"]))
                    if not ticks.empty:
                        used_tick = True
                        px, reason, be_activated, tp_gap_passed = _adjudicate_with_ticks(ticks, plan, active_stop, be_activated, True)
                        if px is not None and reason is not None:
                            return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, px, reason, be_activated, True, True, bars_held)
                if hit_pullback and not _is_locked_for_exit(plan.direction, plan.tp_price, up, dn):
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, plan.tp_price, "tp_gap_pullback", be_activated, True, used_tick, bars_held)
                if hit_double and not _is_locked_for_exit(plan.direction, plan.double_tp_price, up, dn):
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, plan.double_tp_price, "tp_double", be_activated, True, used_tick, bars_held)
                if manual_exit_idx is not None and idx == manual_exit_idx and not _is_locked_for_exit(plan.direction, c, up, dn):
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, c, "manual_stop_wrong", be_activated, True, used_tick, bars_held)
                continue

        # 3. 盘中触价检测（无跳空穿越）
        hit_stop = _hit_level(plan.direction, h, l, active_stop, adverse=True)
        hit_tp = _hit_level(plan.direction, h, l, plan.tp_price, adverse=False)
        hit_be = (
            not be_activated and plan.be_trigger_price is not None
            and _hit_level(plan.direction, h, l, plan.be_trigger_price, adverse=False)
        )

        # 歧义判断：同时触止损和止赢/平保，或者触发平保后同bar可能回打成本价
        ambiguous = (hit_stop and (hit_tp or hit_be)) or (
            hit_be and _hit_level(plan.direction, h, l, plan.entry_price, adverse=True)
        )
        if ambiguous and tick_loader is not None:
            ticks = tick_loader(td, plan.instrument_id, int(row["is_day"]), int(row["bar_bucket"]))
            if not ticks.empty:
                used_tick = True
                px, reason, be_activated, _ = _adjudicate_with_ticks(ticks, plan, active_stop, be_activated, False)
                if be_activated:
                    active_stop = plan.entry_price
                if px is not None and reason is not None:
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, px, reason, be_activated, tp_gap_passed, True, bars_held)
                if manual_exit_idx is not None and idx == manual_exit_idx and not _is_locked_for_exit(plan.direction, c, up, dn):
                    return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, c, "manual_stop_wrong", be_activated, tp_gap_passed, True, bars_held)
                continue

        # 无 Tick 时的保守规则：先止损
        if hit_stop and not _is_locked_for_exit(plan.direction, active_stop, up, dn):
            reason = "breakeven_stop" if be_activated else "stop_loss"
            return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, active_stop, reason, be_activated, tp_gap_passed, used_tick, bars_held)

        if hit_be:
            be_activated = True
            active_stop = plan.entry_price

        if hit_tp and not _is_locked_for_exit(plan.direction, plan.tp_price, up, dn):
            return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, plan.tp_price, "take_profit", be_activated, tp_gap_passed, used_tick, bars_held)

        if manual_exit_idx is not None and idx == manual_exit_idx and not _is_locked_for_exit(plan.direction, c, up, dn):
            return _finalize_trade(spec, plan, cfg, entry_date, entry_time, td, bt, c, "manual_stop_wrong", be_activated, tp_gap_passed, used_tick, bars_held)

    last_row = bars_df.iloc[-1]
    return _finalize_trade(
        spec,
        plan,
        cfg,
        entry_date,
        entry_time,
        str(last_row["trade_date"]),
        str(last_row["bar_time"]),
        float(last_row["close"]),
        "contract_expiry",
        be_activated,
        tp_gap_passed,
        used_tick,
        max(0, n - 1 - entry_idx),
    )
