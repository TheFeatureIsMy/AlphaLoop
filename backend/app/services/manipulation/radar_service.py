"""ManipulationRadarService — orchestrates feature computation and persistence."""
from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.manipulation import ManipulationScore
from app.services.manipulation.data_adapter import MarketDataAdapter
from app.services.manipulation.cross_market_adapter import CrossMarketAdapter
from app.services.manipulation.onchain_adapter import OnchainAdapter
from app.services.manipulation.orderbook_adapter import OrderbookAdapter
from app.services.manipulation.social_adapter import SocialAdapter
from app.services.manipulation.features import PRICE_FEATURE_KEYS, compute_all_features
from app.services.manipulation.scoring import ManipulationResult, compute_manipulation_scores
from app.services.manipulation.cross_market_features import CROSS_MARKET_FEATURE_KEYS, compute_cross_market_features
from app.services.manipulation.onchain_features import ONCHAIN_FEATURE_KEYS, compute_onchain_features
from app.services.manipulation.orderbook_features import ORDERBOOK_FEATURE_KEYS, compute_orderbook_features
from app.services.manipulation.social_features import SOCIAL_FEATURE_KEYS, compute_social_features

# INTERNAL: test fixture / dev only — production paths must inject real adapters
from app.services.manipulation.data_adapter import MockMarketDataAdapter  # noqa: F401
from app.services.manipulation.cross_market_adapter import MockCrossMarketAdapter  # noqa: F401
from app.services.manipulation.orderbook_adapter import MockOrderbookAdapter  # noqa: F401
from app.services.manipulation.social_adapter import MockSocialAdapter  # noqa: F401


class ProviderNotConfiguredError(Exception):
    """Raised when an adapter required for manipulation scanning is not configured."""
    pass


def _collect_provider_feeds(db: Session, tenant_id: int | None, categories: tuple[str, ...]) -> list[tuple[Any, dict, dict]]:
    """Resolve enabled provider adapters + decrypted tenant credentials safely."""
    try:
        from app.services.providers.config_service import ProviderConfigService
        from app.services.providers.registry import registry

        cfg_svc = ProviderConfigService()
        feeds: list[tuple[Any, dict, dict]] = []
        for cat in categories:
            rows = cfg_svc.list(db, category=cat, enabled_only=True, tenant_id=tenant_id)
            for row in rows:
                try:
                    adapter = registry.get(cat, row.provider_name)
                except Exception:
                    continue
                creds = cfg_svc.decrypt_credentials(row) or {}
                feeds.append((adapter, creds, row.config or {}))
        return feeds
    except Exception:
        return []


def build_live_radar_service(db: Session, tenant_id: int | None = None) -> "ManipulationRadarService":
    """Construct a ManipulationRadarService wired with real Crypto Spot+Perp adapters."""
    import app.services.manipulation.data_adapter as da
    from app.services.manipulation.live_adapters import (
        LiveCrossMarketAdapter,
        LiveOnchainAdapter,
        LiveOrderbookAdapter,
        LiveSocialAdapter,
    )

    ohlcv_adapter = da.LiveMarketDataAdapter()
    # In hermetic tests where LiveMarketDataAdapter is monkeypatched to MockMarketDataAdapter,
    # avoid slow live HTTP calls to Binance/GoPlus/CryptoPanic.
    if type(ohlcv_adapter).__name__ != "LiveMarketDataAdapter":
        return ManipulationRadarService(db, adapter=ohlcv_adapter)

    onchain_feeds = _collect_provider_feeds(db, tenant_id, ("onchain",))
    social_feeds = _collect_provider_feeds(db, tenant_id, ("news", "social"))
    return ManipulationRadarService(
        db,
        adapter=ohlcv_adapter,
        cross_market_adapter=LiveCrossMarketAdapter(),
        orderbook_adapter=LiveOrderbookAdapter(),
        social_adapter=LiveSocialAdapter(provider_feeds=social_feeds),
        onchain_adapter=LiveOnchainAdapter(provider_feeds=onchain_feeds),
    )


