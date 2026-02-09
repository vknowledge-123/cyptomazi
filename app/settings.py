from pydantic import BaseModel, Field


class StrategyConfig(BaseModel):
    base_order_notional_usdt: float = Field(default=20.0, ge=1.0)
    leverage: float = Field(default=5.0, ge=1.0, le=50.0)
    step_pct: float = Field(default=0.5, ge=0.05, le=5.0)
    trailing_stop_pct: float = Field(default=2.0, ge=0.1, le=20.0)
    target_pct_primary: float = Field(default=15.0, ge=0.1, le=200.0)
    target_pct_secondary: float = Field(default=5.0, ge=0.1, le=200.0)
    max_adds_per_phase: int = Field(default=20, ge=0, le=200)
    starting_equity_usdt: float = Field(default=1000.0, ge=10.0)


class AppConfig(BaseModel):
    movers_refresh_seconds: int = Field(default=300, ge=30, le=3600)
    ui_broadcast_hz: float = Field(default=2.0, ge=0.2, le=20.0)
    exclude_symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT"])
    strategy: StrategyConfig = Field(default_factory=StrategyConfig)

