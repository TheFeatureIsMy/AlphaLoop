"""Tenant-scoped configurable Research Skills & External MCP Server models."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ResearchSkill(Base):
    """User-configurable Research Skill overlaid onto built-in specs/skills/*/SKILL.md."""

    __tablename__ = "research_skills"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_research_skills_tenant_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(96), nullable=False)
    description = Column(String(256), nullable=False, default="")
    markets = Column(JSON, nullable=False, default=lambda: ["all"])
    tracks = Column(JSON, nullable=False, default=lambda: ["all"])  # ["all"] | ["fundamental_deep"] | ["tactical_momentum"]
    instructions = Column(Text, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class ExternalMcpServer(Base):
    """External MCP JSON-RPC 2.0 server mounted into AlphaLoop research agents."""

    __tablename__ = "external_mcp_servers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_external_mcp_servers_tenant_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(64), nullable=False)       # slug e.g. "tavily-mcp"
    label = Column(String(128), nullable=False)     # display label
    base_url = Column(String(512), nullable=False)  # Streamable HTTP / JSON-RPC 2.0 endpoint URL
    transport = Column(String(32), nullable=False, default="http_jsonrpc")
    credentials_encrypted = Column(Text, nullable=True)  # encrypted {"api_key": ..., "auth_header": ...}
    custom_headers = Column(JSON, nullable=False, default=dict)
    discovered_tools = Column(JSON, nullable=False, default=list)  # [{name, description, inputSchema}]
    enabled = Column(Boolean, nullable=False, default=True)
    auto_attach_tracks = Column(JSON, nullable=False, default=list)  # e.g. ["fundamental_deep", "tactical_momentum"]
    status = Column(String(24), nullable=False, default="untested")  # untested | active | error
    last_error = Column(Text, nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
