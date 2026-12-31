"""Per-Tenant Headless Antigravity CLI (`agy`) Auth & Encrypted Persistence Service.

Designed specifically for remote headless servers (Docker / K8s) + multi-tenant SaaS:
1. Headless OAuth 2.0 + PKCE via `agy login --no-browser` (no server browser or SSH tunnel).
2. Strict per-tenant filesystem isolation (`HOME` / `XDG_*` under `0700` per-tenant directory).
3. Encrypted PostgreSQL persistence via `ProviderConfig` (`category="agent_cli"`,
   `provider_name="antigravity"`) using AlphaLoop's per-tenant HKDF Fernet codec
   (`ProviderSecretCodec`) so container restarts or K8s rescheduling preserve login state.
4. Process lifecycle safety: max 1 active login session per tenant, 5-min TTL auto-reap,
   and strict `(tenant_id, user_id)` session ownership validation.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.models.provider_config import ProviderConfig
from app.services.providers.crypto import ProviderSecretCodec
from app.services.tenant_audit import record_tenant_audit

logger = logging.getLogger(__name__)

_LOGIN_TTL_SECONDS = 300.0
_MAX_FILE_BYTES = 256 * 1024
_MAX_TOTAL_BYTES = 2 * 1024 * 1024
_PROVIDER_CATEGORY = "agent_cli"
_PROVIDER_NAME = "antigravity"
_URL_RE = re.compile(r"https://[^\s\"'<>]+")
_CRED_SUBDIRS = (".gemini", ".config", ".local/share")
_SKIP_DIR_NAMES = {"cache", "caches", "logs", "log", "tmp", "temp", "__pycache__"}


def find_agy_binary() -> str | None:
    """Locate `agy` executable via env override, PATH, or `~/.local/bin/agy`."""
    override = (os.environ.get("ALPHALOOP_AGY_BIN") or "").strip()
    if override and os.path.isfile(override) and os.access(override, os.X_OK):
        return override
    found = shutil.which("agy")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "agy"
    if candidate.is_file() and os.access(str(candidate), os.X_OK):
        return str(candidate)
    return None


def _cli_home_root() -> Path:
    candidates: list[Path] = []
    override = (os.environ.get("ALPHALOOP_CLI_HOME_ROOT") or "").strip()
    if override:
        candidates.append(Path(override))
    candidates.append(Path(settings.tenant_data_root) / "cli-homes")

    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            test_file = cand / ".write_probe"
            test_file.touch(exist_ok=True)
            test_file.unlink(missing_ok=True)
            return cand
        except OSError:
            continue

    fallback = Path(tempfile.gettempdir()) / "alphaloop-cli-homes"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def tenant_cli_home(tenant_id: int | None) -> Path:
    """Return (and ensure `0700`) isolated HOME directory for a tenant."""
    slug = f"tenant_{int(tenant_id)}" if tenant_id is not None else "tenant_default"
    path = _cli_home_root() / slug
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    for sub in (".config", ".local/share", ".cache"):
        p = path / sub
        p.mkdir(parents=True, exist_ok=True)
    return path


def build_tenant_cli_env(tenant_id: int | None) -> dict[str, str]:
    """Build isolated subprocess environment variables for a tenant's `agy` process."""
    home = tenant_cli_home(tenant_id)
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["XDG_DATA_HOME"] = str(home / ".local" / "share")
    env["XDG_CACHE_HOME"] = str(home / ".cache")
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    return env


def _snapshot_tenant_home(home: Path) -> dict[str, str]:
    """Collect small credential/config files inside the tenant's isolated HOME as base64."""
    files: dict[str, str] = {}
    total = 0
    for rel_root in _CRED_SUBDIRS:
        base = home / rel_root
        if not base.is_dir():
            continue
        for root, dirs, filenames in os.walk(base):
            dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIR_NAMES]
            for fname in filenames:
                fpath = Path(root) / fname
                try:
                    if fpath.is_symlink() or not fpath.is_file():
                        continue
                    size = fpath.stat().st_size
                    if size == 0 or size > _MAX_FILE_BYTES:
                        continue
                    if total + size > _MAX_TOTAL_BYTES:
                        break
                    rel = fpath.relative_to(home).as_posix()
                    files[rel] = base64.b64encode(fpath.read_bytes()).decode("ascii")
                    total += size
                except OSError:
                    continue
    return files


