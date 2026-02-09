from __future__ import annotations

import secrets
from dataclasses import replace
from datetime import datetime, timezone
from typing import Literal

from app.models import Fill, Ladder, PhasePlan, SymbolFilters
from app.settings import StrategyConfig
from app.utils import ceil_to_step


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _side_for_direction(direction: Literal["LONG", "SHORT"]) -> Literal["BUY", "SELL"]:
    return "BUY" if direction == "LONG" else "SELL"


def calc_order_qty(
    *,
    price: float,
    filters: SymbolFilters | None,
    config: StrategyConfig,
) -> float:
    if price <= 0:
        return 0.0
    qty = config.base_order_notional_usdt / price
    if filters:
        qty = max(qty, filters.min_qty)
        if filters.min_notional is not None:
            qty = max(qty, filters.min_notional / price)
        qty = ceil_to_step(qty, filters.qty_step_size)
    return qty


def phase_plans_for_symbol(cfg: StrategyConfig, *, kind: Literal["GAINER", "LOSER"]) -> list[PhasePlan]:
    primary = PhasePlan(
        direction="LONG" if kind == "GAINER" else "SHORT",
        target_pct=cfg.target_pct_primary,
        trailing_stop_pct=cfg.trailing_stop_pct,
        step_pct=cfg.step_pct,
        max_adds=cfg.max_adds_per_phase,
    )
    secondary = PhasePlan(
        direction="SHORT" if kind == "GAINER" else "LONG",
        target_pct=cfg.target_pct_secondary,
        trailing_stop_pct=cfg.trailing_stop_pct,
        step_pct=cfg.step_pct,
        max_adds=cfg.max_adds_per_phase,
    )
    tertiary = replace(primary)
    return [primary, secondary, tertiary]


def new_ladder(symbol: str, plans: list[PhasePlan]) -> Ladder:
    return Ladder(
        ladder_id=secrets.token_urlsafe(10),
        symbol=symbol,
        plans=plans,
        created_at=utc_now(),
    )


def _notional(qty: float, price: float) -> float:
    return abs(qty) * price


def _place_fill(ladder: Ladder, *, side: Literal["BUY", "SELL"], qty: float, price: float, ts: datetime) -> None:
    ladder.fills.append(Fill(ts=ts, symbol=ladder.symbol, side=side, qty=qty, price=price, notional=qty * price))
    signed = qty if side == "BUY" else -qty
    prev_qty = ladder.position_qty
    ladder.position_qty += signed
    if prev_qty == 0:
        ladder.avg_entry_price = price
    else:
        assert ladder.avg_entry_price is not None
        ladder.avg_entry_price = ((prev_qty * ladder.avg_entry_price) + (signed * price)) / ladder.position_qty


def _reset_phase_levels(ladder: Ladder, price: float) -> None:
    plan = ladder.plans[ladder.phase_index]
    ladder.phase_anchor_price = price
    ladder.last_add_price = price
    ladder.adds_done = 0
    ladder.trail_extreme_price = price
    if plan.direction == "LONG":
        ladder.trail_stop_price = price * (1 - plan.trailing_stop_pct / 100.0)
        ladder.target_price = price * (1 + plan.target_pct / 100.0)
    else:
        ladder.trail_stop_price = price * (1 + plan.trailing_stop_pct / 100.0)
        ladder.target_price = price * (1 - plan.target_pct / 100.0)


def _update_trailing(ladder: Ladder, price: float) -> None:
    plan = ladder.plans[ladder.phase_index]
    if ladder.trail_extreme_price is None:
        ladder.trail_extreme_price = price
    if plan.direction == "LONG":
        if price > ladder.trail_extreme_price:
            ladder.trail_extreme_price = price
            ladder.trail_stop_price = ladder.trail_extreme_price * (1 - plan.trailing_stop_pct / 100.0)
    else:
        if price < ladder.trail_extreme_price:
            ladder.trail_extreme_price = price
            ladder.trail_stop_price = ladder.trail_extreme_price * (1 + plan.trailing_stop_pct / 100.0)


