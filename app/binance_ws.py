from __future__ import annotations

import json
from dataclasses import dataclass
from typing import AsyncIterator

import websockets


@dataclass
class PriceEvent:
    symbol: str
    event_time_ms: int
    last_price: float | None = None
    mark_price: float | None = None


class BinanceUsdMStream:
    base_ws_url = "wss://fstream.binance.com/stream"

    @staticmethod
    def _streams_for_symbol(symbol: str) -> list[str]:
        s = symbol.lower()
        # Both are public (no API key required).
        # - markPriceUpdate: mark price (used for some PnL/risk calculations)
        # - 24hrTicker: last price (matches /fapi/v1/ticker/price and the "Last Price" on UI)
        return [f"{s}@markPrice@1s", f"{s}@ticker"]

    async def events(self, symbols: list[str]) -> AsyncIterator[PriceEvent]:
        if not symbols:
            return
        streams = "/".join(stream for sym in symbols for stream in self._streams_for_symbol(sym))
        url = f"{self.base_ws_url}?streams={streams}"
        async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
            async for raw in ws:
                msg = json.loads(raw)
                data = msg.get("data") or {}
                ev_type = data.get("e")
                symbol = data.get("s")
                if not symbol:
                    continue

                if ev_type == "markPriceUpdate":
                    yield PriceEvent(
                        symbol=symbol,
                        mark_price=float(data["p"]),
                        event_time_ms=int(data["E"]),
                    )
                elif ev_type == "24hrTicker":
                    yield PriceEvent(
                        symbol=symbol,
                        last_price=float(data["c"]),
                        event_time_ms=int(data["E"]),
                    )