def _restore_snapshot_to_home(home: Path, files: dict[str, Any]) -> int:
    """Safely hydrate decrypted credential files into the tenant's `0700` HOME."""
    written = 0
    resolved_home = home.resolve()
    for rel, b64_data in files.items():
        if not isinstance(rel, str) or not isinstance(b64_data, str):
            continue
        if rel.startswith("/") or ".." in Path(rel).parts:
            continue
        target = (home / rel).resolve()
        try:
            target.relative_to(resolved_home)
        except ValueError:
            continue
        try:
            raw = base64.b64decode(b64_data.encode("ascii"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            os.chmod(target, 0o600)
            written += 1
        except Exception as exc:
            logger.debug("skipping invalid credential file %s: %s", rel, exc)
    return written


def _find_provider_row(db: Session, tenant_id: int | None) -> ProviderConfig | None:
    q = db.query(ProviderConfig).filter(
        ProviderConfig.category == _PROVIDER_CATEGORY,
        ProviderConfig.provider_name == _PROVIDER_NAME,
    )
    if tenant_id is None:
        q = q.filter(ProviderConfig.tenant_id.is_(None))
    else:
        q = q.filter(ProviderConfig.tenant_id == tenant_id)
    return q.first()


def hydrate_tenant_credentials(db: Session | None, tenant_id: int | None) -> bool:
    """Ensure local tenant HOME has credentials hydrated from encrypted PostgreSQL row."""
    if db is None:
        return False
    home = tenant_cli_home(tenant_id)
    existing = _snapshot_tenant_home(home)
    if existing:
        return True
    row = _find_provider_row(db, tenant_id)
    if row is None or not row.credentials_ct:
        return False
    try:
        payload = ProviderSecretCodec().decrypt_dict(row.credentials_ct, tenant_id=tenant_id)
    except Exception as exc:
        logger.warning("failed decrypting antigravity cli credentials for tenant=%s: %s", tenant_id, exc)
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        return False
    restored = _restore_snapshot_to_home(home, payload["files"])
    return restored > 0


def _persist_tenant_credentials(
    db: Session | None,
    tenant_id: int | None,
    actor_user_id: int | None,
) -> tuple[bool, str | None]:
    """Encrypt tenant's isolated `agy` credential files into `provider_configs`."""
    if db is None:
        return False, None
    home = tenant_cli_home(tenant_id)
    files = _snapshot_tenant_home(home)
    if not files:
        return False, "未在隔离目录检测到凭证文件（若使用本机系统钥匙串，则仅本机生效）"

    codec = ProviderSecretCodec()
    try:
        ct = codec.encrypt_dict({"version": 1, "files": files}, tenant_id=tenant_id)
    except RuntimeError:
        return (
            False,
            "ALPHALOOP_ENCRYPTION_KEY 未配置，凭证仅保存在当前服务器隔离目录（生产环境请配置加密密钥以跨重启持久化）",
        )

    now = datetime.now(timezone.utc)
    row = _find_provider_row(db, tenant_id)
    if row is None:
        row = ProviderConfig(
            tenant_id=tenant_id,
            category=_PROVIDER_CATEGORY,
            provider_name=_PROVIDER_NAME,
            instance_name=None,
            config={"file_count": len(files)},
            credentials_ct=ct,
            credentials_fields=["oauth_bundle"],
            enabled=True,
            is_active=True,
            status="healthy",
            credential_status="configured",
            last_sync_at=now,
            last_error=None,
        )
        db.add(row)
    else:
        row.config = {"file_count": len(files)}
        row.credentials_ct = ct
        row.credentials_fields = ["oauth_bundle"]
        row.enabled = True
        row.is_active = True
        row.status = "healthy"
        row.credential_status = "configured"
        row.last_sync_at = now
        row.last_error = None

    if tenant_id is not None:
        try:
            record_tenant_audit(
                db,
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="copilot.antigravity_cli_login",
                detail={"persisted_files": len(files)},
            )
        except Exception:
            pass
    db.commit()
    return True, None


@dataclass
class _LoginSession:
    session_id: str
    tenant_id: int | None
    actor_user_id: int | None
    proc: subprocess.Popen[str]
    created_ts: float
    auth_url: str | None = None
    output_lines: list[str] = field(default_factory=list)
    url_event: threading.Event = field(default_factory=threading.Event)
    done_event: threading.Event = field(default_factory=threading.Event)

    def kill(self) -> None:
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        except Exception:
            pass


_SESSIONS_LOCK = threading.Lock()
_LOGIN_SESSIONS: dict[str, _LoginSession] = {}


def clear_login_sessions() -> None:
    """Terminate and clear all in-flight CLI login sessions (used by tests & shutdown)."""
    with _SESSIONS_LOCK:
        for sess in list(_LOGIN_SESSIONS.values()):
            sess.kill()
        _LOGIN_SESSIONS.clear()


def _prune_expired_sessions_locked(now: float) -> None:
    expired = [
        sid
        for sid, s in _LOGIN_SESSIONS.items()
        if now - s.created_ts > _LOGIN_TTL_SECONDS
    ]
    for sid in expired:
        sess = _LOGIN_SESSIONS.pop(sid, None)
        if sess is not None:
            sess.kill()


def _reader_loop(sess: _LoginSession) -> None:
    try:
        assert sess.proc.stdout is not None
        for line in sess.proc.stdout:
            clean = line.strip()
            if clean:
                sess.output_lines.append(clean)
                if sess.auth_url is None:
                    m = _URL_RE.search(clean)
                    if m:
                        sess.auth_url = m.group(0)
                        sess.url_event.set()
    except Exception as exc:
        logger.debug("agy login reader exited: %s", exc)
    finally:
        sess.url_event.set()
        sess.done_event.set()


_AGY_STATUS_CACHE: dict[int | None, tuple[float, bool, str | None]] = {}
_AGY_STATUS_TTL_S: float = 120.0


def invalidate_agy_status_cache(tenant_id: int | None = None) -> None:
    if tenant_id is None:
        _AGY_STATUS_CACHE.clear()
    else:
        _AGY_STATUS_CACHE.pop(tenant_id, None)


def _has_local_agy_creds(home: Path) -> bool:
    """Cheap O(1) check for any non-empty file inside tenant's isolated credential subdirs."""
    for rel_root in _CRED_SUBDIRS:
        base = home / rel_root
        if not base.is_dir():
            continue
        for root, dirs, filenames in os.walk(base):
            dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIR_NAMES]
            for fname in filenames:
                fpath = Path(root) / fname
                try:
                    if not fpath.is_symlink() and fpath.is_file() and fpath.stat().st_size > 0:
                        return True
                except OSError:
                    continue
    return False


def check_agy_login_status(tenant_id: int | None, db: Session | None = None) -> tuple[bool, str | None]:
    """Run `agy login --status` inside the tenant's isolated HOME (fast-path + 120s cache)."""
    binary = find_agy_binary()
    if not binary:
        return False, "Antigravity CLI (agy) 未安装"

    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    now_m = time.monotonic()
    if not in_pytest:
        cached = _AGY_STATUS_CACHE.get(tenant_id)
        if cached and (now_m - cached[0]) < _AGY_STATUS_TTL_S:
            return cached[1], cached[2]

    hydrate_tenant_credentials(db, tenant_id)
    home = tenant_cli_home(tenant_id)
    # Fast-path: if tenant has zero credential files in their isolated HOME (never logged in),
    # skip spawning a slow subprocess that would block the server!
    if not _has_local_agy_creds(home):
        res = (False, "Antigravity CLI 尚未登录授权")
        if not in_pytest:
            _AGY_STATUS_CACHE[tenant_id] = (now_m, res[0], res[1])
        return res

    env = build_tenant_cli_env(tenant_id)
    try:
        proc = subprocess.run(
            [binary, "login", "--status"],
            env=env,
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        if proc.returncode == 0:
            res = (True, None)
        else:
            detail = (proc.stderr or proc.stdout or "").strip()
            res = (False, detail[:180] if detail else "Antigravity CLI 尚未登录授权")
        if not in_pytest:
            _AGY_STATUS_CACHE[tenant_id] = (now_m, res[0], res[1])
        return res
    except Exception as exc:
        res = (False, f"检测 Antigravity 登录状态失败: {type(exc).__name__}")
        if not in_pytest:
            _AGY_STATUS_CACHE[tenant_id] = (now_m, res[0], res[1])
        return res


class AntigravityAuthService:
    """Manages per-tenant headless OAuth login/status/logout for Antigravity CLI (`agy`)."""

    def get_status(self, db: Session | None, tenant_id: int | None) -> dict[str, Any]:
        binary = find_agy_binary()
        installed = binary is not None
        persisted_in_db = False
        last_sync_at: str | None = None
        if db is not None:
            row = _find_provider_row(db, tenant_id)
            if row is not None and row.credentials_ct:
                persisted_in_db = True
                if row.last_sync_at is not None:
                    last_sync_at = row.last_sync_at.isoformat()

        authenticated = False
        reason: str | None = "Antigravity CLI (agy) 未安装" if not installed else None
        if installed:
            authenticated, reason = check_agy_login_status(tenant_id, db=db)

        now = time.time()
        active_session = None
        with _SESSIONS_LOCK:
            _prune_expired_sessions_locked(now)
            for s in _LOGIN_SESSIONS.values():
                if s.tenant_id == tenant_id and s.proc.poll() is None and s.auth_url:
                    remaining = max(0, int(_LOGIN_TTL_SECONDS - (now - s.created_ts)))
                    active_session = {
                        "session_id": s.session_id,
                        "auth_url": s.auth_url,
                        "expires_in": remaining,
                    }
                    break

        return {
            "installed": installed,
            "authenticated": authenticated,
            "available": installed and authenticated,
            "persisted_in_db": persisted_in_db,
            "last_synced_at": last_sync_at,
            "reason": reason,
            "active_session": active_session,
            "isolation_mode": "per_tenant",
        }

    def start_login(
        self,
        db: Session | None,
        tenant_id: int | None,
        actor_user_id: int | None,
    ) -> dict[str, Any]:
        binary = find_agy_binary()
        if not binary:
            raise RuntimeError("服务器未安装 Antigravity CLI (agy)，请先在镜像中安装 agy 二进制")

        now = time.time()
        with _SESSIONS_LOCK:
            _prune_expired_sessions_locked(now)
            # Cancel any previous in-flight session for this tenant (max 1 per tenant)
            for sid, old in list(_LOGIN_SESSIONS.items()):
                if old.tenant_id == tenant_id:
                    old.kill()
                    _LOGIN_SESSIONS.pop(sid, None)

        env = build_tenant_cli_env(tenant_id)
        proc = subprocess.Popen(
            [binary, "login", "--no-browser"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        sid = f"agy_auth_{uuid.uuid4().hex[:14]}"
        sess = _LoginSession(
            session_id=sid,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            proc=proc,
            created_ts=time.time(),
        )
        t = threading.Thread(target=_reader_loop, args=(sess,), daemon=True)
        t.start()

        # Wait up to 8s for `agy login --no-browser` to emit the OAuth URL
        sess.url_event.wait(timeout=8.0)

        if not sess.auth_url:
            sess.kill()
            msg = " ".join(sess.output_lines[-3:]) or "未能获取到 Google OAuth 授权链接"
            raise RuntimeError(msg[:300])

        with _SESSIONS_LOCK:
            _LOGIN_SESSIONS[sid] = sess

        return {
            "session_id": sid,
            "auth_url": sess.auth_url,
            "expires_in": int(_LOGIN_TTL_SECONDS),
            "instructions": "请在新窗口打开授权链接完成 Google 登录，然后将回调页面显示的授权码（或完整回调 URL）粘贴到下方提交。",
        }

    def submit_code(
        self,
        *,
        session_id: str,
        code: str,
        db: Session | None,
        tenant_id: int | None,
        actor_user_id: int | None,
    ) -> dict[str, Any]:
        clean_code = code.strip()
        if not clean_code:
            raise ValueError("授权码不能为空")

        now = time.time()
        with _SESSIONS_LOCK:
            _prune_expired_sessions_locked(now)
            sess = _LOGIN_SESSIONS.get(session_id)
            if sess is None or sess.tenant_id != tenant_id:
                raise LookupError("登录会话不存在或已过期，请重新点击获取授权链接")
            if sess.actor_user_id is not None and actor_user_id is not None and sess.actor_user_id != actor_user_id:
                raise PermissionError("无权提交其他用户的登录授权会话")
            _LOGIN_SESSIONS.pop(session_id, None)

        try:
            if sess.proc.poll() is not None:
                raise RuntimeError("授权会话进程已提前结束，请重新发起登录")
            assert sess.proc.stdin is not None
            sess.proc.stdin.write(clean_code + "\n")
            sess.proc.stdin.flush()
            sess.proc.stdin.close()
            rc = sess.proc.wait(timeout=20)
            sess.done_event.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            sess.kill()
            raise RuntimeError("等待 Google OAuth Token 交换超时，请重试")
        except Exception:
            sess.kill()
            raise

        if rc != 0:
            err_tail = " | ".join(sess.output_lines[-4:]) or f"exit code {rc}"
            raise RuntimeError(f"授权码校验失败：{err_tail[:260]}")

        invalidate_agy_status_cache(tenant_id)
        authed, reason = check_agy_login_status(tenant_id, db=None)
        if not authed:
            raise RuntimeError(reason or "登录状态校验未通过，请重试")

        persisted, warn = _persist_tenant_credentials(db, tenant_id, actor_user_id)
        return {
            "ok": True,
            "authenticated": True,
            "persisted_in_db": persisted,
            "warning": warn,
        }

    def cancel_login(self, *, session_id: str | None, tenant_id: int | None) -> bool:
        cancelled = False
        with _SESSIONS_LOCK:
            for sid, sess in list(_LOGIN_SESSIONS.items()):
                if sess.tenant_id != tenant_id:
                    continue
                if session_id is None or sid == session_id:
                    sess.kill()
                    _LOGIN_SESSIONS.pop(sid, None)
                    cancelled = True
        return cancelled

    def logout(
        self,
        db: Session | None,
        tenant_id: int | None,
        actor_user_id: int | None,
    ) -> dict[str, Any]:
        self.cancel_login(session_id=None, tenant_id=tenant_id)
        binary = find_agy_binary()
        home = tenant_cli_home(tenant_id)
        if binary:
            try:
                subprocess.run(
                    [binary, "logout"],
                    env=build_tenant_cli_env(tenant_id),
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
            except Exception as exc:
                logger.debug("agy logout command ignored: %s", exc)

        # Wipe isolated per-tenant directory cleanly
        shutil.rmtree(home, ignore_errors=True)
        invalidate_agy_status_cache(tenant_id)

        if db is not None:
            row = _find_provider_row(db, tenant_id)
            if row is not None:
                row.credentials_ct = None
                row.credentials_fields = []
                row.credential_status = "missing"
                row.status = "unknown"
                row.is_active = False
            if tenant_id is not None:
                try:
                    record_tenant_audit(
                        db,
                        tenant_id=tenant_id,
                        actor_user_id=actor_user_id,
                        action="copilot.antigravity_cli_logout",
                        detail={},
                    )
                except Exception:
                    pass
            db.commit()

        return {"ok": True, "authenticated": False, "persisted_in_db": False}