def _exit_reason(ladder: Ladder, price: float) -> Literal["NONE", "TARGET", "TSL"]:
    plan = ladder.plans[ladder.phase_index]
    if ladder.target_price is not None:
        if plan.direction == "LONG" and price >= ladder.target_price:
            return "TARGET"
        if plan.direction == "SHORT" and price <= ladder.target_price:
            return "TARGET"
    if ladder.trail_stop_price is not None:
        if plan.direction == "LONG" and price <= ladder.trail_stop_price:
            return "TSL"
        if plan.direction == "SHORT" and price >= ladder.trail_stop_price:
            return "TSL"
    return "NONE"


def _should_add(ladder: Ladder, price: float) -> bool:
    plan = ladder.plans[ladder.phase_index]
    if ladder.last_add_price is None:
        return False
    if ladder.adds_done >= plan.max_adds:
        return False
    step = plan.step_pct / 100.0
    if plan.direction == "LONG":
        return price >= ladder.last_add_price * (1 + step)
    return price <= ladder.last_add_price * (1 - step)


def _close_position(ladder: Ladder, *, price: float) -> float:
    if ladder.position_qty == 0 or ladder.avg_entry_price is None:
        return 0.0
    pnl = ladder.position_qty * (price - ladder.avg_entry_price)
    ladder.realized_pnl_usdt += pnl
    ladder.position_qty = 0.0
    ladder.avg_entry_price = None
    ladder.phase_anchor_price = None
    ladder.last_add_price = None
    ladder.adds_done = 0
    ladder.trail_extreme_price = None
    ladder.trail_stop_price = None
    ladder.target_price = None
    return pnl


def ensure_started(
    ladder: Ladder,
    *,
    price: float,
    ts: datetime,
    filters: SymbolFilters | None,
    cfg: StrategyConfig,
    can_allocate_margin: callable,
    allocate_margin: callable,
) -> None:
    if ladder.status != "RUNNING":
        return
    if ladder.position_qty != 0:
        return
    if ladder.phase_index >= len(ladder.plans):
        ladder.status = "CLOSED"
        return
    plan = ladder.plans[ladder.phase_index]
    qty = calc_order_qty(price=price, filters=filters, config=cfg)
    notional = qty * price
    margin_req = notional / cfg.leverage
    if not can_allocate_margin(margin_req):
        return
    allocate_margin(margin_req)
    _place_fill(ladder, side=_side_for_direction(plan.direction), qty=qty, price=price, ts=ts)
    _reset_phase_levels(ladder, price)


def on_price(
    ladder: Ladder,
    *,
    price: float,
    ts: datetime,
    filters: SymbolFilters | None,
    cfg: StrategyConfig,
    can_allocate_margin: callable,
    allocate_margin: callable,
    release_margin: callable,
) -> None:
    if ladder.status != "RUNNING":
        return

    ensure_started(
        ladder,
        price=price,
        ts=ts,
        filters=filters,
        cfg=cfg,
        can_allocate_margin=can_allocate_margin,
        allocate_margin=allocate_margin,
    )
    if ladder.position_qty == 0:
        return

    _update_trailing(ladder, price)

    reason = _exit_reason(ladder, price)
    if reason != "NONE":
        margin_release = _notional(ladder.position_qty, price) / cfg.leverage
        _close_position(ladder, price=price)
        release_margin(margin_release)
        ladder.phase_index += 1
        ensure_started(
            ladder,
            price=price,
            ts=ts,
            filters=filters,
            cfg=cfg,
            can_allocate_margin=can_allocate_margin,
            allocate_margin=allocate_margin,
        )
        if ladder.phase_index >= len(ladder.plans) and ladder.position_qty == 0:
            ladder.status = "CLOSED"
        return

    if _should_add(ladder, price):
        plan = ladder.plans[ladder.phase_index]
        qty = calc_order_qty(price=price, filters=filters, config=cfg)
        notional = qty * price
        margin_req = notional / cfg.leverage
        if not can_allocate_margin(margin_req):
            return
        allocate_margin(margin_req)
        _place_fill(ladder, side=_side_for_direction(plan.direction), qty=qty, price=price, ts=ts)
        ladder.last_add_price = price
        ladder.adds_done += 1

