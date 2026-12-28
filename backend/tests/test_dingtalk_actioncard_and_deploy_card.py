"""Tests for DingTalk ActionCard upgrade, alert engine dispatch fix, and CI single-card progress notifier."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.alert_engine_service import AlertEngineService
from app.services.providers.categories.notification.dingtalk import (
    DingTalkProvider,
    build_dingtalk_payload,
)


def _load_deploy_card_module():
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "notify-dingtalk-card.py"
    spec = importlib.util.spec_from_file_location("notify_dingtalk_card", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dingtalk_payload_variants():
    # Plain markdown when no buttons / action_url
    md_payload = build_dingtalk_payload(title="T", markdown_text="hello")
    assert md_payload["msgtype"] == "markdown"
    assert "### T" in md_payload["markdown"]["text"]

    # Single button ActionCard
    single = build_dingtalk_payload(
        title="Alert",
        markdown_text="BTC > 100k",
        action_url="https://app.novspaceai.xyz/trade?symbol=BTC%2FUSDT",
        action_title="打开终端",
    )
    assert single["msgtype"] == "actionCard"
    assert single["actionCard"]["singleTitle"] == "打开终端"
    assert single["actionCard"]["singleURL"] == "https://app.novspaceai.xyz/trade?symbol=BTC%2FUSDT"

    # Multi-button ActionCard
    multi = build_dingtalk_payload(
        title="Signal",
        markdown_text="NVDA Breakout",
        buttons=[
            {"title": "打开实战终端", "actionURL": "https://app.novspaceai.xyz/trade?symbol=NVDA"},
            {"title": "看 AI 研报", "actionURL": "https://app.novspaceai.xyz/research?tab=ai&symbol=NVDA"},
        ],
    )
    assert multi["msgtype"] == "actionCard"
    assert multi["actionCard"]["btnOrientation"] == "1"
    assert len(multi["actionCard"]["btns"]) == 2

    # Text mode preserves text msgtype and appends URL
    txt = build_dingtalk_payload(
        title="Plain",
        markdown_text="Body",
        msg_type="text",
        action_url="https://app.novspaceai.xyz",
    )
    assert txt["msgtype"] == "text"
    assert "https://app.novspaceai.xyz" in txt["text"]["content"]


def test_dingtalk_provider_sends_actioncard_when_buttons_passed():
    captured: list[dict] = []

    resp = MagicMock()
    resp.status = 200
    resp.json = AsyncMock(return_value={"errcode": 0, "errmsg": "ok"})
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)

    def _fake_post(url, json=None, **kwargs):
        captured.append({"url": url, "json": json})
        return resp

    session = MagicMock()
    session.post = MagicMock(side_effect=_fake_post)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.providers.categories.notification.dingtalk.aiohttp.ClientSession", return_value=session):
        ok, _, err = asyncio.run(
            DingTalkProvider().send_message(
                {"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=abc"},
                {"msg_type": "markdown"},
                title="NVDA 突破",
                markdown_text="价格站上均线",
                buttons=[
                    {"title": "打开实战终端", "actionURL": "https://app.novspaceai.xyz/trade?symbol=NVDA"},
                    {"title": "看 AI 研报", "actionURL": "https://app.novspaceai.xyz/research?tab=ai&symbol=NVDA"},
                ],
            )
        )

    assert ok is True
    assert err is None
    assert len(captured) == 1
    assert captured[0]["json"]["msgtype"] == "actionCard"
    assert len(captured[0]["json"]["actionCard"]["btns"]) == 2


def test_alert_engine_dispatch_passes_markdown_text_and_buttons():
    """Regression test: alert_engine_service must pass markdown_text= (not body=) and deep-link buttons."""
    svc = AlertEngineService()
    fake_row = SimpleNamespace(provider_name="dingtalk", config={"msg_type": "markdown"})
    fake_adapter = MagicMock()
    fake_adapter.send_message = AsyncMock(return_value=(True, 12, None))

    fake_cfg_svc = MagicMock()
    fake_cfg_svc.list.return_value = [fake_row]
    fake_cfg_svc.decrypt_credentials.return_value = {"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=x"}

    with (
        patch("app.services.alert_engine_service.ProviderConfigService", return_value=fake_cfg_svc),
        patch("app.services.alert_engine_service.registry.get", return_value=fake_adapter),
    ):
        results = asyncio.run(
            svc._dispatch(
                MagicMock(),
                tenant_id=1,
                channels=["inbox", "dingtalk"],
                title="[AlphaLoop 告警] BTC/USDT 价格 ≥ 100000",
                body="标的：BTC/USDT",
                symbol="BTC/USDT",
            )
        )

    assert results == [{"channel": "inbox", "ok": True}, {"channel": "dingtalk", "ok": True}]
    kwargs = fake_adapter.send_message.call_args.kwargs
    assert kwargs["markdown_text"] == "标的：BTC/USDT"
    assert "body" not in kwargs
    assert len(kwargs["buttons"]) == 2
    assert "BTC%2FUSDT" in kwargs["buttons"][0]["actionURL"]


def test_deploy_card_helpers_and_interactive_mode(monkeypatch):
    mod = _load_deploy_card_module()
    assert mod.build_progress_bar(50, width=10) == "▓▓▓▓▓░░░░░ 50%"
    steps = mod.parse_step_specs(["构建镜像|done|42s", "滚动发布|running|重启中", "验活|pending"])
    md = mod.build_steps_markdown(steps, summary="一切正常")
    assert "1. ✅ 构建镜像 · 42s" in md
    assert "2. 🔄 **滚动发布** · 重启中" in md
    assert "3. ⏳ 验活" in md

    params = mod.build_card_param_map(
        title="AlphaLoop 后端发布",
        status="running",
        progress=50,
        commit_sha="abcdef1234567890",
        commit_msg="feat: test",
        steps=steps,
        run_url="https://github.com/org/repo/actions/runs/1",
        app_url="https://api.novspaceai.xyz/readiness",
    )
    assert all(isinstance(v, str) for v in params.values())
    assert params["progress"] == "50"
    assert params["commit_sha"] == "abcdef123456"

    # Interactive Card Mode: start -> createAndDeliver; update -> PUT; 404 on PUT -> fallback createAndDeliver
    monkeypatch.setenv("DINGTALK_APP_CLIENT_ID", "ding_id")
    monkeypatch.setenv("DINGTALK_APP_CLIENT_SECRET", "ding_secret")
    monkeypatch.setenv("DINGTALK_DEPLOY_OPEN_CONVERSATION_ID", "cid_test_123")
    monkeypatch.setenv("DINGTALK_DEPLOY_CARD_TEMPLATE_ID", "tpl_001.schema")
    monkeypatch.delenv("DINGTALK_DEPLOY_WEBHOOK", raising=False)

    calls: list[tuple[str, str, dict]] = []

    def fake_http(method, url, payload, headers=None, timeout_s=10.0):
        calls.append((method, url, payload))
        if url.endswith("/oauth2/accessToken"):
            return 200, {"accessToken": "tok_xyz"}
        if method == "PUT" and len([c for c in calls if c[0] == "PUT"]) == 2:
            # Simulate second PUT returning 404 (card missing) to test fallback createAndDeliver
            return 404, {"code": "CardNotFound"}
        return 200, {"success": True}

    monkeypatch.setattr(mod, "_http_json", fake_http)

    rc1 = mod.main([
        "--phase", "start",
        "--track-id", "deploy-backend-99",
        "--title", "后端发布",
        "--status", "running",
        "--progress", "15",
        "--step", "构建镜像|running",
    ])
    rc2 = mod.main([
        "--phase", "update",
        "--track-id", "deploy-backend-99",
        "--title", "后端发布",
        "--status", "running",
        "--progress", "75",
        "--step", "构建镜像|done",
    ])
    rc3 = mod.main([
        "--phase", "finish",
        "--track-id", "deploy-backend-100",
        "--title", "后端回滚",
        "--status", "success",
        "--progress", "100",
        "--step", "回滚|done",
    ])

    assert (rc1, rc2, rc3) == (0, 0, 0)
    non_auth = [(m, u) for m, u, _ in calls if not u.endswith("/oauth2/accessToken")]
    assert non_auth == [
        ("POST", "https://api.dingtalk.com/v1.0/card/instances/createAndDeliver"),
        ("PUT", "https://api.dingtalk.com/v1.0/card/instances"),
        ("PUT", "https://api.dingtalk.com/v1.0/card/instances"),
        ("POST", "https://api.dingtalk.com/v1.0/card/instances/createAndDeliver"),
    ]


def test_deploy_card_antispam_webhook_fallback(monkeypatch):
    mod = _load_deploy_card_module()
    for key in (
        "DINGTALK_APP_CLIENT_ID",
        "DINGTALK_APP_CLIENT_SECRET",
        "DINGTALK_DEPLOY_OPEN_CONVERSATION_ID",
        "DINGTALK_DEPLOY_CARD_TEMPLATE_ID",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DINGTALK_DEPLOY_WEBHOOK", "https://oapi.dingtalk.com/robot/send?access_token=abc")
    monkeypatch.setenv("DINGTALK_DEPLOY_SECRET", "SEC123")

    sent: list[dict] = []

    def fake_http(method, url, payload, headers=None, timeout_s=10.0):
        sent.append(payload)
        return 200, {"errcode": 0, "errmsg": "ok"}

    monkeypatch.setattr(mod, "_http_json", fake_http)

    # Start & update must NOT send separate messages in webhook-only fallback mode
    assert mod.main(["--phase", "start", "--track-id", "t1", "--title", "前端", "--progress", "15"]) == 0
    assert mod.main(["--phase", "update", "--track-id", "t1", "--title", "前端", "--progress", "50"]) == 0
    assert len(sent) == 0

    # Finish sends ONE clean ActionCard with buttons
    assert mod.main([
        "--phase", "finish",
        "--track-id", "t1",
        "--title", "AlphaLoop 前端发布",
        "--status", "success",
        "--progress", "100",
        "--run-url", "https://github.com/org/repo/actions/runs/42",
        "--app-url", "https://app.novspaceai.xyz",
        "--step", "构建|done",
    ]) == 0
    assert len(sent) == 1
    assert sent[0]["msgtype"] == "actionCard"
    assert len(sent[0]["actionCard"]["btns"]) == 2
