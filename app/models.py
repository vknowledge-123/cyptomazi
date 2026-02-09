from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


Side = Literal["BUY", "SELL"]
Direction = Literal["LONG", "SHORT"]


@dataclass
class SymbolFilters:
    symbol: str
    price_tick_size: float
    qty_step_size: float
    min_qty: float
    min_notional: float | None = None


@dataclass
class Fill:
    ts: datetime
    symbol: str
    side: Side
    qty: float
    price: float
    notional: float


@dataclass
class PhasePlan:
    direction: Direction
    target_pct: float
    trailing_stop_pct: float
    step_pct: float
    max_adds: int


@dataclass
class Ladder:
    ladder_id: str
    symbol: str
    plans: list[PhasePlan]
    created_at: datetime

    phase_index: int = 0
    status: Literal["RUNNING", "CLOSED"] = "RUNNING"

    fills: list[Fill] = field(default_factory=list)
    realized_pnl_usdt: float = 0.0

    position_qty: float = 0.0
    avg_entry_price: float | None = None
    phase_anchor_price: float | None = None
    last_add_price: float | None = None
    adds_done: int = 0

    trail_extreme_price: float | None = None
    trail_stop_price: float | None = None
    target_price: float | None = None

