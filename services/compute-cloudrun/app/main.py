"""AlphaLoop Cloud Run Burst-Compute FastAPI application."""
from __future__ import annotations

from fastapi import Depends, FastAPI

from app.auth import MaxBodySizeMiddleware, require_compute_auth
from app.runners.forecast import chronos_available, compute_forecast, timesfm_available
from app.runners.qlib_factors import compute_qlib_rank, lightgbm_available
from app.runners.robustness import compute_robustness_suite
from app.schemas import ForecastRequest, QlibRankRequest, RobustnessRequest

app = FastAPI(
    title="AlphaLoop Compute (Cloud Run)",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(MaxBodySizeMiddleware)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "service": "alphaloop-compute",
        "engines": {
            "lightgbm": lightgbm_available(),
            "qlib_alpha158": True,
            "robustness_monte_carlo": True,
            "forecast_bootstrap": True,
            "timesfm": timesfm_available(),
            "chronos": chronos_available(),
        },
    }


@app.post("/v1/factors/qlib-rank", dependencies=[Depends(require_compute_auth)])
def run_qlib_rank(body: QlibRankRequest) -> dict:
    raw_candles = {
        sym: [bar.model_dump() for bar in bars]
        for sym, bars in body.candles_by_symbol.items()
    }
    return compute_qlib_rank(
        candles_by_symbol=raw_candles,
        market=body.market,
        period=body.period,
        forward_days=body.forward_days,
        train_ratio=body.train_ratio,
    )


@app.post("/v1/robustness", dependencies=[Depends(require_compute_auth)])
def run_robustness(body: RobustnessRequest) -> dict:
    raw_candles = {
        sym: [bar.model_dump() for bar in bars]
        for sym, bars in body.candles_by_symbol.items()
    }
    return compute_robustness_suite(
        dsl=body.dsl,
        candles_by_symbol=raw_candles,
        timeframe=body.timeframe,
        data_source_mode=body.data_source_mode,
        initial_capital=body.initial_capital,
        max_open_trades=body.max_open_trades,
        fee=body.fee,
        slippage_bps=body.slippage_bps,
        is_ratio=body.is_ratio,
        stoploss_grid=body.stoploss_grid,
        take_profit_grid=body.take_profit_grid,
        monte_carlo_runs=body.monte_carlo_runs,
    )


@app.post("/v1/forecast", dependencies=[Depends(require_compute_auth)])
def run_forecast(body: ForecastRequest) -> dict:
    return compute_forecast(
        history=body.history,
        horizon=body.horizon,
        model=body.model,
    )
