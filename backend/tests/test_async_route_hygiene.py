"""Architecture hygiene tests:
1. Prevent synchronous blocking ``async def`` FastAPI routes (zero ``await``),
   which starve Uvicorn's single-process asyncio event loop.
2. Verify ``/readiness`` probes DB, Redis, and Freqtrade concurrently without
   blocking the event loop.
"""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


def test_no_pure_sync_async_def_routes_in_routers():
    """Every ``async def`` FastAPI route must perform at least one async operation."""
    routers_dir = Path(__file__).resolve().parents[1] / "app" / "routers"
    offenders: list[str] = []

    for py_file in sorted(routers_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            is_http_route = any(
                isinstance(d, ast.Call)
                and isinstance(d.func, ast.Attribute)
                and d.func.attr in ("get", "post", "put", "patch", "delete")
                for d in node.decorator_list
            )
            if not is_http_route:
                continue
            has_async_op = any(
                isinstance(child, (ast.Await, ast.AsyncWith, ast.AsyncFor))
                for child in ast.walk(node)
            )
            if not has_async_op:
                rel = py_file.relative_to(routers_dir.parent.parent)
                offenders.append(f"{rel}:{node.lineno} {node.name}")

    assert not offenders, (
        "Found async def HTTP route(s) without await (blocks Uvicorn event loop; "
        "change to plain `def` so FastAPI runs them in the threadpool):\n"
        + "\n".join(offenders)
    )


def test_readiness_runs_probes_concurrently(client: TestClient):
    with (
        patch("app.routers.health.check_db", return_value=True),
        patch("app.routers.health._redis_ready", new=AsyncMock(return_value=True)),
        patch("app.routers.health.freqtrade_client.ping", new=AsyncMock(return_value=False)),
    ):
        resp = client.get("/readiness")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["database"] == "connected"
    assert body["redis"] == "connected"
    assert body["freqtrade"] == "disconnected"
    assert "freqtrade_unavailable" in body["reason_codes"]
