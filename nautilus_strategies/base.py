"""Shared telemetry & kill-switch mixin for AlphaLoop native NautilusTrader strategies."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

EVENT_PREFIX = "ALPHALOOP_EVENT:"


def emit_alphaloop_event(event_type: str, **fields: Any) -> None:
    """Emit structured telemetry line picked up by ``sidecar/nautilus/runtime_manager.py``."""
    payload = {"type": event_type, **fields}
    print(f"{EVENT_PREFIX}{json.dumps(payload, separators=(',', ':'), ensure_ascii=False)}", flush=True)


def kill_switch_engaged() -> bool:
    """Check persistent local kill-switch sentinel written by ``POST /v1/emergency/stop``."""
    path = os.getenv("NAUTILUS_KILL_SWITCH_FILE", "").strip()
    return bool(path and Path(path).exists())
