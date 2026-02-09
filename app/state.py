from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.models import Ladder, SymbolFilters
from app.settings import AppConfig


@dataclass
class Session:
    created_at: datetime
    api_key: str
    api_secret: str


@dataclass
class MoversSnapshot:
    computed_at: datetime
    gainers: list[dict[str, Any]]
    losers: list[dict[str, Any]]


@dataclass
class AppState:
    config: AppConfig = field(default_factory=AppConfig)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    session: Session | None = None
    symbol_filters: dict[str, SymbolFilters] = field(default_factory=dict)
    movers: MoversSnapshot | None = None

    prices: dict[str, float] = field(default_factory=dict)
    last_prices: dict[str, float] = field(default_factory=dict)
    mark_prices: dict[str, float] = field(default_factory=dict)
    ladders: dict[str, Ladder] = field(default_factory=dict)

    equity_usdt: float = 0.0
    used_margin_usdt: float = 0.0
