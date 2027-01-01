"""Materialize live whole-market presets into the strategy workshop.

Paper deployments can run from a DSL snapshot without a StrategyV2 row.
The workshop catalog and the strategy canvas only read StrategyV2, so
Champion F and APEX stay invisible until this seed links them.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.domain.strategy import StrategyV2, StrategyVersion
from app.models.v3_execution import StrategyDeployment
from app.services.dsl_hasher import compute_dsl_hash
from app.services.dsl_validator import DSLValidator
from app.services.strategy_presets import CRYPTO_CORE_SATELLITE_PRESETS

logger = logging.getLogger(__name__)

WORKSHOP_PRESET_KEYS = (
    "crypto_hf_3e_bandit_15m",
    "crypto_market_neutral_mom_24h",
    "crypto_macro_donchian_cta_4h",
    "crypto_adaptive_dna_v3_1h",
    "crypto_apex_512_monster_4h",
    "crypto_whole_market_alpha_1h",
)

_TAG_BY_KEY = {
    "crypto_hf_3e_bandit_15m": "hf_3e_bandit",
    "crypto_market_neutral_mom_24h": "market_neutral_mom",
    "crypto_macro_donchian_cta_4h": "macro_donchian_cta",
    "crypto_adaptive_dna_v3_1h": "adaptive_dna_v3",
    "crypto_apex_512_monster_4h": "apex_512",
    "crypto_whole_market_alpha_1h": "champion_f",
}


def _preset_tag(preset: dict[str, Any]) -> str:
    return _TAG_BY_KEY[preset["key"]]


def _tags_of(dsl: dict | None) -> list[str]:
    if not isinstance(dsl, dict):
        return []
    meta = dsl.get("metadata")
    if not isinstance(meta, dict):
        return []
    tags = meta.get("tags") or []
    return [str(t) for t in tags]


def _deployment_matches(preset_key: str, dep: StrategyDeployment) -> bool:
    dsl = dep.dsl_snapshot if isinstance(dep.dsl_snapshot, dict) else {}
    tags = _tags_of(dsl)
    if preset_key == "crypto_hf_3e_bandit_15m":
        return dsl.get("engine_profile") == "hf_3e_bandit_15m" or "hf_3e_bandit" in tags
    if preset_key == "crypto_market_neutral_mom_24h":
        return dsl.get("engine_profile") == "market_neutral_mom_24h" or "market_neutral_mom" in tags
    if preset_key == "crypto_macro_donchian_cta_4h":
        return dsl.get("engine_profile") == "macro_donchian_cta_4h" or "macro_donchian_cta" in tags
    if preset_key == "crypto_adaptive_dna_v3_1h":  # gitleaks:allow
        return dsl.get("engine_profile") == "adaptive_dna_v3_1h" or "adaptive_dna_v3" in tags
    if preset_key == "crypto_apex_512_monster_4h":  # gitleaks:allow
        return dsl.get("engine_profile") == "apex_512_monster_4h" or "apex_512" in tags
    if preset_key == "crypto_whole_market_alpha_1h":
        return "champion_f" in tags
    return False


def _latest_version(db: Session, strategy_id) -> StrategyVersion | None:
    return (
        db.query(StrategyVersion)
        .filter(StrategyVersion.strategy_id == strategy_id)
        .order_by(StrategyVersion.version_no.desc())
        .first()
    )


def _find_strategy(db: Session, tenant_id: int, preset: dict[str, Any]) -> StrategyV2 | None:
    tag = _preset_tag(preset)
    rows = (
        db.query(StrategyV2)
        .filter(
            StrategyV2.tenant_id == tenant_id,
            StrategyV2.status != "archived",
        )
        .all()
    )
    by_name = next((row for row in rows if row.name == preset["name"]), None)
    if by_name is not None:
        return by_name
    for row in rows:
        latest = _latest_version(db, row.id)
        if latest is not None and tag in _tags_of(latest.rule_dsl):
            return row
    return None


def _has_valid_active_strategy(db: Session, tenant_id: int, dep: StrategyDeployment) -> bool:
    """Return True if deployment already points to an existing non-archived StrategyV2 for this tenant."""
    if not dep.strategy_id:
        return False
    try:
        import uuid

        sid = uuid.UUID(str(dep.strategy_id))
    except (TypeError, ValueError):
        return False
    row = (
        db.query(StrategyV2)
        .filter(
            StrategyV2.id == sid,
            StrategyV2.tenant_id == tenant_id,
            StrategyV2.status != "archived",
        )
        .first()
    )
    return row is not None


def _append_version(db: Session, strategy: StrategyV2, dsl: dict[str, Any], tenant_id: int) -> StrategyVersion:
    latest = _latest_version(db, strategy.id)
    version_no = (latest.version_no + 1) if latest is not None else 1
    version = StrategyVersion(
        strategy_id=strategy.id,
        version_no=version_no,
        status="draft",
        tenant_id=tenant_id,
        dsl_version=str(dsl.get("schema_version") or "2.5"),
        rule_dsl=dsl,
        dsl_hash=compute_dsl_hash(dsl),
        created_by="workshop_preset_seed",
    )
    db.add(version)
    db.flush()
    return version


def _cleared_symbols(dsl: dict[str, Any]) -> dict[str, Any]:
    cloned = dict(dsl)
    cloned["symbols"] = []
    return cloned


def ensure_deployed_workshop_strategies(db: Session) -> list[dict[str, Any]]:
    """Create workshop rows for tenants that already run these presets.

    Only tenants with a matching paper/live deployment are touched, so a
    fresh database does not grow demo strategies. Symbols on the linked
    deployment are cleared: the runner scans the dynamic universe.
    """
    presets = [p for p in CRYPTO_CORE_SATELLITE_PRESETS if p["key"] in WORKSHOP_PRESET_KEYS]
    if not presets:
        return []

    validator = DSLValidator()
    for preset in presets:
        report = validator.validate(preset["dsl"])
        if not report.valid:
            raise RuntimeError(
                f"Preset {preset['key']} failed validation: "
                f"{[(e.code, e.path, e.message) for e in report.errors]}"
            )

    deployments = db.query(StrategyDeployment).all()
    tenant_ids = sorted({
        int(dep.tenant_id)
        for dep in deployments
        if dep.tenant_id is not None and any(_deployment_matches(p["key"], dep) for p in presets)
    })
    results: list[dict[str, Any]] = []
    for tenant_id in tenant_ids:
        tenant_deps = [dep for dep in deployments if dep.tenant_id == tenant_id]
        for preset in presets:
            matched = [dep for dep in tenant_deps if _deployment_matches(preset["key"], dep)]
            if not matched:
                continue
            # Only backfill deployments that lack a valid non-archived StrategyV2 link;
            # never clobber existing 1-to-1 strategy links (e.g. v4 vs v5 or 2x vs 2.5x sibling variants).
            unlinked = [dep for dep in matched if not _has_valid_active_strategy(db, tenant_id, dep)]
            if not unlinked:
                for dep in matched:
                    snap = dict(dep.dsl_snapshot or {})
                    if snap.get("symbols"):
                        snap["symbols"] = []
                        dep.dsl_snapshot = snap
                    if dep.symbols:
                        dep.symbols = []
                results.append({
                    "tenant_id": tenant_id,
                    "key": preset["key"],
                    "strategy_id": str(matched[0].strategy_id),
                    "version_id": str(matched[0].strategy_version_id or ""),
                    "action": "exists",
                    "deployments": [dep.id for dep in matched],
                })
                continue
            strategy = _find_strategy(db, tenant_id, preset)
            action = "exists"
            if strategy is None:
                strategy = StrategyV2(
                    name=preset["name"],
                    description=preset["description"],
                    strategy_type=preset["strategy_type"],
                    source_type=preset["source_type"],
                    status="draft",
                    tenant_id=tenant_id,
                )
                db.add(strategy)
                db.flush()
                version = _append_version(db, strategy, dict(preset["dsl"]), tenant_id)
                action = "created"
            else:
                latest = _latest_version(db, strategy.id)
                symbols = latest.rule_dsl.get("symbols") if latest is not None and isinstance(latest.rule_dsl, dict) else None
                if latest is None:
                    version = _append_version(db, strategy, dict(preset["dsl"]), tenant_id)
                    action = "version_added"
                elif symbols:
                    version = _append_version(db, strategy, _cleared_symbols(latest.rule_dsl), tenant_id)
                    action = "symbols_cleared"
                else:
                    version = latest
            strategy.description = preset["description"]
            for dep in unlinked:
                snap = dict(dep.dsl_snapshot or {})
                if snap.get("symbols"):
                    snap["symbols"] = []
                    dep.dsl_snapshot = snap
                if dep.symbols:
                    dep.symbols = []
                dep.strategy_id = str(strategy.id)
                dep.strategy_version_id = str(version.id)
            results.append({
                "tenant_id": tenant_id,
                "key": preset["key"],
                "strategy_id": str(strategy.id),
                "version_id": str(version.id),
                "action": action,
                "deployments": [dep.id for dep in unlinked],
            })
    db.flush()
    return results


def sync_workshop_presets_on_startup() -> None:
    """Best-effort boot hook. Uses WorkerSessionLocal (BYPASSRLS) so PostgreSQL RLS does not hide tenant deployments."""
    from app.database import WorkerSessionLocal

    db = WorkerSessionLocal()
    try:
        rows = ensure_deployed_workshop_strategies(db)
        db.commit()
        if rows:
            logger.info("workshop presets synced: %s", rows)
    except Exception:
        db.rollback()
        logger.exception("workshop preset sync failed")
    finally:
        db.close()
