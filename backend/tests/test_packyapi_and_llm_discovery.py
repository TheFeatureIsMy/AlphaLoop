"""Tests for PackyAPI adapter, zero-AK login provisioning, and universal LLM model auto-discovery."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.routers.admin import providers as providers_router_mod
from app.security.deps import get_current_tenant_id
from app.services.providers.base import ProviderCategory
from app.services.providers.categories import register_all
from app.services.providers.llm_discovery import (
    _parse_models_payload,
    fetch_llm_models,
    normalize_origin,
    normalize_v1_base_url,
    packyapi_login_and_provision,
)
from app.services.providers.registry import registry


class _FakeResp:
    def __init__(self, status: int, data: dict | str, headers: dict | None = None):
        self.status = status
        self._data = data
        self.headers = headers or {}

    async def json(self, content_type=None):
        if isinstance(self._data, str):
            import json
            return json.loads(self._data)
        return self._data

    async def text(self):
        if isinstance(self._data, str):
            return self._data
        import json
        return json.dumps(self._data)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSession:
    def __init__(self, routes: dict[tuple[str, str], list[_FakeResp]]):
        self._routes = routes
        self.calls: list[tuple[str, str, dict | None]] = []

    def get(self, url: str, headers=None):
        self.calls.append(("GET", url, headers))
        queue = self._routes.get(("GET", url))
        assert queue, f"Unexpected GET {url}"
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def post(self, url: str, json=None, headers=None, allow_redirects=True):
        self.calls.append(("POST", url, json))
        queue = self._routes.get(("POST", url))
        assert queue, f"Unexpected POST {url}"
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _build_test_app():
    register_all()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    app = FastAPI()
    app.include_router(providers_router_mod.router)

    def override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_tenant_id] = lambda: "3"
    return TestClient(app), SessionLocal


class TestPackyAPIAdapterAndHelpers:
    def test_packyapi_registered_in_llm_registry(self):
        register_all()
        adapter = registry.get(ProviderCategory.LLM, "packyapi")
        assert adapter is not None
        assert adapter.provider_name == "packyapi"
        cfg = adapter.config_schema()
        assert cfg.base_url == "https://www.packyapi.ai/v1"
        assert cfg.group == "default"

    def test_url_normalization(self):
        assert normalize_origin("https://www.packyapi.ai/v1") == "https://www.packyapi.ai"
        assert normalize_v1_base_url("packyapi", "https://www.packyapi.ai") == "https://www.packyapi.ai/v1"
        assert normalize_v1_base_url("packyapi", "https://api-slb.packyapi.com/v1/") == "https://api-slb.packyapi.com/v1"

    def test_parse_models_payload_openrouter_and_openai(self):
        parsed = _parse_models_payload(
            {
                "data": [
                    {"id": "anthropic/claude-sonnet-4", "name": "Claude Sonnet 4", "context_length": 200000},
                    {"id": "custom/tiny-model", "owned_by": "custom"},
                ]
            }
        )
        assert len(parsed) == 2
        assert parsed[0]["recommended"] is True
        assert parsed[0]["context_length"] == 200000


class TestPackyAPILoginAndDiscovery:
    @pytest.mark.asyncio
    async def test_fetch_llm_models_enriches_packyapi_groups(self):
        fake = _FakeSession(
            {
                ("GET", "https://www.packyapi.com/v1/models"): [
                    _FakeResp(
                        200,
                        {
                            "data": [
                                {"id": "gpt-4o", "owned_by": "openai"},
                                {"id": "claude-sonnet-4-20250514", "owned_by": "anthropic"},
                            ]
                        },
                    )
                ],
                ("GET", "https://www.packyapi.com/api/pricing"): [
                    _FakeResp(
                        200,
                        {
                            "success": True,
                            "data": {
                                "group_ratio": {"default": 1.0, "slb": 0.8, "cc": 1.2},
                                "model_ratio": {"gpt-4o": 2.5, "claude-sonnet-4-20250514": 3.0},
                            },
                        },
                    )
                ],
            }
        )
        with patch("app.services.providers.llm_discovery.aiohttp.ClientSession", return_value=fake):
            res = await fetch_llm_models(
                provider_name="packyapi",
                base_url="https://www.packyapi.com/v1",
                api_key="sk-test-123",
            )
        assert res["total"] == 2
        assert res["recommended_default"] == "claude-sonnet-4-20250514"
        assert "slb" in res["groups"]

    @pytest.mark.asyncio
    async def test_packyapi_login_auto_creates_token_when_none_exists(self):
        fake = _FakeSession(
            {
                ("POST", "https://www.packyapi.com/api/user/login"): [
                    _FakeResp(200, {"success": True, "data": {"id": 88, "username": "alice"}})
                ],
                ("GET", "https://www.packyapi.com/api/token/?p=0&size=20"): [
                    _FakeResp(200, {"success": True, "data": []}),
                    _FakeResp(
                        200,
                        {
                            "success": True,
                            "data": [
                                {
                                    "id": 1,
                                    "name": "AlphaLoop Auto",
                                    "status": 1,
                                    "group": "default",
                                    "key": "packy123456",
                                }
                            ],
                        },
                    ),
                ],
                ("POST", "https://www.packyapi.com/api/token/"): [
                    _FakeResp(200, {"success": True, "message": ""})
                ],
                ("GET", "https://www.packyapi.ai/v1/models"): [
                    _FakeResp(200, {"data": [{"id": "claude-sonnet-4-20250514"}, {"id": "gpt-4o"}]})
                ],
                ("GET", "https://www.packyapi.ai/api/pricing"): [
                    _FakeResp(200, {"success": True, "data": {"group_ratio": {"default": 1.0, "slb": 0.9}}})
                ],
            }
        )
        with patch("app.services.providers.llm_discovery.aiohttp.ClientSession", return_value=fake):
            res = await packyapi_login_and_provision(
                username="alice",
                password="secret-password",
                base_url="https://www.packyapi.ai",
                group="default",
            )
        assert res["api_key"] == "sk-packy123456"
        assert res["created_new_token"] is True
        assert res["total_models"] == 2
        assert res["recommended_default"] == "claude-sonnet-4-20250514"

    @pytest.mark.asyncio
    async def test_packyapi_login_handles_redirect_and_html_challenge_cleanly(self):
        fake_cf = _FakeSession(
            {
                ("POST", "https://www.packyapi.com/api/user/login"): [
                    _FakeResp(403, "<html><title>Just a moment...</title>Cloudflare Turnstile</html>")
                ]
            }
        )
        with patch("app.services.providers.llm_discovery.aiohttp.ClientSession", return_value=fake_cf):
            with pytest.raises(ValueError) as exc_info:
                await packyapi_login_and_provision(
                    username="alice",
                    password="pw",
                    base_url="https://www.packyapi.com/v1",
                )
        assert "人机验证" in str(exc_info.value)
        assert "Expecting value" not in str(exc_info.value)

    def test_packyapi_login_and_models_endpoints(self):
        client, _ = _build_test_app()
        provisioned = {
            "api_key": "sk-packy-live-999",
            "base_url": "https://www.packyapi.com/v1",
            "group": "default",
            "token_name": "AlphaLoop Auto",
            "created_new_token": True,
            "user_id": 42,
            "username": "trader",
            "models": [{"id": "claude-sonnet-4-20250514", "name": "Claude Sonnet 4", "recommended": True}],
            "total_models": 1,
            "recommended_default": "claude-sonnet-4-20250514",
            "groups": ["default", "slb"],
        }
        with patch(
            "app.services.providers.llm_discovery.packyapi_login_and_provision",
            return_value=provisioned,
        ):
            resp = client.post(
                "/api/admin/providers/packyapi/login",
                json={"username": "trader", "password": "pw", "base_url": "https://www.packyapi.com/v1"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["provider"]["provider_name"] == "packyapi"
        assert body["provider"]["credential_status"] == "configured"
        assert body["total_models"] == 1
        assert body["recommended_default"] == "claude-sonnet-4-20250514"
        pid = body["provider"]["id"]

        # Verify /llm/models decrypts stored key when provider_id is passed
        captured = {}

        async def _fake_fetch(**kwargs):
            captured.update(kwargs)
            return {
                "provider_name": kwargs["provider_name"],
                "base_url": kwargs["base_url"],
                "models": [{"id": "claude-sonnet-4-20250514", "name": "Claude Sonnet 4", "recommended": True}],
                "total": 1,
                "recommended_default": "claude-sonnet-4-20250514",
                "groups": ["default"],
                "source": "models_endpoint",
                "warning": "",
            }

        with patch("app.services.providers.llm_discovery.fetch_llm_models", side_effect=_fake_fetch):
            r_models = client.post(
                "/api/admin/providers/llm/models",
                json={"provider_id": pid, "provider_name": "packyapi"},
            )
        assert r_models.status_code == 200
        assert captured["api_key"] == "sk-packy-live-999"
        assert r_models.json()["total"] == 1

    def test_ssrf_and_domain_guards_block_internal_and_untrusted_urls(self):
        client, _ = _build_test_app()
        for bad_url in (
            "http://169.254.169.254/latest/meta-data",
            "https://100.100.100.200/latest",
            "https://127.0.0.1:8000/v1",
            "http://redis:6379",
            "https://localhost/v1",
        ):
            r = client.post(
                "/api/admin/providers/llm/models",
                json={"provider_name": "openai", "base_url": bad_url},
            )
            assert r.status_code == 400, f"Expected 400 for {bad_url}, got {r.status_code}"

        # PackyAPI login must refuse non-PackyAPI domains to prevent credential exfiltration
        r_phish = client.post(
            "/api/admin/providers/packyapi/login",
            json={
                "username": "trader",
                "password": "pw",
                "base_url": "https://evil.example.com/v1",
            },
        )
        assert r_phish.status_code == 400

    def test_anthropic_merges_consecutive_tool_results_into_single_user_turn(self):
        from app.services.providers.categories.llm.anthropic import _to_anthropic_messages

        _, msgs = _to_anthropic_messages(
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "analyze BTC"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "t1", "function": {"name": "a", "arguments": "{}"}},
                        {"id": "t2", "function": {"name": "b", "arguments": "{}"}},
                    ],
                },
                {"role": "tool", "tool_call_id": "t1", "content": "res1"},
                {"role": "tool", "tool_call_id": "t2", "content": "res2"},
            ]
        )
        # Roles must strictly alternate user -> assistant -> user (with 2 tool_result blocks)
        assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
        assert len(msgs[-1]["content"]) == 2
        assert msgs[-1]["content"][0]["tool_use_id"] == "t1"
        assert msgs[-1]["content"][1]["tool_use_id"] == "t2"

    @pytest.mark.asyncio
    async def test_openai_compat_adapts_reasoning_models_and_retries_400(self):
        from app.services.providers.categories.llm._openai_compat import openai_compatible_chat

        sent_payloads: list[dict] = []
        sent_headers: list[dict] = []

        class _ChatSession:
            def post(self, url, headers=None, json=None):
                sent_payloads.append(dict(json or {}))
                sent_headers.append(dict(headers or {}))
                if len(sent_payloads) == 1:
                    return _FakeResp(
                        400,
                        '{"error":{"message":"Unsupported parameter: temperature is not supported"}}',
                    )
                return _FakeResp(
                    200,
                    {
                        "model": "claude-sonnet-4-20250514",
                        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                        "usage": {"total_tokens": 42},
                    },
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("app.services.providers.categories.llm._openai_compat.aiohttp.ClientSession", return_value=_ChatSession()):
            res = await openai_compatible_chat(
                provider_label="PACKYAPI",
                base_url="https://www.packyapi.com",
                model="claude-sonnet-4-20250514",
                timeout_s=30.0,
                messages=[{"role": "user", "content": "hi"}],
                api_key="sk-test",
                temperature=0.3,
                max_tokens=1000,
            )
        assert res["content"] == "ok"
        assert len(sent_payloads) == 2
        assert "temperature" in sent_payloads[0]
        assert "temperature" not in sent_payloads[1]
        assert "OpenAI/Python" in sent_headers[0]["User-Agent"]

    @pytest.mark.asyncio
    async def test_packyapi_routes_claude_gpt_gemini_and_fallbacks(self):
        from app.services.providers.categories.llm.packyapi import (
            PackyAPIProvider,
            detect_packy_protocol,
        )

        assert detect_packy_protocol("claude-sonnet-5-5") == "anthropic"
        assert detect_packy_protocol("gpt-6.2-astra") == "openai-response"
        assert detect_packy_protocol("kimi-k3") == "openai-response"
        assert detect_packy_protocol("gemini-3.8-flash") == "gemini"
        assert detect_packy_protocol("mimo-v2.6-pro") == "openai"

        adapter = PackyAPIProvider()

        # 1. Claude -> Anthropic /v1/messages (with thinking block + tool_use)
        anth_calls: list[tuple[str, dict]] = []

        class _AnthSession:
            def post(self, url, headers=None, json=None):
                anth_calls.append((url, dict(json or {})))
                return _FakeResp(
                    200,
                    {
                        "id": "msg_1",
                        "model": "claude-sonnet-5-5",
                        "content": [
                            {"type": "thinking", "thinking": "check price"},
                            {"type": "tool_use", "id": "call_1", "name": "get_price", "input": {"symbol": "BTC"}},
                        ],
                        "usage": {"input_tokens": 50, "output_tokens": 20},
                    },
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("app.services.providers.categories.llm.packyapi.aiohttp.ClientSession", return_value=_AnthSession()):
            res = await adapter.chat(
                messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "BTC?"}],
                credentials={"api_key": "sk-test"},
                config={"base_url": "https://www.packyapi.ai/v1", "model": "claude-sonnet-5-5"},
                tools=[{"type": "function", "function": {"name": "get_price", "description": "price", "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}}}}}],
            )
        assert anth_calls[0][0] == "https://www.packyapi.ai/v1/messages"
        assert res["tool_calls"] == [{"id": "call_1", "name": "get_price", "arguments": {"symbol": "BTC"}}]
        assert res["tokens_used"] == 70

        # 2. GPT-6 / Kimi -> OpenAI /v1/responses (text + function_call)
        resp_calls: list[tuple[str, dict]] = []

        class _RespSession:
            def post(self, url, headers=None, json=None):
                resp_calls.append((url, dict(json or {})))
                return _FakeResp(
                    200,
                    {
                        "id": "resp_1",
                        "model": "gpt-6.2-astra",
                        "output": [
                            {"type": "function_call", "call_id": "fc_1", "name": "get_price", "arguments": '{"symbol":"ETH"}'},
                            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "checking"}]},
                        ],
                        "usage": {"input_tokens": 30, "output_tokens": 15},
                    },
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("app.services.providers.categories.llm.packyapi.aiohttp.ClientSession", return_value=_RespSession()):
            res2 = await adapter.chat(
                messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "ETH?"}],
                credentials={"api_key": "sk-test"},
                config={"base_url": "https://www.packyapi.ai/v1", "model": "gpt-6.2-astra"},
                tools=[{"type": "function", "function": {"name": "get_price", "description": "price", "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}}}}}],
            )
        assert resp_calls[0][0] == "https://www.packyapi.ai/v1/responses"
        assert resp_calls[0][1]["instructions"] == "sys"
        assert res2["content"] == "checking"
        assert res2["tool_calls"] == [{"id": "fc_1", "name": "get_price", "arguments": {"symbol": "ETH"}}]

        # 3. Gemini -> /v1beta/models/{model}:generateContent
        gem_calls: list[tuple[str, dict]] = []

        class _GemSession:
            def post(self, url, headers=None, json=None):
                gem_calls.append((url, dict(json or {})))
                return _FakeResp(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "role": "model",
                                    "parts": [
                                        {"text": "hidden thought", "thought": True},
                                        {"text": "OK"},
                                    ],
                                }
                            }
                        ],
                        "usageMetadata": {"totalTokenCount": 25},
                    },
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("app.services.providers.categories.llm.packyapi.aiohttp.ClientSession", return_value=_GemSession()):
            res3 = await adapter.chat(
                messages=[{"role": "user", "content": "hi"}],
                credentials={"api_key": "sk-test"},
                config={"base_url": "https://www.packyapi.ai/v1", "model": "gemini-3.8-flash"},
            )
        assert gem_calls[0][0] == "https://www.packyapi.ai/v1beta/models/gemini-3.8-flash:generateContent"
        assert res3["content"] == "OK"
        assert res3["tokens_used"] == 25

        # 4. Automatic fallback when /chat/completions returns protocol_not_supported
        fb_urls: list[str] = []

        class _FallbackSession:
            def post(self, url, headers=None, json=None):
                fb_urls.append(url)
                if url.endswith("/chat/completions"):
                    return _FakeResp(
                        400,
                        '{"error":{"code":"protocol_not_supported","message":"模型 custom-x 不支持 chat completions 协议"}}',
                    )
                return _FakeResp(
                    200,
                    {
                        "id": "resp_fb",
                        "model": "custom-x",
                        "output": [{"type": "message", "content": [{"type": "output_text", "text": "fallback ok"}]}],
                        "usage": {"total_tokens": 12},
                    },
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with (
            patch("app.services.providers.categories.llm._openai_compat.aiohttp.ClientSession", return_value=_FallbackSession()),
            patch("app.services.providers.categories.llm.packyapi.aiohttp.ClientSession", return_value=_FallbackSession()),
        ):
            res4 = await adapter.chat(
                messages=[{"role": "user", "content": "hi"}],
                credentials={"api_key": "sk-test"},
                config={"base_url": "https://www.packyapi.ai/v1", "model": "custom-x"},
            )
        assert fb_urls == [
            "https://www.packyapi.ai/v1/chat/completions",
            "https://www.packyapi.ai/v1/responses",
        ]
        assert res4["content"] == "fallback ok"

    @pytest.mark.asyncio
    async def test_packyapi_lightweight_health_check_burns_zero_tokens(self):
        """Background ProviderHealthScheduler uses lightweight=True -> GET /models only, no chat()."""
        from app.models.provider_config import ProviderConfig
        from app.services.providers.base import HealthCheckResult, ProviderStatus
        from app.services.providers.categories.llm.packyapi import PackyAPIProvider
        from app.services.providers.health_service import ProviderHealthService
        from app.services.providers.registry import ProviderRegistry

        chat_called = False
        models_called = False

        class _SpyPacky(PackyAPIProvider):
            async def chat(self, *args, **kwargs):
                nonlocal chat_called
                chat_called = True
                return {"content": "OK"}

        async def _fake_super_test(self, credentials, config):
            nonlocal models_called
            models_called = True
            return HealthCheckResult(success=True, status=ProviderStatus.ACTIVE, latency_ms=15)

        reg = ProviderRegistry()
        reg.register(_SpyPacky)
        svc = ProviderHealthService(registry=reg)

        _, SessionLocal = _build_test_app()
        db = SessionLocal()
        try:
            row = ProviderConfig(
                category="llm",
                provider_name="packyapi",
                instance_name="default",
                config={"base_url": "https://www.packyapi.ai/v1", "model": "claude-sonnet-4-6"},
                enabled=True,
            )
            db.add(row)
            db.commit()
            db.refresh(row)

            with patch(
                "app.services.providers.categories.llm._openai_compat.OpenAICompatibleProviderBase.test_connection",
                new=_fake_super_test,
            ):
                res_bg = await svc.test_from_row(db, row, lightweight=True)
                assert res_bg.success is True
                assert models_called is True
                assert chat_called is False

                # Manual test (lightweight=False) DOES verify completion via chat()
                res_manual = await svc.test_from_row(db, row, lightweight=False)
                assert res_manual.success is True
                assert chat_called is True

                # If a prior full test left status='error' with last_error (e.g. token group conflict),
                # a subsequent lightweight GET /models success MUST NOT erase it back to 'active'.
                row.status = "error"
                row.is_active = False
                row.last_error = "PACKYAPI 令牌分组冲突"
                db.commit()

                res_bg2 = await svc.test_from_row(db, row, lightweight=True)
                assert res_bg2.success is False
                assert row.status == "error"
                assert "分组冲突" in (row.last_error or "")
        finally:
            db.close()

    def test_packyapi_group_conflict_error_gives_actionable_guide(self):
        from app.services.providers.categories.llm.packyapi import _format_packy_error

        err = _format_packy_error(
            "https://www.packyapi.ai/v1/messages",
            "claude-sonnet-4-6",
            400,
            '{"error":{"code":"model_not_found","message":"分组冲突：分组 \\"gemini-slb\\" 与 \\"gemini\\" 都覆盖供应商 \\"Google\\"，只能保留其一"}}',
        )
        msg = str(err)
        assert "令牌分组冲突" in msg
        assert "令牌管理" in msg
        assert "gemini-slb" in msg
