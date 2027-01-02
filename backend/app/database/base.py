import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


# The application stores naive UTC in ``timestamptz`` columns and reads them back as naive
# UTC. PostgreSQL interprets a naive value in the session TimeZone, so a server configured for
# a local zone would persist every timestamp at the wrong instant and hand reads back in that
# zone. Pinning the session keeps that contract true on any server; it is a startup parameter,
# so it is not undone by a rolled-back transaction.
PG_CONNECT_ARGS = {"options": "-c timezone=UTC"}


class Base(DeclarativeBase):
    pass


class UUIDMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
