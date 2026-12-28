"""Platform-wide user presence, feature usage, and error/crash telemetry ORM model."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Index, Integer, String, Text

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PlatformTelemetryEvent(Base):
    """Superadmin-only operational telemetry (redacted; never stores secrets or trading credentials)."""

    __tablename__ = "platform_telemetry_events"
    __table_args__ = (
        Index("ix_platform_telemetry_kind_created", "event_kind", "created_at"),
        Index("ix_platform_telemetry_user_created", "user_id", "created_at"),
        Index("ix_platform_telemetry_feature_created", "feature_key", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)
    event_kind = Column(String(24), nullable=False, index=True)  # api_request | api_error | frontend_error
    user_id = Column(Integer, nullable=True, index=True)
    username = Column(String(64), nullable=True)
    tenant_id = Column(Integer, nullable=True, index=True)
    feature_key = Column(String(48), nullable=False, default="other", index=True)
    method = Column(String(12), nullable=True)
    path = Column(String(256), nullable=True)
    status_code = Column(Integer, nullable=True, index=True)
    latency_ms = Column(Integer, nullable=True)
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    client_route = Column(String(256), nullable=True)
    user_agent = Column(String(256), nullable=True)
    ip_address = Column(String(64), nullable=True)
