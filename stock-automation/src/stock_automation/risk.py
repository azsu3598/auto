from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor


@dataclass(frozen=True, slots=True)
class PositionPlan:
    quantity: int
    invested_amount: int
    remaining_cash: int
    stop_price: int
    emergency_stop: int
    target1: int
    target2: int
    risk_amount: int
    gap_loss_5pct: int = 0
    gap_loss_10pct: int = 0


def _tick_round(value: float) -> int:
    """Conservative KRW rounding for planning, not exchange order validation."""
    if value < 2_000:
        tick = 1
    elif value < 5_000:
        tick = 5
    elif value < 20_000:
        tick = 10
    elif value < 50_000:
        tick = 50
    elif value < 200_000:
        tick = 100
    elif value < 500_000:
        tick = 500
    else:
        tick = 1_000
    return int(round(value / tick) * tick)


def _cost_ceil(amount: float, basis_points: float) -> int:
    if amount <= 0 or basis_points <= 0:
        return 0
    return ceil(amount * basis_points / 10_000.0)


def gap_loss_amount(
    *,
    entry_price: int,
    quantity: int,
    gap_fraction: float,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
) -> int:
    """Display-only overnight gap loss including round-trip fees and taxes."""
    if entry_price <= 0 or quantity <= 0 or gap_fraction <= 0:
        return 0
    if buy_cost_bps < 0 or sell_cost_bps < 0:
        raise ValueError("trading cost basis points cannot be negative")
    invested = entry_price * quantity
    price_loss = ceil(invested * gap_fraction)
    buy_cost = _cost_ceil(invested, buy_cost_bps)
    sell_cost = _cost_ceil(invested * max(0.0, 1.0 - gap_fraction), sell_cost_bps)
    return price_loss + buy_cost + sell_cost


def build_position_plan(
    *,
    cash: int,
    entry_price: int,
    support_price: int,
    max_allocation_pct: float,
    max_loss: int,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
) -> PositionPlan | None:
    if buy_cost_bps < 0 or sell_cost_bps < 0:
        raise ValueError("trading cost basis points cannot be negative")
    if cash <= 0 or entry_price <= 0 or support_price <= 0:
        return None

    soft_stop = _tick_round(min(support_price, entry_price * 0.975))
    emergency_stop = _tick_round(min(soft_stop * 0.985, entry_price * 0.955))
    soft_risk_per_share = entry_price - soft_stop
    price_risk_per_share = entry_price - emergency_stop
    if soft_risk_per_share <= 0 or price_risk_per_share <= 0:
        return None

    per_share_cost = (
        _cost_ceil(entry_price, buy_cost_bps)
        + _cost_ceil(emergency_stop, sell_cost_bps)
    )
    hard_risk_per_share = price_risk_per_share + per_share_cost

    allocation_cap = floor(cash * max_allocation_pct)
    by_allocation = allocation_cap // entry_price
    # Size from the emergency floor plus round-trip cost ceiling, not the softer
    # confirmation stop, so planned worst-case loss stays within max_loss.
    by_risk = max_loss // hard_risk_per_share
    quantity = min(by_allocation, by_risk)
    if quantity < 1:
        return None

    invested = entry_price * quantity
    risk = hard_risk_per_share * quantity
    target1 = _tick_round(entry_price + soft_risk_per_share * 1.5)
    target2 = _tick_round(entry_price + soft_risk_per_share * 2.5)
    return PositionPlan(
        quantity=quantity,
        invested_amount=invested,
        remaining_cash=cash - invested,
        stop_price=soft_stop,
        emergency_stop=emergency_stop,
        target1=target1,
        target2=target2,
        risk_amount=risk,
        gap_loss_5pct=gap_loss_amount(
            entry_price=entry_price,
            quantity=quantity,
            gap_fraction=0.05,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        ),
        gap_loss_10pct=gap_loss_amount(
            entry_price=entry_price,
            quantity=quantity,
            gap_fraction=0.10,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        ),
    )