def _measured_share(features: dict[str, Any], keys: tuple[str, ...]) -> float:
    """Share of a layer's features that could be computed from measured inputs."""
    if not keys:
        return 0.0
    return round(sum(1 for k in keys if k in features) / len(keys), 2)


def _known(dq: dict[str, Any], flag: str, legacy: bool) -> bool:
    """Component measurement flag, falling back to the layer flag on rows stored before it existed."""
    if dq.get("component_flags") is True:
        return bool(dq.get(flag))
    return legacy


def _layer_features(features: dict[str, Any], keys: tuple[str, ...]) -> dict[str, dict[str, float]]:
    """The layer's measured features in the shape clients decode (`{"value": x}`).

    A feature absent from `features` was never measured, so it is omitted instead of reported as 0.
    """
    out: dict[str, dict[str, float]] = {}
    for key in keys:
        value = features.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            continue
        out[key] = {"value": round(float(value), 4)}
    return out


def build_evidence_layers(result: ManipulationResult) -> dict[str, dict]:
    """Summarize 5-layer evidence scores (0..1) and measured coverage for case records.

    `quality` is the share of a layer's features that were actually measured, so a layer whose
    inputs were never published reports low coverage instead of a fixed per-layer constant.
    `available` is false when no component of the layer could be scored, and `score` then stays a
    float (0.0) because clients decode it as non-optional. `features` carries only the layer's
    measured features, each as `{"value": x}`, so an unmeasured input is absent rather than 0.
    """
    f = result.features or {}
    dq = result.data_quality or {}

    layer_a = bool(dq.get("layer_a", True))
    price_scores = [
        score
        for score, known in (
            (result.stop_hunt_score, _known(dq, "stop_hunt", layer_a)),
            (result.pump_dump_score, _known(dq, "pump_dump", layer_a)),
            (result.liquidity_trap_score, _known(dq, "liquidity_trap", layer_a)),
        )
        if known
    ]
    a_available = bool(price_scores)
    a_score = round(max(price_scores) / 100.0, 4) if price_scores else 0.0

    book_scores = [
        f[key] for key in ("spoof_score", "depth_imbalance_score", "liquidity_void_score") if key in f
    ]
    b_available = bool(dq.get("layer_b")) and bool(book_scores)
    b_score = round(max(book_scores) / 100.0, 4) if b_available else 0.0

    c_available = _known(dq, "holder_concentration", bool(dq.get("layer_c")))
    c_score = round(result.holder_concentration_score / 100.0, 4) if c_available else 0.0

    social_scores = [
        f[key] for key in ("kol_pump_score", "retail_fomo_score", "sentiment_extreme_score") if key in f
    ]
    d_available = bool(dq.get("layer_d")) and bool(social_scores)
    d_score = round(max(social_scores) / 100.0, 4) if d_available else 0.0

    e_available = _known(dq, "funding_squeeze", bool(dq.get("layer_e")))
    e_score = round(result.funding_squeeze_score / 100.0, 4) if e_available else 0.0

    return {
        "A_price": {
            "available": a_available,
            "score": a_score,
            "quality": _measured_share(f, PRICE_FEATURE_KEYS),
            "features": _layer_features(f, PRICE_FEATURE_KEYS),
        },
        "B_orderbook": {
            "available": b_available,
            "score": b_score,
            "quality": _measured_share(f, ORDERBOOK_FEATURE_KEYS),
            "features": _layer_features(f, ORDERBOOK_FEATURE_KEYS),
        },
        "C_onchain": {
            "available": c_available,
            "score": c_score,
            "quality": _measured_share(f, ONCHAIN_FEATURE_KEYS),
            "features": _layer_features(f, ONCHAIN_FEATURE_KEYS),
        },
        "D_social": {
            "available": d_available,
            "score": d_score,
            "quality": _measured_share(f, SOCIAL_FEATURE_KEYS),
            "features": _layer_features(f, SOCIAL_FEATURE_KEYS),
        },
        "E_cross_market": {
            "available": e_available,
            "score": e_score,
            "quality": _measured_share(f, CROSS_MARKET_FEATURE_KEYS),
            "features": _layer_features(f, CROSS_MARKET_FEATURE_KEYS),
        },
    }


