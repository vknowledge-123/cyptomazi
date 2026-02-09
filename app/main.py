from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.binance_rest import BinanceFuturesPublicRest
from app.binance_ws import BinanceUsdMStream
from app.engine import new_ladder, on_price, phase_plans_for_symbol
from app.movers import compute_top_movers
from app.settings import StrategyConfig
from app.state import AppState, MoversSnapshot, Session


templates = Jinja2Templates(directory="app/templates")


class SessionStart(BaseModel):
    apiKey: str = ""
    apiSecret: str = ""


class StrategyUpdate(BaseModel):
    base_order_notional_usdt: float | None = None
    leverage: float | None = None
    step_pct: float | None = None
    trailing_stop_pct: float | None = None
    target_pct_primary: float | None = None
    target_pct_secondary: float | None = None
    max_adds_per_phase: int | None = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def account_snapshot(state: AppState) -> dict[str, float]:
    realized = 0.0
    unrealized = 0.0
    for ladder in state.ladders.values():
        realized += ladder.realized_pnl_usdt
        if ladder.position_qty != 0 and ladder.avg_entry_price is not None:
            price = state.prices.get(ladder.symbol)
            if price is not None:
                unrealized += ladder.position_qty * (price - ladder.avg_entry_price)
    equity = state.equity_usdt + realized + unrealized
    free = equity - state.used_margin_usdt
    return {
        "equity_usdt": equity,
        "used_margin_usdt": state.used_margin_usdt,
        "free_margin_usdt": free,
        "unrealized_pnl_usdt": unrealized,
        "realized_pnl_usdt": realized,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    state = AppState()
    state.equity_usdt = state.config.strategy.starting_equity_usdt
    app.state.app_state = state

    rest = BinanceFuturesPublicRest()
    stream = BinanceUsdMStream()
    app.state.rest = rest
    app.state.stream = stream

    state.symbol_filters = await rest.get_symbol_filters()
    all_symbols = await rest.list_usdm_perpetual_symbols()

    stop_event = asyncio.Event()
    app.state.stop_event = stop_event
    app.state.clients = set()

    def can_allocate_margin(margin_req: float) -> bool:
        snap = account_snapshot(state)
        return snap["free_margin_usdt"] >= margin_req

    def allocate_margin(margin: float) -> None:
        state.used_margin_usdt += margin

    def release_margin(margin: float) -> None:
        state.used_margin_usdt = max(0.0, state.used_margin_usdt - margin)

    async def movers_loop():
        while not stop_event.is_set():
            try:
                data = await compute_top_movers(
                    rest=rest,
                    symbols=all_symbols,
                    exclude_symbols=set(state.config.exclude_symbols),
                    top_n=5,
                )
                async with state.lock:
                    state.movers = MoversSnapshot(
                        computed_at=utc_now(),
                        gainers=data["gainers"],
                        losers=data["losers"],
                    )

                    desired: dict[str, str] = {}
                    for r in data["gainers"]:
                        desired[r["symbol"]] = "GAINER"
                    for r in data["losers"]:
                        desired[r["symbol"]] = "LOSER"

                    desired_syms = set(desired.keys())
                    for sym, ladder in list(state.ladders.items()):
                        if ladder.status != "RUNNING":
                            continue
                        if sym in desired_syms:
                            continue
                        px = state.prices.get(sym)
                        if px is not None and ladder.position_qty != 0:
                            state.used_margin_usdt = max(
                                0.0,
                                state.used_margin_usdt - (abs(ladder.position_qty) * px) / state.config.strategy.leverage,
                            )
                        ladder.status = "CLOSED"
                        ladder.position_qty = 0.0
                        ladder.avg_entry_price = None
                        ladder.target_price = None
                        ladder.trail_stop_price = None

                    for sym, kind in desired.items():
                        cur = state.ladders.get(sym)
                        if cur is None or cur.status == "CLOSED":
                            plans = phase_plans_for_symbol(state.config.strategy, kind=kind)
                            state.ladders[sym] = new_ladder(sym, plans)
            except Exception:
                pass
            await asyncio.sleep(state.config.movers_refresh_seconds)

    async def stream_loop():
        while not stop_event.is_set():
            async with state.lock:
                movers = state.movers
                symbols = []
                if movers:
                    symbols = [r["symbol"] for r in movers.gainers] + [r["symbol"] for r in movers.losers]
                symbols = list(dict.fromkeys(symbols))

            if not symbols:
                await asyncio.sleep(0.5)
                continue

            subscribed = symbols
            subscribed_set = set(subscribed)
            try:
                async for ev in stream.events(subscribed):
                    if stop_event.is_set():
                        break
                    ts = datetime.fromtimestamp(ev.event_time_ms / 1000, tz=timezone.utc)
                    async with state.lock:
                        prev_primary = state.prices.get(ev.symbol)
                        if ev.last_price is not None:
                            state.last_prices[ev.symbol] = ev.last_price
                        if ev.mark_price is not None:
                            state.mark_prices[ev.symbol] = ev.mark_price

                        primary = state.last_prices.get(ev.symbol) or state.mark_prices.get(ev.symbol)
                        if primary is not None:
                            state.prices[ev.symbol] = primary
                        ladder = state.ladders.get(ev.symbol)
                        if ladder and ladder.status == "RUNNING" and primary is not None and primary != prev_primary:
                            on_price(
                                ladder,
                                price=primary,
                                ts=ts,
                                filters=state.symbol_filters.get(ev.symbol),
                                cfg=state.config.strategy,
                                can_allocate_margin=can_allocate_margin,
                                allocate_margin=allocate_margin,
                                release_margin=release_margin,
                            )

                        movers_now = state.movers
                        desired = []
                        if movers_now:
                            desired = [r["symbol"] for r in movers_now.gainers] + [r["symbol"] for r in movers_now.losers]
                        if set(desired) != subscribed_set:
                            break
            except Exception:
                await asyncio.sleep(1.0)

    async def broadcaster_loop():
        while not stop_event.is_set():
            await asyncio.sleep(1.0 / max(0.2, state.config.ui_broadcast_hz))
            async with state.lock:
                movers_obj = None
                if state.movers:
                    def _with_live_price(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
                        out: list[dict[str, Any]] = []
                        for r in rows:
                            rr = dict(r)
                            sym = rr.get("symbol")
                            if sym:
                                rr["live_price"] = state.last_prices.get(sym) or state.mark_prices.get(sym)
                            out.append(rr)
                        return out

                    movers_obj = {
                        "computed_at": state.movers.computed_at.isoformat(),
                        "gainers": _with_live_price(state.movers.gainers),
                        "losers": _with_live_price(state.movers.losers),
                    }
                ladders_obj = []
                for ladder in state.ladders.values():
                    if ladder.status != "RUNNING":
                        continue
                    price = state.prices.get(ladder.symbol)
                    last_price = state.last_prices.get(ladder.symbol)
                    mark_price = state.mark_prices.get(ladder.symbol)
                    plan = ladder.plans[ladder.phase_index] if ladder.phase_index < len(ladder.plans) else None
                    direction = plan.direction if plan else "LONG"
                    max_adds = plan.max_adds if plan else 0
                    unreal = 0.0
                    if price is not None and ladder.position_qty != 0 and ladder.avg_entry_price is not None:
                        unreal = ladder.position_qty * (price - ladder.avg_entry_price)
                    ladders_obj.append(
                        {
                            "ladder_id": ladder.ladder_id,
                            "symbol": ladder.symbol,
                            "status": ladder.status,
                            "phase_index": ladder.phase_index,
                            "direction": direction,
                            "position_qty": ladder.position_qty,
                            "avg_entry_price": ladder.avg_entry_price,
                            "price": price,
                            "last_price": last_price,
                            "mark_price": mark_price,
                            "unrealized_pnl_usdt": unreal,
                            "realized_pnl_usdt": ladder.realized_pnl_usdt,
                            "target_price": ladder.target_price,
                            "trail_stop_price": ladder.trail_stop_price,
                            "adds_done": ladder.adds_done,
                            "max_adds": max_adds,
                        }
                    )
                payload = {
                    "type": "snapshot",
                    "movers": movers_obj,
                    "ladders": ladders_obj,
                    "account": account_snapshot(state),
                    "config": state.config.strategy.model_dump(),
                }

            dead = set()
            for ws in list(app.state.clients):
                try:
                    await ws.send_json(payload)
                except Exception:
                    dead.add(ws)
            for ws in dead:
                app.state.clients.discard(ws)

    tasks = [
        asyncio.create_task(movers_loop()),
        asyncio.create_task(stream_loop()),
        asyncio.create_task(broadcaster_loop()),
    ]

    try:
        yield
    finally:
        stop_event.set()
        for t in tasks:
            t.cancel()
        await rest.aclose()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})


