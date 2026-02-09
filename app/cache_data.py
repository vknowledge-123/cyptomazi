from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.binance_rest import BinanceFuturesPublicRest
from app.movers import compute_top_movers
from app.settings import AppConfig


async def run_once(*, cfg: AppConfig, out_path: Path) -> dict:
    rest = BinanceFuturesPublicRest()
    try:
        symbols = await rest.list_usdm_perpetual_symbols()
        data = await compute_top_movers(
            rest=rest,
            symbols=symbols,
            exclude_symbols=set(cfg.exclude_symbols),
            top_n=5,
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data
    finally:
        await rest.aclose()


def main() -> None:
    cfg = AppConfig()
    out = Path("data") / "movers.json"
    data = asyncio.run(run_once(cfg=cfg, out_path=out))
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()