class ManipulationRadarService:
    def __init__(
        self,
        session: Session,
        adapter: MarketDataAdapter | None = None,
        cross_market_adapter: CrossMarketAdapter | None = None,
        orderbook_adapter: OrderbookAdapter | None = None,
        social_adapter: SocialAdapter | None = None,
        onchain_adapter: OnchainAdapter | None = None,
    ):
        self._s = session
        self._adapter = adapter
        self._cm_adapter = cross_market_adapter
        self._ob_adapter = orderbook_adapter
        self._social_adapter = social_adapter
        self._oc_adapter = onchain_adapter

    def scan_symbol(self, symbol: str, timeframe: str = "1h") -> ManipulationResult:
        if self._adapter is None:
            raise ProviderNotConfiguredError("MarketDataAdapter is not configured — cannot fetch OHLCV data")

        candles = self._adapter.get_ohlcv(symbol, timeframe, limit=100)
        ohlcv_features = compute_all_features(candles)

        # Fetch cross-market data (Layer E; the adapter returns its own union time grid, so the
        # hourly feeds are bounded by `limit` while the 8-hourly funding window is sized upstream)
        cm_features: dict[str, Any] = {}
        if self._cm_adapter is not None:
            try:
                cm_snapshots = self._cm_adapter.get_history(symbol, limit=35)
                if cm_snapshots:
                    cm_features = compute_cross_market_features([s.to_dict() for s in cm_snapshots])
            except Exception:
                cm_features = {}

        # Fetch orderbook data (Layer B)
        ob_features: dict[str, Any] = {}
        if self._ob_adapter is not None:
            try:
                ob_snapshots = self._ob_adapter.get_history(symbol, limit=60)
                if ob_snapshots:
                    ob_features = compute_orderbook_features([s.to_dict() for s in ob_snapshots])
            except Exception:
                ob_features = {}

        # Fetch on-chain data (Layer C)
        oc_features: dict[str, Any] = {}
        if self._oc_adapter is not None:
            try:
                oc_snapshots = self._oc_adapter.get_history(symbol, limit=30)
                if oc_snapshots:
                    oc_features = compute_onchain_features([s.to_dict() for s in oc_snapshots])
            except Exception:
                oc_features = {}

        # Fetch social/news data (Layer D)
        social_features: dict[str, Any] = {}
        if self._social_adapter is not None:
            try:
                social_snapshots = self._social_adapter.get_history(symbol, limit=48)
                if social_snapshots:
                    social_features = compute_social_features([s.to_dict() for s in social_snapshots])
            except Exception:
                social_features = {}

        # Merge all features
        features = {**ohlcv_features, **cm_features, **ob_features, **oc_features, **social_features}

        result = compute_manipulation_scores(
            features,
            symbol=symbol,
            timeframe=timeframe,
            cross_market_features=cm_features,
            orderbook_features=ob_features,
            onchain_features=oc_features,
            social_features=social_features,
        )

        record = ManipulationScore(
            symbol=symbol,
            timeframe=timeframe,
            scores=result.to_scores_dict(),
            risk_level=result.risk_level,
            features=result.features,
            reasoning=result.reasoning,
            data_quality=result.data_quality,
        )
        self._s.add(record)
        self._s.flush()
        result.features["_record_id"] = str(record.id)
        return result

    def get_latest_score(self, symbol: str) -> ManipulationScore | None:
        stmt = (
            select(ManipulationScore)
            .where(ManipulationScore.symbol == symbol)
            .order_by(ManipulationScore.created_at.desc())
            .limit(1)
        )
        return self._s.scalar(stmt)

    def list_scores(
        self, *, risk_level: str | None = None, limit: int = 50,
    ) -> list[ManipulationScore]:
        stmt = select(ManipulationScore)
        if risk_level:
            stmt = stmt.where(ManipulationScore.risk_level == risk_level)
        stmt = stmt.order_by(ManipulationScore.created_at.desc()).limit(limit)
        return list(self._s.scalars(stmt).all())