@app.post("/api/session/start")
async def start_session(payload: SessionStart):
    state: AppState = app.state.app_state
    async with state.lock:
        state.session = Session(created_at=utc_now(), api_key=payload.apiKey, api_secret=payload.apiSecret)
    return {"ok": True}


@app.post("/api/config")
async def update_config(payload: StrategyUpdate):
    state: AppState = app.state.app_state
    async with state.lock:
        cfg = state.config.strategy
        data = payload.model_dump(exclude_none=True)
        updated = StrategyConfig(**{**cfg.model_dump(), **data})
        state.config.strategy = updated
        if state.equity_usdt <= 0:
            state.equity_usdt = updated.starting_equity_usdt
    return {"ok": True, "config": state.config.strategy.model_dump()}


@app.post("/api/ladders/{symbol}/close")
async def close_ladder(symbol: str):
    state: AppState = app.state.app_state
    async with state.lock:
        ladder = state.ladders.get(symbol)
        price = state.prices.get(symbol)
        if ladder and ladder.status == "RUNNING":
            if price is not None and ladder.position_qty != 0:
                # release margin approximation
                state.used_margin_usdt = max(0.0, state.used_margin_usdt - (abs(ladder.position_qty) * price) / state.config.strategy.leverage)
            ladder.status = "CLOSED"
            ladder.position_qty = 0.0
            ladder.avg_entry_price = None
            ladder.target_price = None
            ladder.trail_stop_price = None
    return {"ok": True}


@app.websocket("/ws/updates")
async def ws_updates(websocket: WebSocket):
    await websocket.accept()
    app.state.clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except Exception:
        pass
    finally:
        app.state.clients.discard(websocket)
