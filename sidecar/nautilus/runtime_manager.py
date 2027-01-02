"""Supervised process manager & kill-switch controller for NautilusTrader Sidecar v2.

Responsibilities:
- Persists native Python strategy modules + deployment configs on disk.
- Supervises isolated ``node_runner.py`` child processes (one per deployment).
- Tails structured ``ALPHALOOP_EVENT:<json>`` lines from child stdout and forwards
  verified fill events to AlphaLoop Control Plane over HMAC-SHA256 HTTP.
- Enforces a persistent fail-closed kill-switch sentinel file on disk so a sidecar
  restart never silently resumes live trading after an emergency stop.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import hmac
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp

logger = logging.getLogger("alphaloop.nautilus.runtime")

EVENT_PREFIX = "ALPHALOOP_EVENT:"
SUPPORTED_VENUES = (
    "BINANCE",
    "OKX",
    "BYBIT",
    "DYDX",
    "HYPERLIQUID",
    "POLYMARKET",
    "INTERACTIVE_BROKERS",
)

_FORBIDDEN_IMPORTS = {"ctypes", "pty", "shutil"}
_FORBIDDEN_CALLS = {"eval", "exec", "__import__", "compile"}


class RuntimeHaltedError(RuntimeError):
    """Raised when attempting to launch or resume a deployment while emergency-halted."""


class StrategyValidationError(ValueError):
    """Raised when a native Python strategy fails syntax or static safety checks."""


def compute_artifact_hash(strategy_code: str, config: dict[str, Any] | None = None) -> str:
    """Deterministic SHA-256 hash binding strategy source code + canonical config."""
    norm_code = (strategy_code or "").replace("\r\n", "\n").strip()
    canonical_cfg = json.dumps(config or {}, sort_keys=True, separators=(",", ":"), default=str)
    h = hashlib.sha256()
    h.update(norm_code.encode("utf-8"))
    h.update(b"\n--\n")
    h.update(canonical_cfg.encode("utf-8"))
    return h.hexdigest()


def validate_strategy_source(strategy_code: str, expected_class: str) -> None:
    """Static AST validation: valid Python syntax, expected class present, no unsafe builtins."""
    try:
        tree = ast.parse(strategy_code)
    except SyntaxError as exc:
        raise StrategyValidationError(f"Syntax error at line {exc.lineno}: {exc.msg}") from exc

    class_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            class_names.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _FORBIDDEN_IMPORTS:
                    raise StrategyValidationError(f"Forbidden import in strategy: {root}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _FORBIDDEN_IMPORTS:
                raise StrategyValidationError(f"Forbidden import in strategy: {root}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _FORBIDDEN_CALLS:
                raise StrategyValidationError(f"Forbidden call in strategy: {node.func.id}()")

    if expected_class and expected_class not in class_names:
        raise StrategyValidationError(
            f"Strategy class '{expected_class}' not found in module (found: {sorted(class_names)})"
        )


def _sign_hmac(secret: str, ts: str, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"), digestmod=hashlib.sha256)
    mac.update(ts.encode("utf-8"))
    mac.update(b".")
    mac.update(body)
    return mac.hexdigest()


class NautilusRuntimeManager:
    """Manages per-deployment NautilusTrader subprocesses and global emergency kill-switch."""

    def __init__(
        self,
        *,
        storage_dir: Path,
        tenant_id: int = 0,
        sidecar_secret: str = "",
        control_plane_url: str = "",
        runner_script: Path | None = None,
        spawn_processes: bool = True,
        fill_callback: Callable[[dict[str, Any]], Awaitable[bool]] | None = None,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.kill_switch_file = self.storage_dir / ".emergency_stop"
        self.state_file = self.storage_dir / "deployments_state.json"
        self.tenant_id = tenant_id
        self.sidecar_secret = sidecar_secret
        self.control_plane_url = control_plane_url.strip().rstrip("/")
        self.runner_script = runner_script or (Path(__file__).resolve().parent / "node_runner.py")
        self.spawn_processes = spawn_processes
        self._fill_callback = fill_callback

        self._deployments: dict[int, dict[str, Any]] = {}
        self._procs: dict[int, asyncio.subprocess.Process] = {}
        self._reader_tasks: dict[int, asyncio.Task[Any]] = {}
        self._halted: bool = self.kill_switch_file.exists()
        self._halt_reason: str | None = (
            self.kill_switch_file.read_text(encoding="utf-8").strip()
            if self.kill_switch_file.exists()
            else None
        )
        self._load_persisted_state()

    @property
    def is_halted(self) -> bool:
        return self._halted or self.kill_switch_file.exists()

    @property
    def halt_reason(self) -> str | None:
        return self._halt_reason

    def _load_persisted_state(self) -> None:
        if not self.state_file.exists():
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, rec in raw.items():
                    dep_id = int(k)
                    if isinstance(rec, dict):
                        # After a sidecar restart, previously running nodes are not live yet.
                        if rec.get("status") == "running":
                            rec["status"] = "stopped"
                            rec["pid"] = None
                        self._deployments[dep_id] = rec
        except Exception as exc:
            logger.warning("Failed to restore persisted deployment state: %s", exc)

    def _persist_state(self) -> None:
        try:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({str(k): v for k, v in self._deployments.items()}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(self.state_file)
        except Exception as exc:
            logger.warning("Failed to persist deployment state: %s", exc)

    def list_deployments(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for dep_id, rec in sorted(self._deployments.items()):
            item = dict(rec)
            proc = self._procs.get(dep_id)
            item["process_alive"] = proc is not None and proc.returncode is None
            item["pid"] = proc.pid if item["process_alive"] else None
            out.append(item)
        return out

    def count_running(self) -> int:
        return sum(1 for d in self._deployments.values() if d.get("status") == "running")

    async def push_fill_to_control_plane(self, fill_payload: dict[str, Any]) -> bool:
        if self._fill_callback is not None:
            return await self._fill_callback(fill_payload)
        if not self.control_plane_url or not self.sidecar_secret:
            return False
        body = json.dumps(fill_payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            "X-AlphaLoop-Tenant-Id": str(self.tenant_id),
            "X-AlphaLoop-Timestamp": ts,
            "X-AlphaLoop-Signature": _sign_hmac(self.sidecar_secret, ts, body),
        }
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8.0)) as session:
                async with session.post(
                    f"{self.control_plane_url}/api/v2/execution/sidecar/fills",
                    data=body,
                    headers=headers,
                ) as resp:
                    return resp.status < 300
        except Exception as exc:
            logger.warning("Failed to push fill to control plane: %s", exc)
            return False

    async def _tail_process_output(self, deployment_id: int, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        try:
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith(EVENT_PREFIX):
                    continue
                try:
                    event = json.loads(line[len(EVENT_PREFIX):].strip())
                except json.JSONDecodeError:
                    continue
                ev_type = str(event.get("type") or "")
                rec = self._deployments.get(deployment_id)
                if ev_type == "heartbeat" and rec is not None:
                    rec["last_heartbeat_at"] = datetime.now(timezone.utc).isoformat()
                    rec["node_state"] = event.get("state") or "running"
                elif ev_type == "fill":
                    fill_payload = dict(event.get("payload") or {})
                    fill_payload.setdefault("deployment_id", deployment_id)
                    fill_payload.setdefault("tenant_id", self.tenant_id)
                    pushed = await self.push_fill_to_control_plane(fill_payload)
                    if rec is not None:
                        rec["fills_emitted"] = int(rec.get("fills_emitted") or 0) + 1
                        if pushed:
                            rec["fills_synced"] = int(rec.get("fills_synced") or 0) + 1
                        rec["last_fill_at"] = datetime.now(timezone.utc).isoformat()
                elif ev_type == "error" and rec is not None:
                    rec["last_error"] = str(event.get("message") or "")[:300]
            rc = await proc.wait()
            rec = self._deployments.get(deployment_id)
            if rec is not None and rec.get("status") == "running":
                rec["status"] = "stopped" if rc == 0 else "error"
                rec["exit_code"] = rc
                rec["pid"] = None
                rec["updated_at"] = datetime.now(timezone.utc).isoformat()
                self._persist_state()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Telemetry reader failed for dep=%s: %s", deployment_id, exc)

    async def _stop_process(self, deployment_id: int, timeout_s: float = 4.0) -> None:
        proc = self._procs.pop(deployment_id, None)
        task = self._reader_tasks.pop(deployment_id, None)
        if proc is not None and proc.returncode is None:
            try:
                proc.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=timeout_s)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.wait()
                except ProcessLookupError:
                    pass
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _launch_process(self, deployment_id: int, rec: dict[str, Any]) -> None:
        if not self.spawn_processes:
            rec["pid"] = None
            rec["node_state"] = "managed_dry"
            return

        cfg_path = self.storage_dir / f"dep_{deployment_id}_config.json"
        cfg_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")

        env = os.environ.copy()
        env["NAUTILUS_KILL_SWITCH_FILE"] = str(self.kill_switch_file)
        env["NAUTILUS_DEPLOYMENT_ID"] = str(deployment_id)
        env["NAUTILUS_TENANT_ID"] = str(self.tenant_id)

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(self.runner_script),
            "--mode",
            "live",
            "--config",
            str(cfg_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        self._procs[deployment_id] = proc
        rec["pid"] = proc.pid
        rec["node_state"] = "starting"
        self._reader_tasks[deployment_id] = asyncio.create_task(
            self._tail_process_output(deployment_id, proc)
        )

    async def deploy(
        self,
        *,
        deployment_id: int,
        name: str,
        broker_provider: str,
        execution_mode: str,
        strategy_filename: str,
        strategy_class: str,
        strategy_code: str,
        config: dict[str, Any],
        strategy_source: str = "nautilus_native",
    ) -> dict[str, Any]:
        if self.is_halted:
            raise RuntimeHaltedError(
                f"Sidecar is emergency-halted ({self._halt_reason or 'emergency_stop'}); resume explicitly before deploying"
            )

        safe_name = Path(strategy_filename).name
        if not safe_name.endswith(".py"):
            raise StrategyValidationError("Strategy filename must end with .py")

        validate_strategy_source(strategy_code, strategy_class)
        target_path = self.storage_dir / f"dep_{deployment_id}_{safe_name}"
        target_path.write_text(strategy_code, encoding="utf-8")

        check = subprocess.run(
            [sys.executable, "-m", "py_compile", str(target_path)],
            capture_output=True,
            text=True,
        )
        if check.returncode != 0:
            raise StrategyValidationError(f"Strategy syntax error: {check.stderr[:200]}")

        await self._stop_process(deployment_id)

        now = datetime.now(timezone.utc).isoformat()
        artifact_hash = compute_artifact_hash(strategy_code, config)
        rec: dict[str, Any] = {
            "deployment_id": deployment_id,
            "name": name,
            "strategy_source": strategy_source,
            "strategy_class": strategy_class,
            "strategy_path": str(target_path),
            "artifact_hash": artifact_hash,
            "broker_provider": broker_provider,
            "execution_mode": execution_mode,
            "config": config,
            "status": "running",
            "fills_emitted": 0,
            "fills_synced": 0,
            "last_error": None,
            "updated_at": now,
        }
        self._deployments[deployment_id] = rec
        await self._launch_process(deployment_id, rec)
        self._persist_state()
        logger.info(
            "Deployed Nautilus strategy dep=%s class=%s hash=%s pid=%s",
            deployment_id,
            strategy_class,
            artifact_hash[:12],
            rec.get("pid"),
        )
        return dict(rec)

    async def control(self, deployment_id: int, action: str) -> dict[str, Any]:
        rec = self._deployments.get(deployment_id)
        if rec is None:
            raise KeyError(f"Deployment {deployment_id} not found")
        if action not in ("pause", "resume", "stop"):
            raise ValueError(f"Unsupported action: {action}")

        if action in ("pause", "stop"):
            await self._stop_process(deployment_id)
            rec["status"] = "paused" if action == "pause" else "stopped"
            rec["pid"] = None
            rec["node_state"] = rec["status"]
        elif action == "resume":
            if self.is_halted:
                raise RuntimeHaltedError("Sidecar is emergency-halted; call /v1/emergency/resume first")
            rec["status"] = "running"
            rec["last_error"] = None
            await self._launch_process(deployment_id, rec)

        rec["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._persist_state()
        return dict(rec)

    async def emergency_stop(self, reason: str = "emergency_stop") -> dict[str, Any]:
        """Engage persistent kill-switch sentinel and terminate all running TradingNodes."""
        self._halted = True
        self._halt_reason = reason or "emergency_stop"
        self.kill_switch_file.write_text(
            f"{self._halt_reason}\n{datetime.now(timezone.utc).isoformat()}\n",
            encoding="utf-8",
        )

        stopped_ids: list[int] = []
        now = datetime.now(timezone.utc).isoformat()
        for dep_id in list(self._deployments.keys()):
            rec = self._deployments[dep_id]
            was_running = rec.get("status") == "running" or dep_id in self._procs
            await self._stop_process(dep_id, timeout_s=3.0)
            if was_running:
                rec["status"] = "stopped"
                rec["pid"] = None
                rec["node_state"] = "emergency_stopped"
                rec["last_error"] = f"emergency_stop:{self._halt_reason}"
                rec["updated_at"] = now
                stopped_ids.append(dep_id)

        self._persist_state()
        logger.warning("Nautilus Sidecar EMERGENCY STOP engaged: reason=%s stopped=%s", self._halt_reason, stopped_ids)
        return {
            "ok": True,
            "halted": True,
            "reason": self._halt_reason,
            "stopped_deployment_ids": stopped_ids,
            "stopped_count": len(stopped_ids),
            "ts": now,
        }

    async def emergency_resume(self, reason: str = "manual_resume") -> dict[str, Any]:
        """Clear persistent kill-switch sentinel (does not auto-restart stopped nodes)."""
        self._halted = False
        self._halt_reason = None
        if self.kill_switch_file.exists():
            self.kill_switch_file.unlink()
        now = datetime.now(timezone.utc).isoformat()
        logger.info("Nautilus Sidecar emergency halt cleared: reason=%s", reason)
        return {"ok": True, "halted": False, "reason": reason, "ts": now}

    async def run_backtest(
        self,
        *,
        strategy_filename: str,
        strategy_class: str,
        strategy_code: str,
        config: dict[str, Any],
        cost_multipliers: list[float] | None = None,
        timeout_s: float = 120.0,
    ) -> dict[str, Any]:
        """Execute a Nautilus BacktestNode job in an isolated subprocess."""
        safe_name = Path(strategy_filename).name
        if not safe_name.endswith(".py"):
            raise StrategyValidationError("Strategy filename must end with .py")
        validate_strategy_source(strategy_code, strategy_class)

        artifact_hash = compute_artifact_hash(strategy_code, config)
        job_dir = self.storage_dir / "backtests" / artifact_hash[:16]
        job_dir.mkdir(parents=True, exist_ok=True)
        strat_path = job_dir / safe_name
        strat_path.write_text(strategy_code, encoding="utf-8")
        req_path = job_dir / "backtest_request.json"
        req_path.write_text(
            json.dumps(
                {
                    "strategy_path": str(strat_path),
                    "strategy_class": strategy_class,
                    "artifact_hash": artifact_hash,
                    "config": config,
                    "cost_multipliers": cost_multipliers or [1.0, 2.0, 3.0],
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(self.runner_script),
            "--mode",
            "backtest",
            "--config",
            str(req_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"Nautilus backtest timed out after {timeout_s}s")

        if proc.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip() or stdout.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Backtest process exited {proc.returncode}: {err_msg[:300]}")

        raw_out = stdout.decode("utf-8", errors="replace").strip()
        for line in reversed(raw_out.splitlines()):
            if line.startswith(EVENT_PREFIX):
                return json.loads(line[len(EVENT_PREFIX):].strip())
        return json.loads(raw_out)
