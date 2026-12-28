"""Tests for Superadmin Platform Observatory & Frontend Error Telemetry Beacon."""
from __future__ import annotations

from app.config import settings
from app.models.tenant import Membership, Tenant
from app.models.user import User
from app.services.auth import create_access_token


def _seed_users(session):
    t1 = Tenant(name="Admin Space", slug="admin-space")
    t2 = Tenant(name="Friend Space", slug="friend-space")
    session.add_all([t1, t2])
    session.flush()

    admin = User(username="boss", email="boss@example.com", hashed_password="x", is_active=True, is_superuser=True)
    friend = User(username="alice", email="alice@example.com", hashed_password="x", is_active=True, is_superuser=False)
    session.add_all([admin, friend])
    session.flush()

    session.add_all([
        Membership(user_id=admin.id, tenant_id=t1.id, role="owner"),
        Membership(user_id=friend.id, tenant_id=t2.id, role="owner"),
    ])
    session.commit()

    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': str(admin.id), 'tid': str(t1.id), 'role': 'owner'})}"}
    friend_hdr = {"Authorization": f"Bearer {create_access_token({'sub': str(friend.id), 'tid': str(t2.id), 'role': 'owner'})}"}
    return admin, friend, admin_hdr, friend_hdr


def test_platform_observatory_superuser_only_and_captures_client_errors(client, session, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    admin, friend, admin_hdr, friend_hdr = _seed_users(session)

    # Regular tenant owner CANNOT access superadmin observatory (403)
    denied = client.get("/api/admin/platform/overview", headers=friend_hdr)
    assert denied.status_code == 403

    # Regular user's browser reports a JS crash with an accidentally embedded secret -> must be redacted
    beacon = client.post(
        "/api/telemetry/client-error",
        json={
            "error_code": "UNHANDLED_REJECTION",
            "error_message": "TypeError: Cannot read properties of undefined (key sk-ant-secretvalue1234567890)",
            "client_route": "/research?tab=ai",
            "feature_key": "ai_research",
        },
        headers=friend_hdr,
    )
    assert beacon.status_code == 202

    # Superadmin fetches observatory overview and sees both users + Alice's redacted frontend error
    ov = client.get("/api/admin/platform/overview?hours=24", headers=admin_hdr)
    assert ov.status_code == 200, ov.text
    body = ov.json()
    assert body["summary"]["total_users"] >= 2
    assert body["summary"]["frontend_errors_window"] >= 1

    usernames = {u["username"] for u in body["users"]}
    assert {"boss", "alice"}.issubset(usernames)

    fe_errs = [e for e in body["recent_errors"] if e["event_kind"] == "frontend_error"]
    assert len(fe_errs) >= 1
    assert fe_errs[0]["username"] == "alice"
    assert fe_errs[0]["client_route"] == "/research?tab=ai"
    assert "sk-ant-secretvalue1234567890" not in fe_errs[0]["error_message"]
    assert "[REDACTED:API_KEY]" in fe_errs[0]["error_message"]

    # Regular user submits an in-app product suggestion -> visible in superadmin observatory & resolvable
    fb = client.post(
        "/api/telemetry/feedback",
        json={
            "category": "idea",
            "title": "增加均线对比",
            "content": "希望在回测页面可以同时对比 EMA20 和 EMA60 曲线",
            "client_route": "/factory",
        },
        headers=friend_hdr,
    )
    assert fb.status_code == 201, fb.text

    ov2 = client.get("/api/admin/platform/overview?hours=24", headers=admin_hdr).json()
    assert ov2["summary"]["open_feedback_count"] >= 1
    item = ov2["feedback_items"][0]
    assert item["username"] == "alice"
    assert "增加均线对比" in item["content"]
    assert item["resolved"] is False

    res_fb = client.post(
        f"/api/admin/platform/feedback/{item['id']}/resolve?resolved=true",
        headers=admin_hdr,
    )
    assert res_fb.status_code == 200
    assert res_fb.json()["resolved"] is True

