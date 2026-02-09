from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import httpx

from app.models import SymbolFilters


def _to_float(value: str | float | int | None) -> float:
    if value is None:
        return 0.0
    return float(value)


def _parse_symbol_filters(symbol_payload: dict[str, Any]) -> SymbolFilters | None:
    symbol = symbol_payload.get("symbol")
    if not symbol:
        return None
    price_tick_size = None
    qty_step_size = None
    min_qty = None
    min_notional = None

    for f in symbol_payload.get("filters", []):
        f_type = f.get("filterType")
        if f_type == "PRICE_FILTER":
            price_tick_size = _to_float(f.get("tickSize"))
        elif f_type in ("LOT_SIZE", "MARKET_LOT_SIZE"):
            qty_step_size = _to_float(f.get("stepSize"))
            min_qty = _to_float(f.get("minQty"))
        elif f_type == "MIN_NOTIONAL":
            if "notional" in f:
                min_notional = _to_float(f.get("notional"))
            else:
                min_notional = _to_float(f.get("minNotional"))

    if price_tick_size is None or qty_step_size is None or min_qty is None:
        return None
    return SymbolFilters(
        symbol=symbol,
        price_tick_size=price_tick_size,
        qty_step_size=qty_step_size,
        min_qty=min_qty,
        min_notional=min_notional,
    )


@dataclass
class BinanceFuturesPublicRest:
    base_url: str = "https://fapi.binance.com"
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.timeout_seconds),
            headers={"User-Agent": "binance-algo-dashboard/0.1"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def exchange_info(self) -> dict[str, Any]:
        r = await self._client.get("/fapi/v1/exchangeInfo")
        r.raise_for_status()
        return r.json()

    async def server_time(self) -> int:
        r = await self._client.get("/fapi/v1/time")
        r.raise_for_status()
        return int(r.json()["serverTime"])

    async def all_prices(self) -> list[dict[str, Any]]:
        r = await self._client.get("/fapi/v1/ticker/price")
        r.raise_for_status()
        return r.json()

    async def kline_1m_at(self, symbol: str, start_ms: int) -> list[Any] | None:
        params = {"symbol": symbol, "interval": "1m", "startTime": start_ms, "limit": 1}
        r = await self._client.get("/fapi/v1/klines", params=params)
        r.raise_for_status()
        data = r.json()
        if not data:
            return None
        return data[0]

    async def get_symbol_filters(self) -> dict[str, SymbolFilters]:
        info = await self.exchange_info()
        out: dict[str, SymbolFilters] = {}
        for s in info.get("symbols", []):
            filters = _parse_symbol_filters(s)
            if filters:
                out[filters.symbol] = filters
        return out

    async def list_usdm_perpetual_symbols(self) -> list[str]:
        info = await self.exchange_info()
        symbols = []
        for s in info.get("symbols", []):
            if s.get("contractType") != "PERPETUAL":
                continue
            if s.get("status") != "TRADING":
                continue
            if s.get("quoteAsset") != "USDT":
                continue
            symbols.append(s["symbol"])
        return symbols


async def retry_async(
    fn,
    *,
    attempts: int = 4,
    base_delay: float = 0.25,
    max_delay: float = 3.0,
):
    last_exc: Exception | None = None
    delay = base_delay
    for _ in range(attempts):
        try:
            return await fn()
        except Exception as e:  # noqa: BLE001
            last_exc = e
            await asyncio.sleep(delay)
            delay = min(max_delay, delay * 2)
    assert last_exc is not None
    raise last_exc

