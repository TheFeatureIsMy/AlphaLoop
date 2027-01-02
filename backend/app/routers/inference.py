"""Inference Queue API — submit, query, cancel, and run Kronos forecast jobs."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.inference import InferenceJobCreate, InferenceJobView, RuntimeStateView
from app.services.forecast_adapters import KronosAdapter
from app.services.inference_queue import InferenceQueueService

router = APIRouter(prefix="/api/inference", tags=["inference"])


class KronosForecastRequest(BaseModel):
    symbol: str = Field(default="BTC/USDT", min_length=1, max_length=32)
    timeframe: str = Field(default="1h", max_length=16)
    horizon: int = Field(default=12, ge=1, le=96)
    num_samples: int = Field(default=32, ge=5, le=200)
    candles: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/kronos-forecast")
async def run_kronos_forecast(body: KronosForecastRequest, db: Session = Depends(get_db)):
    """Execute a Kronos K-line probability-band forecast tracked in InferenceJob."""
    svc = InferenceQueueService(db)
    job = svc.submit_job(
        job_type="timeseries_forecast",
        model_name="kronos",
        input_payload={
            "symbol": body.symbol,
            "timeframe": body.timeframe,
            "horizon": body.horizon,
            "candles_count": len(body.candles),
        },
        timeout_sec=60,
    )
    svc.start_job(job.id)
    db.flush()

    res = await KronosAdapter().forecast_ohlcv(
        body.candles,
        symbol=body.symbol,
        timeframe=body.timeframe,
        horizon=body.horizon,
        num_samples=body.num_samples,
    )
    if res.get("status") == "ok":
        svc.complete_job(job.id, output_payload=res)
        svc.update_runtime_state(model_name="kronos", provider="kronos_sidecar", state="ready")
    else:
        svc.fail_job(job.id, error_message=str(res.get("detail") or res.get("status")))
    db.commit()
    return {
        "job_id": str(job.id),
        "job_status": job.status,
        "symbol": body.symbol,
        "timeframe": body.timeframe,
        "forecast": res,
    }


@router.post("/jobs", status_code=201, response_model=InferenceJobView)
def create_job(body: InferenceJobCreate, db: Session = Depends(get_db)):
    svc = InferenceQueueService(db)
    job = svc.submit_job(
        job_type=body.job_type,
        model_name=body.model_name,
        input_payload=body.input_payload,
        provider_id=body.provider_id,
        timeout_sec=body.timeout_sec,
    )
    db.commit()
    return job


@router.get("/jobs", response_model=list[InferenceJobView])
def list_jobs(
    status: str | None = None,
    model_name: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    svc = InferenceQueueService(db)
    return svc.list_jobs(status=status, model_name=model_name, limit=limit, offset=offset)


@router.get("/jobs/{job_id}", response_model=InferenceJobView)
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    svc = InferenceQueueService(db)
    job = svc.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Inference job not found")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=InferenceJobView)
def cancel_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    svc = InferenceQueueService(db)
    try:
        job = svc.cancel_job(job_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return job


@router.get("/runtime-state", response_model=list[RuntimeStateView])
def get_runtime_state(db: Session = Depends(get_db)):
    svc = InferenceQueueService(db)
    return svc.get_runtime_state()
