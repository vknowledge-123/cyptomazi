from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from app.binance_rest import BinanceFuturesPublicRest, retry_async


async def compute_top_movers(
    *,
    rest: BinanceFuturesPublicRest,
    symbols: list[str],
    exclude_symbols: set[str],
    top_n: int = 5,
    concurrency: int = 25,
) -> dict[str, Any]:
    server_ms = await rest.server_time()
    now = datetime.fromtimestamp(server_ms / 1000, tz=timezone.utc)
    start = now - timedelta(hours=4, minutes=1)
    start_ms = int(start.timestamp() * 1000)

    symbol_list = [s for s in symbols if s not in exclude_symbols]

    prices_payload = await rest.all_prices()
    current_prices: dict[str, float] = {p["symbol"]: float(p["price"]) for p in prices_payload}

    sem = asyncio.Semaphore(concurrency)

    async def old_price(symbol: str) -> tuple[str, float | None]:
        async with sem:

            async def do():
                k = await rest.kline_1m_at(symbol, start_ms)
                if not k:
                    return None
                return float(k[1])  # open

            p = await retry_async(do, attempts=4)
            return symbol, p

    tasks = [asyncio.create_task(old_price(s)) for s in symbol_list if s in current_prices]
    old_prices = await asyncio.gather(*tasks, return_exceptions=True)

    movers: list[dict[str, Any]] = []
    for item in old_prices:
        if isinstance(item, Exception):
            continue
        symbol, old = item
        if not old or old <= 0:
            continue
        cur = current_prices.get(symbol)
        if cur is None or cur <= 0:
            continue
        pct = (cur - old) / old * 100.0
        movers.append({"symbol": symbol, "pct_change_4h": pct, "old": old, "current": cur})

    movers.sort(key=lambda x: x["pct_change_4h"], reverse=True)
    gainers = movers[:top_n]
    losers = list(reversed(movers[-top_n:])) if len(movers) >= top_n else list(reversed(movers))
    return {
        "computed_at": now.isoformat(),
        "gainers": gainers,
        "losers": losers,
    }

