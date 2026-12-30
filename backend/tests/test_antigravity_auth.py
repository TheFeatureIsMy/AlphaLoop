"""Tests for Per-Tenant Headless Antigravity CLI (`agy`) OAuth & Encrypted DB Persistence."""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app.models.provider_config import ProviderConfig
from app.services.antigravity_auth_service import (
    AntigravityAuthService,
    clear_login_sessions,
    tenant_cli_home,
)


FAKE_AGY_SCRIPT = """#!/usr/bin/env python3
import os, sys, json
from pathlib import Path

home = Path(os.environ["HOME"])
cred_file = home / ".gemini" / "antigravity-cli" / "oauth_token.json"

args = sys.argv[1:]
if args == ["login", "--status"]:
    if cred_file.is_file():
        print("Signed in as test@example.com")
        sys.exit(0)
    print("Not signed in", file=sys.stderr)
    sys.exit(1)

if args == ["login", "--no-browser"]:
    print("Open this URL in a browser to sign in with Google:", flush=True)
    print("", flush=True)
    print("  https://accounts.google.com/o/oauth2/auth?client_id=test&state=xyz123", flush=True)
    print("", flush=True)
    print("Paste the authorization code (or full callback URL) and press Enter:", flush=True)
    code = sys.stdin.readline().strip()
    if "VALID_CODE" not in code:
        print("Error: invalid authorization code", file=sys.stderr, flush=True)
        sys.exit(1)
    cred_file.parent.mkdir(parents=True, exist_ok=True)
    cred_file.write_text(json.dumps({"access_token": "tok_" + code, "home": str(home)}))
    print("Successfully signed in!", flush=True)
    sys.exit(0)

if args == ["logout"]:
    if cred_file.exists():
        cred_file.unlink()
    print("Signed out")
    sys.exit(0)

sys.exit(2)
"""


@pytest.fixture()
def isolated_agy_env(tmp_path: Path, monkeypatch):
    fake_bin = tmp_path / "fake-agy"
    fake_bin.write_text(FAKE_AGY_SCRIPT, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

    cli_root = tmp_path / "cli-homes"
    cli_root.mkdir(parents=True, exist_ok=True)

    fernet_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("ALPHALOOP_AGY_BIN", str(fake_bin))
    monkeypatch.setenv("ALPHALOOP_CLI_HOME_ROOT", str(cli_root))
    monkeypatch.setenv("ALPHALOOP_ENCRYPTION_KEY", fernet_key)

    clear_login_sessions()
    yield {"fake_bin": fake_bin, "cli_root": cli_root}
    clear_login_sessions()


def test_headless_oauth_flow_persists_encrypted_and_hydrates_after_disk_wipe(client, session, isolated_agy_env):
    # 1) Initial status: installed but not authenticated
    st0 = client.get("/api/copilot/cli/antigravity/status")
    assert st0.status_code == 200
    b0 = st0.json()
    assert b0["installed"] is True
    assert b0["authenticated"] is False
    assert b0["persisted_in_db"] is False

    # 2) Start headless OAuth -> returns Google OAuth URL
    start = client.post("/api/copilot/cli/antigravity/login/start")
    assert start.status_code == 200
    sdata = start.json()
    assert sdata["session_id"].startswith("agy_auth_")
    assert sdata["auth_url"].startswith("https://accounts.google.com/o/oauth2/auth?")

    # 3) Submit authorization code -> exchanges token & persists encrypted row in DB
    sub = client.post(
        "/api/copilot/cli/antigravity/login/submit",
        json={"session_id": sdata["session_id"], "code": "https://antigravity.google/oauth-callback?code=VALID_CODE_42"},
    )
    assert sub.status_code == 200
    sub_data = sub.json()
    assert sub_data["ok"] is True
    assert sub_data["authenticated"] is True
    assert sub_data["persisted_in_db"] is True

    # Verify ciphertext is stored in provider_configs and is NOT plaintext
    row = (
        session.query(ProviderConfig)
        .filter(ProviderConfig.category == "agent_cli", ProviderConfig.provider_name == "antigravity")
        .first()
    )
    assert row is not None
    assert row.credentials_ct is not None
    assert "VALID_CODE_42" not in row.credentials_ct

    # 4) Simulate remote container restart: wipe local isolated HOME completely
    home_dir = tenant_cli_home(None)
    shutil.rmtree(home_dir)
    assert not home_dir.exists()

    # Next status check automatically hydrates encrypted bundle from DB!
    st1 = client.get("/api/copilot/cli/antigravity/status")
    assert st1.status_code == 200
    b1 = st1.json()
    assert b1["authenticated"] is True
    assert b1["persisted_in_db"] is True

    # 5) Logout clears both local directory and DB ciphertext
    out = client.post("/api/copilot/cli/antigravity/logout")
    assert out.status_code == 200
    assert out.json()["authenticated"] is False

    st2 = client.get("/api/copilot/cli/antigravity/status")
    assert st2.status_code == 200
    assert st2.json()["authenticated"] is False
    assert st2.json()["persisted_in_db"] is False


def test_per_tenant_isolation_and_cross_tenant_session_hijack_blocked(session, isolated_agy_env):
    svc = AntigravityAuthService()

    # Tenant 1 starts login
    s1 = svc.start_login(session, tenant_id=101, actor_user_id=1)

    # Tenant 2 CANNOT submit code for Tenant 1's session_id
    with pytest.raises(LookupError):
        svc.submit_code(
            session_id=s1["session_id"],
            code="VALID_CODE_HIJACK",
            db=session,
            tenant_id=202,
            actor_user_id=2,
        )

    # Tenant 1 completes login cleanly
    res1 = svc.submit_code(
        session_id=s1["session_id"],
        code="VALID_CODE_T1",
        db=session,
        tenant_id=101,
        actor_user_id=1,
    )
    assert res1["authenticated"] is True
    assert res1["persisted_in_db"] is True

    # Tenant 1 is authenticated; Tenant 2 remains strictly unauthenticated
    assert svc.get_status(session, tenant_id=101)["authenticated"] is True
    assert svc.get_status(session, tenant_id=202)["authenticated"] is False


def test_cancel_login_cleans_up_session(client, isolated_agy_env):
    start = client.post("/api/copilot/cli/antigravity/login/start")
    assert start.status_code == 200
    sid = start.json()["session_id"]

    cancel = client.post("/api/copilot/cli/antigravity/login/cancel", json={"session_id": sid})
    assert cancel.status_code == 200
    assert cancel.json()["cancelled"] is True

    # Submitting after cancel returns 404
    sub = client.post(
        "/api/copilot/cli/antigravity/login/submit",
        json={"session_id": sid, "code": "VALID_CODE_LATE"},
    )
    assert sub.status_code == 404
