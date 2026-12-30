"""Antigravity CLI (`agy`) runtime adapter — wraps Google Antigravity CLI with per-tenant isolation.

Detects the `agy` executable via `antigravity_auth_service.find_agy_binary()`, checks
per-tenant authentication via `agy login --status` inside the tenant's isolated `0700`
HOME (hydrating encrypted credentials from PostgreSQL if needed), and executes `agy`
strictly within that isolated tenant environment.
"""
from __future__ import annotations

import json
import logging
import subprocess
import time

from app.services.agent_runtime.base import AgentRunResult, AgentTaskSpec
from app.services.antigravity_auth_service import (
    build_tenant_cli_env,
    check_agy_login_status,
    find_agy_binary,
)

logger = logging.getLogger(__name__)

_AGY_MODE_MAP = {
    "readonly": "plan",
    "approval": "accept-edits",
    "auto": "auto",
}


class AntigravityCliRuntime:
    name = "antigravity"

    def available(self, tenant_id: int | None = None, db: object | None = None) -> tuple[bool, str | None]:
        return check_agy_login_status(tenant_id=tenant_id, db=db)  # type: ignore[arg-type]

    def run(self, spec: AgentTaskSpec) -> AgentRunResult:
        ok, reason = self.available(tenant_id=spec.tenant_id)
        if not ok:
            return AgentRunResult(ok=False, runtime=self.name, error=reason)

        started = time.monotonic()
        binary = find_agy_binary() or "agy"
        prompt = spec.prompt
        if spec.system_prompt:
            prompt = f"{spec.system_prompt}\n\n---\n\n{spec.prompt}"

        mode_flag = _AGY_MODE_MAP.get(spec.permission_mode, "plan")
        cmd = [
            binary,
            "--print",
            "--output-format",
            "json",
            "--print-timeout",
            "45s",
            "--mode",
            mode_flag,
        ]
        if spec.model:
            cmd.extend(["--model", spec.model])
        if spec.mcp_servers:
            cmd.extend(["--settings", json.dumps({"mcpServers": spec.mcp_servers})])
        cmd.append(prompt)

        try:
            proc = subprocess.run(
                cmd,
                cwd=spec.cwd or None,
                env=build_tenant_cli_env(spec.tenant_id),
                capture_output=True,
                text=True,
                timeout=50,
                check=False,
            )
            elapsed = int((time.monotonic() - started) * 1000)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                return AgentRunResult(
                    ok=False,
                    runtime=self.name,
                    duration_ms=elapsed,
                    error=err[:400],
                )

            raw_out = (proc.stdout or "").strip()
            final_text = raw_out
            thinking: str | None = None
            tool_uses: list[str] = []
            num_turns = 1

            if raw_out.startswith("{"):
                try:
                    parsed = json.loads(raw_out)
                    if isinstance(parsed, dict):
                        final_text = str(
                            parsed.get("result")
                            or parsed.get("text")
                            or parsed.get("content")
                            or parsed.get("output")
                            or raw_out
                        )
                        if parsed.get("thinking"):
                            thinking = str(parsed["thinking"])
                        if isinstance(parsed.get("tool_uses"), list):
                            tool_uses = [str(t) for t in parsed["tool_uses"]]
                        if isinstance(parsed.get("num_turns"), int):
                            num_turns = parsed["num_turns"]
                except ValueError:
                    pass

            return AgentRunResult(
                ok=True,
                runtime=self.name,
                final_text=final_text,
                thinking=thinking,
                tool_uses=tool_uses,
                num_turns=num_turns,
                duration_ms=elapsed,
            )
        except Exception as exc:
            logger.warning("antigravity cli runtime failed: %s", exc)
            return AgentRunResult(
                ok=False,
                runtime=self.name,
                duration_ms=int((time.monotonic() - started) * 1000),
                error=f"{type(exc).__name__}: {exc}",
            )
