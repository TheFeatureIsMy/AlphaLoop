"""Agents router — TradingAgents Configurable Execution Framework & Scheduled Hunter.

Manages declarative AgentProfile definitions (overlaid onto specs/agents/*.md),
exposes the live MCP tool catalog and Research Skills (specs/skills/*/SKILL.md),
and dispatches on-demand or scheduled runs via Command Bus -> TradingAgents v3.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.domain.command import CommandBusCommand
from app.domain.enums import CommandType
from app.models.agent_signal import AgentProfile
from app.security.deps import get_current_tenant_id
from app.services.command_bus import CommandBusService
from app.services.research.spec_loader import (
    ACTIVE_V5_BUILTIN_NAMES,
    BUILTIN_STAGE_MAP,
    BUILTIN_TRACK_MAP,
    TOOL_METADATA_CN,
    load_agent_specs,
    load_effective_skill_specs,
    load_skill_specs,
)
from app.services.research.tool_registry import TOOL_DEFINITIONS

router = APIRouter(prefix="/api/agents", tags=["agent-platform"])

RUNTIME_TYPES = ("native", "tradingagents")
PERMISSION_MODES = ("readonly", "approval", "auto")
TRIGGER_TYPES = ("manual", "schedule", "event")
OUTPUT_TARGETS = ("inbox", "signals", "growth")
VALID_KINDS = ("specialist", "bull", "bear", "judge", "hunter", "research", "signal", "ops")


def _tenant_int(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_watch_symbols(raw: str | None) -> list[str]:
    if not raw:
        return []
    # Ignore legacy host filesystem paths left over from macOS sandbox profiles
    cleaned = raw.strip()
    if cleaned.startswith("/") or cleaned.startswith("~") or "\\" in cleaned:
        return []
    out: list[str] = []
    for part in cleaned.replace("，", ",").split(","):
        sym = part.strip().upper()
        if sym and sym not in out:
            out.append(sym)
    return out[:12]


class AgentRunRequest(BaseModel):
    symbol: str = "BTC/USDT"
    analysis_date: str | None = None
    asset_type: str = "all"
    prompt: str | None = None
    timeframe: str = "1d"
    selected_analysts: list[str] = Field(default_factory=lambda: ["market", "social", "news", "fundamentals"])
    llm_provider: str | None = None
    max_debate_rounds: int = Field(default=1, ge=1, le=3)
    max_risk_rounds: int = Field(default=1, ge=1, le=3)


class AgentUpsertRequest(BaseModel):
    name: str
    kind: str = "specialist"
    description: str | None = None
    runtime_type: str = "native"
    model: str | None = None
    cwd: str | None = None
    watch_symbols: list[str] | None = None
    permission_mode: str = "readonly"
    allowed_tools: list[str] = Field(default_factory=list)
    max_turns: int = Field(default=4, ge=1, le=200)
    trigger_type: str = "manual"
    output_target: str = "inbox"
    system_prompt: str | None = None

    def validate_enums(self):
        if self.runtime_type not in RUNTIME_TYPES:
            raise HTTPException(422, f"runtime_type 必须是 {RUNTIME_TYPES}")
        if self.permission_mode not in PERMISSION_MODES:
            raise HTTPException(422, f"permission_mode 必须是 {PERMISSION_MODES}")
        if self.trigger_type not in TRIGGER_TYPES:
            raise HTTPException(422, f"trigger_type 必须是 {TRIGGER_TYPES}")
        if self.output_target not in OUTPUT_TARGETS:
            raise HTTPException(422, f"output_target 必须是 {OUTPUT_TARGETS}")
        if self.kind not in VALID_KINDS:
            raise HTTPException(422, f"kind 必须是 {VALID_KINDS}")


class SyncPresetsRequest(BaseModel):
    reset_name: str | None = None
    upgrade_stale: bool = True


class SkillUpsertRequest(BaseModel):
    name: str
    description: str = ""
    markets: list[str] = Field(default_factory=lambda: ["all"])
    tracks: list[str] = Field(default_factory=lambda: ["all"])
    instructions: str
    enabled: bool = True


def _profile_dict(p: AgentProfile, builtin_names: set[str] | None = None) -> dict:
    builtins = builtin_names if builtin_names is not None else set(ACTIVE_V5_BUILTIN_NAMES)
    stage = BUILTIN_STAGE_MAP.get(p.name, p.kind if p.kind in ("specialist", "bull", "bear", "judge", "hunter") else "specialist")
    track = BUILTIN_TRACK_MAP.get(p.name, "custom")
    return {
        "id": p.id,
        "name": p.name,
        "kind": p.kind,
        "stage": stage,
        "track": track,
        "is_builtin": p.name in builtins,
        "status": p.status,
        "description": p.description,
        "runtime_type": "native",
        "model": p.model,
        "cwd": p.cwd,
        "watch_symbols": _parse_watch_symbols(p.cwd),
        "permission_mode": p.permission_mode,
        "allowed_tools": p.allowed_tools or [],
        "max_turns": p.max_turns,
        "trigger_type": p.trigger_type,
        "output_target": p.output_target,
        "system_prompt": p.system_prompt,
        "last_heartbeat_at": p.last_heartbeat_at.isoformat() if p.last_heartbeat_at else None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


@router.get("/catalog")
def get_agent_framework_catalog(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Return live built-in + external MCP tools, effective Research Skills, and V5 Dual-Track presets."""
    tid = _tenant_int(tenant_raw)
    specs = load_agent_specs()
    skills = load_effective_skill_specs(db=db, tenant_id=tid)

    tools = []
    for tool_name, schema in TOOL_DEFINITIONS.items():
        meta = TOOL_METADATA_CN.get(tool_name, {})
        tools.append({
            "name": tool_name,
            "label": meta.get("label") or tool_name,
            "description": meta.get("desc") or schema.get("description") or "",
            "source": "builtin",
        })

    # Append discovered tools from enabled external MCP servers
    try:
        from app.models.research_extensions import ExternalMcpServer

        q = db.query(ExternalMcpServer).filter(ExternalMcpServer.enabled.is_(True))
        if tid is not None:
            q = q.filter((ExternalMcpServer.tenant_id == tid) | (ExternalMcpServer.tenant_id.is_(None)))
        for srv in q.order_by(ExternalMcpServer.id.asc()).all():
            for dt in (srv.discovered_tools or []):
                tname = str(dt.get("name") or "").strip()
                if not tname:
                    continue
                tools.append({
                    "name": f"mcp:{srv.name}:{tname}",
                    "label": f"[MCP · {srv.label}] {tname}",
                    "description": str(dt.get("description") or f"外部 MCP 服务器 {srv.label} 提供的工具"),
                    "source": f"mcp:{srv.name}",
                })
    except Exception:
        pass

    skill_items = [
        {
            "id": sk.db_id,
            "name": sk.name,
            "description": sk.description,
            "markets": sk.markets,
            "tracks": sk.tracks,
            "instructions": sk.instructions,
            "enabled": sk.enabled,
            "is_builtin": sk.is_builtin,
        }
        for sk in skills.values()
    ]

    presets = [
        {
            "name": sp.name,
            "label": sp.label,
            "stage": sp.stage,
            "track": BUILTIN_TRACK_MAP.get(sp.name, "custom"),
            "description": sp.description,
            "tier": sp.tier,
            "tools": sp.tools,
            "steps": sp.steps,
            "instructions": sp.instructions,
        }
        for name, sp in specs.items()
        if name in ACTIVE_V5_BUILTIN_NAMES
    ]
    return {
        "engine": "tradingagents_v5_dual_track",
        "tools": tools,
        "skills": skill_items,
        "presets": presets,
    }


@router.post("/sync-presets")
def sync_builtin_presets(
    body: SyncPresetsRequest | None = None,
    db: Session = Depends(get_db),
):
    """Seed missing V5 Dual-Track presets, archive legacy orphan `news_macro`, and optionally upgrade stale builtin rows."""
    specs = load_agent_specs()
    req = body or SyncPresetsRequest()
    created: list[str] = []
    reset_done: list[str] = []
    archived: list[str] = []

    # Archive legacy orphan news_macro replaced by Track A field_researcher & Track B catalyst_tracer
    legacy_nm = db.scalar(select(AgentProfile).where(AgentProfile.name == "news_macro"))
    if legacy_nm is not None and legacy_nm.status != "archived":
        legacy_nm.status = "archived"
        archived.append("news_macro")

    for name in ACTIVE_V5_BUILTIN_NAMES:
        sp = specs.get(name)
        if sp is None:
            continue
        existing = db.scalar(select(AgentProfile).where(AgentProfile.name == name))
        if existing is None:
            profile = AgentProfile(
                name=sp.name,
                kind=sp.stage,
                status="active",
                description=f"{sp.label} · {sp.description}".strip(" ·"),
                runtime_type="native",
                model=sp.tier,
                cwd=None,
                permission_mode="readonly",
                allowed_tools=list(sp.tools),
                max_turns=sp.steps,
                trigger_type="manual",
                output_target="inbox",
                system_prompt=sp.instructions,
            )
            db.add(profile)
            created.append(name)
        else:
            should_reset = bool(req.reset_name and req.reset_name == name)
            should_upgrade = bool(req.upgrade_stale and not req.reset_name)
            if should_reset or should_upgrade:
                # Only upgrade if explicitly resetting OR existing row is stale legacy boilerplate
                db_p = (existing.system_prompt or "").strip()
                is_stale = (
                    not db_p
                    or (name == "cio_judge" and "earnings_forecast" not in db_p)
                    or (name == "radar_risk" and "stabilization_status" not in db_p)
                    or (name in ("bull_researcher", "bear_devil_advocate") and "Track A" not in db_p)
                    or db_p.startswith("You are the Quantitative & Market Structure Analyst")
                    or db_p.startswith("You are AlphaLoop's Senior Quantitative")
                )
                if should_reset or is_stale:
                    existing.kind = sp.stage
                    if should_reset:
                        existing.status = "active"
                    existing.description = f"{sp.label} · {sp.description}".strip(" ·")
                    existing.runtime_type = "native"
                    existing.model = sp.tier
                    existing.allowed_tools = list(sp.tools)
                    existing.max_turns = sp.steps
                    existing.system_prompt = sp.instructions
                    reset_done.append(name)

    db.commit()
    return {
        "created": created,
        "reset": reset_done,
        "archived": archived,
        "total_presets": len(ACTIVE_V5_BUILTIN_NAMES),
    }


@router.get("/skills")
def list_research_skills(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """List all effective Research Skills (built-in SKILL.md overlaid with tenant DB rows)."""
    tid = _tenant_int(tenant_raw)
    skills = load_effective_skill_specs(db=db, tenant_id=tid)
    return {
        "skills": [
            {
                "id": sk.db_id,
                "name": sk.name,
                "description": sk.description,
                "markets": sk.markets,
                "tracks": sk.tracks,
                "instructions": sk.instructions,
                "enabled": sk.enabled,
                "is_builtin": sk.is_builtin,
            }
            for sk in skills.values()
        ]
    }


@router.post("/skills")
def upsert_research_skill(
    body: SkillUpsertRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Create a new custom Research Skill or override a built-in skill for the current tenant."""
    from app.models.research_extensions import ResearchSkill

    tid = _tenant_int(tenant_raw)
    clean_name = body.name.strip().lower().replace(" ", "-")
    if not clean_name or len(clean_name) > 96:
        raise HTTPException(422, "技能名称不能为空且不超过 96 字符")
    if not body.instructions.strip():
        raise HTTPException(422, "技能规则正文不能为空")

    q = db.query(ResearchSkill).filter(ResearchSkill.name == clean_name)
    q = q.filter(ResearchSkill.tenant_id == tid) if tid is not None else q.filter(ResearchSkill.tenant_id.is_(None))
    row = q.first()
    if row is None:
        row = ResearchSkill(
            tenant_id=tid,
            name=clean_name,
            description=body.description.strip(),
            markets=body.markets or ["all"],
            tracks=body.tracks or ["all"],
            instructions=body.instructions.strip(),
            enabled=bool(body.enabled),
        )
        db.add(row)
    else:
        row.description = body.description.strip()
        row.markets = body.markets or ["all"]
        row.tracks = body.tracks or ["all"]
        row.instructions = body.instructions.strip()
        row.enabled = bool(body.enabled)
    db.commit()
    db.refresh(row)
    builtins = load_skill_specs()
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "markets": row.markets,
        "tracks": row.tracks,
        "instructions": row.instructions,
        "enabled": row.enabled,
        "is_builtin": row.name in builtins,
    }


@router.delete("/skills/{skill_name}")
def delete_or_reset_research_skill(
    skill_name: str,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Delete a custom skill or reset a built-in skill override back to its SKILL.md default."""
    from app.models.research_extensions import ResearchSkill

    tid = _tenant_int(tenant_raw)
    q = db.query(ResearchSkill).filter(ResearchSkill.name == skill_name.strip())
    q = q.filter(ResearchSkill.tenant_id == tid) if tid is not None else q.filter(ResearchSkill.tenant_id.is_(None))
    row = q.first()
    if row is not None:
        db.delete(row)
        db.commit()
    is_builtin = skill_name.strip() in load_skill_specs()
    return {"deleted": True, "reset_to_builtin": is_builtin, "name": skill_name.strip()}


@router.get("")
def list_agents(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    profiles = (
        db.query(AgentProfile)
        .filter(AgentProfile.status != "archived")
        .order_by(AgentProfile.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    builtins = set(BUILTIN_STAGE_MAP.keys())
    return {
        "state": "healthy",
        "reason_codes": [],
        "available_actions": [],
        "agents": [_profile_dict(p, builtins) for p in profiles],
        "total": len(profiles),
    }


@router.get("/runtimes")
def get_runtimes():
    """Return active TradingAgents v3 native runtime readiness (no broken local CLI sandboxes)."""
    skills = load_skill_specs()
    return {
        "runtimes": {
            "native": {
                "available": True,
                "reason": None,
                "label": "TradingAgents v3 原生编排引擎",
                "tools_count": len(TOOL_DEFINITIONS),
                "skills_count": len(skills),
            }
        }
    }


@router.get("/tasks")
def list_agent_tasks(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Agent task queue — run_agent_task commands from the Command Bus."""
    tenant_id = _tenant_int(tenant_raw)
    stmt = (
        select(CommandBusCommand)
        .where(CommandBusCommand.command_type == CommandType.RUN_AGENT_TASK.value)
        .order_by(CommandBusCommand.created_at.desc())
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(CommandBusCommand.tenant_id == tenant_id)
    commands = list(db.scalars(stmt).all())
    return {
        "state": "healthy",
        "reason_codes": [],
        "available_actions": [],
        "tasks": [
            {
                "task_id": str(c.id),
                "agent_id": (c.payload or {}).get("agent_id"),
                "agent_name": (c.payload or {}).get("agent_name"),
                "runtime_type": "native",
                "symbol": (c.payload or {}).get("symbol"),
                "output_target": (c.payload or {}).get("output_target", "inbox"),
                "status": c.status,
                "result": (c.payload or {}).get("result"),
                "error_code": c.error_code,
                "error_message": c.error_message,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "completed_at": c.completed_at.isoformat() if c.completed_at else None,
            }
            for c in commands
        ],
        "total": len(commands),
    }


@router.get("/{agent_id}")
def get_agent(agent_id: int, db: Session = Depends(get_db)):
    profile = db.get(AgentProfile, agent_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return _profile_dict(profile)


@router.post("", status_code=201)
def create_agent(req: AgentUpsertRequest, db: Session = Depends(get_db)):
    req.validate_enums()
    clean_name = req.name.strip()
    if not clean_name:
        raise HTTPException(422, "Agent 名称不能为空")
    exists = db.scalar(select(AgentProfile).where(AgentProfile.name == clean_name))
    if exists and exists.status != "archived":
        raise HTTPException(status_code=409, detail="同名 Agent 已存在")

    encoded_watchlist = (
        ",".join(s.strip().upper() for s in req.watch_symbols if s.strip())
        if req.watch_symbols is not None
        else req.cwd
    )

    if exists and exists.status == "archived":
        exists.status = "active"
        exists.kind = req.kind
        exists.description = req.description
        exists.runtime_type = "native"
        exists.model = req.model
        exists.cwd = encoded_watchlist
        exists.permission_mode = req.permission_mode
        exists.allowed_tools = req.allowed_tools
        exists.max_turns = req.max_turns
        exists.trigger_type = req.trigger_type
        exists.output_target = req.output_target
        exists.system_prompt = req.system_prompt
        db.commit()
        db.refresh(exists)
        return _profile_dict(exists)

    profile = AgentProfile(
        name=clean_name,
        kind=req.kind,
        description=req.description,
        runtime_type="native",
        model=req.model,
        cwd=encoded_watchlist,
        permission_mode=req.permission_mode,
        allowed_tools=req.allowed_tools,
        max_turns=req.max_turns,
        trigger_type=req.trigger_type,
        output_target=req.output_target,
        system_prompt=req.system_prompt,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _profile_dict(profile)


@router.put("/{agent_id}")
def update_agent(agent_id: int, req: AgentUpsertRequest, db: Session = Depends(get_db)):
    req.validate_enums()
    profile = db.get(AgentProfile, agent_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    encoded_watchlist = (
        ",".join(s.strip().upper() for s in req.watch_symbols if s.strip())
        if req.watch_symbols is not None
        else req.cwd
    )
    profile.name = req.name.strip() or profile.name
    profile.kind = req.kind
    profile.description = req.description
    profile.runtime_type = "native"
    profile.model = req.model
    profile.cwd = encoded_watchlist
    profile.permission_mode = req.permission_mode
    profile.allowed_tools = req.allowed_tools
    profile.max_turns = req.max_turns
    profile.trigger_type = req.trigger_type
    profile.output_target = req.output_target
    profile.system_prompt = req.system_prompt
    db.commit()
    db.refresh(profile)
    return _profile_dict(profile)


@router.patch("/{agent_id}/toggle")
def toggle_agent(agent_id: int, db: Session = Depends(get_db)):
    """Toggle an agent between active (included in TradingAgents pipeline) and paused."""
    profile = db.get(AgentProfile, agent_id)
    if profile is None or profile.status == "archived":
        raise HTTPException(status_code=404, detail="Agent not found")
    profile.status = "paused" if profile.status == "active" else "active"
    db.commit()
    db.refresh(profile)
    return _profile_dict(profile)


@router.delete("/{agent_id}")
def delete_agent(agent_id: int, db: Session = Depends(get_db)):
    profile = db.get(AgentProfile, agent_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    profile.status = "archived"
    db.commit()
    return {"state": "healthy", "archived_id": agent_id}


@router.post("/{agent_id}/run", status_code=202)
def run_agent(
    agent_id: int,
    req: AgentRunRequest = AgentRunRequest(),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Enqueue a TradingAgents v3 execution task on the Command Bus."""
    profile = db.get(AgentProfile, agent_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    watch_list = _parse_watch_symbols(profile.cwd)
    target_symbol = req.symbol or (watch_list[0] if watch_list else "BTC/USDT")
    analysis_date = req.analysis_date or datetime.now(timezone.utc).date().isoformat()
    idempotency_key = (
        f"run_agent_task:{agent_id}:{target_symbol}:{analysis_date}:"
        f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    )
    tenant_id = _tenant_int(tenant_raw)

    bus = CommandBusService(db)
    cmd, created = bus.enqueue(
        command_type=CommandType.RUN_AGENT_TASK.value,
        aggregate_type="agent_profile",
        tenant_id=tenant_id,
        payload={
            "agent_id": agent_id,
            "agent_name": profile.name,
            "tenant_id": tenant_id,
            "symbol": target_symbol,
            "analysis_date": analysis_date,
            "asset_type": req.asset_type,
            "timeframe": req.timeframe,
            "prompt": req.prompt,
            "runtime_type": "native",
            "model": profile.model,
            "allowed_tools": profile.allowed_tools or [],
            "max_turns": profile.max_turns,
            "output_target": profile.output_target,
            "system_prompt": profile.system_prompt,
            "selected_analysts": req.selected_analysts,
            "llm_provider": req.llm_provider,
            "max_debate_rounds": req.max_debate_rounds,
            "max_risk_rounds": req.max_risk_rounds,
        },
        idempotency_key=idempotency_key,
        requested_by=f"api:agents/{agent_id}/run",
        timeout_sec=900,
    )
    db.commit()
    db.refresh(cmd)

    return {
        "state": "running",
        "reason_codes": [],
        "available_actions": [
            {"type": "cancel_task", "enabled": True, "label": "取消任务"},
        ],
        "task_id": str(cmd.id),
        "status": cmd.status,
        "message": "agent task enqueued" if created else "task already exists",
    }


@router.post("/tasks/{task_id}/cancel")
def cancel_agent_task(
    task_id: str,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Cancel a queued agent task (Command Bus cancel semantics)."""
    try:
        command_id = uuid.UUID(task_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid task id")

    tenant_id = _tenant_int(tenant_raw)
    cmd = db.get(CommandBusCommand, command_id)
    if (
        cmd is None
        or cmd.command_type != CommandType.RUN_AGENT_TASK.value
        or (tenant_id is not None and cmd.tenant_id != tenant_id)
    ):
        raise HTTPException(status_code=404, detail="Agent task not found")

    bus = CommandBusService(db)
    ok, reason = bus.cancel(command_id)
    db.commit()
    if not ok:
        raise HTTPException(status_code=409, detail={
            "state": "blocked",
            "reason_codes": [f"cancel_{reason}"],
        })
    return {"state": "healthy", "reason_codes": [], "cancelled_task_id": task_id}
