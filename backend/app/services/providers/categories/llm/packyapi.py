"""PackyAPI unified LLM gateway adapter with native multi-protocol routing.

PackyAPI / PackyCode exposes distinct upstream protocols per model family:
- ``claude-*``                 -> Anthropic Messages API (``/v1/messages``)
- ``gpt-*`` / ``codex-*`` / ``o1/o3/o4`` / ``kimi-*`` -> OpenAI Responses API (``/v1/responses``)
- ``gemini-*``                 -> Gemini Native API (``/v1beta/models/{model}:generateContent``)
- Other OpenAI-compat models   -> OpenAI Chat Completions (``/v1/chat/completions``)

When a model responds with ``protocol_not_supported`` (HTTP 400), the adapter
transparently falls back across the remaining protocols so users never hit
protocol mismatch errors after picking any model from ``/v1/models``.
"""
from __future__ import annotations

import json as _json
import logging
import time
from typing import Any
from urllib.parse import urlparse

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import HealthCheckResult, ProviderCategory, ProviderStatus
from app.services.providers.categories.llm._openai_compat import (
    OpenAICompatibleProviderBase,
    _normalize_compat_base_url,
    openai_compatible_chat,
)
from app.services.providers.categories.llm.anthropic import (
    _to_anthropic_messages,
    _to_anthropic_tools,
)
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)


class PackyAPIConfig(BaseModel):
    base_url: str = Field(default="https://www.packyapi.ai/v1")
    model: str = Field(default="claude-sonnet-5-5")
    group: str = Field(default="default")
    timeout_s: float = Field(default=120.0)


def _extract_origin(base_url: str) -> str:
    clean = (base_url or "").strip()
    if not clean:
        return "https://www.packyapi.ai"
    if not clean.startswith(("http://", "https://")):
        clean = f"https://{clean}"
    parsed = urlparse(clean)
    if not parsed.netloc:
        return "https://www.packyapi.ai"
    return f"{parsed.scheme}://{parsed.netloc}"


def detect_packy_protocol(model: str) -> str:
    """Choose the primary PackyAPI wire protocol for ``model``."""
    low = (model or "").strip().lower()
    base = low.split("/")[-1]
    if "claude" in base:
        return "anthropic"
    if base.startswith("gemini"):
        return "gemini"
    if base.startswith(("gpt-", "codex", "o1", "o3", "o4", "kimi")):
        return "openai-response"
    return "openai"


def _is_protocol_unsupported_error(status: int, body: str) -> bool:
    if status not in (400, 404, 405, 422):
        return False
    low = (body or "").lower()
    return any(
        marker in low
        for marker in (
            "protocol_not_supported",
            "不支持 chat completions 协议",
            "不支持 responses 协议",
            "不支持 messages 协议",
            "does not support chat completions",
            "not supported on this endpoint",
            "use /v1/responses",
            "use /v1/messages",
        )
    )


def _format_packy_error(url: str, model: str, status: int, body: str) -> RuntimeError:
    low = (body or "").lower()
    if "分组冲突" in (body or "") or "group conflict" in low:
        return RuntimeError(
            f"PACKYAPI 令牌分组冲突（当前 API Key 在 PackyCode 控制台同时勾选了同一供应商的多个分组，导致全部模型均无法调用）。"
            f"请前往 PackyCode「令牌管理 → 编辑令牌 → 分组」取消重复供应商分组（如 gemini-slb 与 gemini 只能保留其一）后重试。"
            f"原始回执：{body[:200]}"
        )
    if status == 402 or "insufficient_balance" in low or "insufficient_quota" in low:
        return RuntimeError(
            f"PACKYAPI [{url} | model={model}] API error {status}"
            f"（该模型对应分组余额不足，请在 PackyCode「钱包管理」核对余额，或切换为已充值的 Claude / GPT / Gemini 模型）: {body[:220]}"
        )
    return RuntimeError(f"PACKYAPI [{url} | model={model}] API error {status}: {body[:240]}")


def _to_responses_input(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Convert OpenAI chat messages to OpenAI Responses API ``(instructions, input)``."""
    system_parts: list[str] = []
    items: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role") or "user")
        content = m.get("content")
        if role == "system":
            if content:
                system_parts.append(str(content))
            continue
        if role == "tool":
            items.append({
                "type": "function_call_output",
                "call_id": str(m.get("tool_call_id") or "call_0"),
                "output": str(content or ""),
            })
            continue
        if role == "assistant" and m.get("tool_calls"):
            if content:
                items.append({"role": "assistant", "content": str(content)})
            for idx, tc in enumerate(m["tool_calls"]):
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                args = fn.get("arguments", "{}")
                if not isinstance(args, str):
                    args = _json.dumps(args, ensure_ascii=False)
                items.append({
                    "type": "function_call",
                    "call_id": str(tc.get("id") or f"call_{idx}"),
                    "name": str(fn.get("name") or ""),
                    "arguments": args,
                })
            continue
        items.append({
            "role": "assistant" if role == "assistant" else "user",
            "content": str(content or ""),
        })
    if not items:
        items.append({"role": "user", "content": "Proceed."})
    return "\n\n".join(system_parts), items


def _to_responses_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    out: list[dict[str, Any]] = []
    for t in tools:
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        out.append({
            "type": "function",
            "name": str(fn.get("name") or ""),
            "description": str(fn.get("description") or ""),
            "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return out


def _sanitize_gemini_schema(schema: Any) -> Any:
    """Strip JSON Schema fields rejected by Gemini ``functionDeclarations``."""
    if isinstance(schema, list):
        return [_sanitize_gemini_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    cleaned: dict[str, Any] = {}
    for k, v in schema.items():
        if k in ("additionalProperties", "$schema", "default", "title", "$defs", "definitions"):
            continue
        cleaned[k] = _sanitize_gemini_schema(v)
    return cleaned


def _to_gemini_payload(
    messages: list[dict[str, Any]],
    *,
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    call_id_to_name: dict[str, str] = {}

    def _append_turn(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": list(parts)})

    for m in messages:
        role = str(m.get("role") or "user")
        content = m.get("content")
        if role == "system":
            if content:
                system_parts.append(str(content))
            continue
        if role == "tool":
            call_id = str(m.get("tool_call_id") or "")
            tool_name = str(m.get("name") or call_id_to_name.get(call_id) or "tool")
            _append_turn(
                "user",
                [{
                    "functionResponse": {
                        "name": tool_name,
                        "response": {"result": str(content or "")},
                    }
                }],
            )
            continue
        if role == "assistant":
            parts: list[dict[str, Any]] = []
            if content:
                parts.append({"text": str(content)})
            for idx, tc in enumerate(m.get("tool_calls") or []):
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                name = str(fn.get("name") or "")
                cid = str(tc.get("id") or f"call_{idx}")
                if name:
                    call_id_to_name[cid] = name
                raw_args = fn.get("arguments", {})
                if isinstance(raw_args, str):
                    try:
                        parsed_args = _json.loads(raw_args) if raw_args.strip() else {}
                    except Exception:
                        parsed_args = {}
                elif isinstance(raw_args, dict):
                    parsed_args = raw_args
                else:
                    parsed_args = {}
                parts.append({"functionCall": {"name": name, "args": parsed_args}})
            _append_turn("model", parts)
            continue
        _append_turn("user", [{"text": str(content or "")}])

    if not contents:
        contents.append({"role": "user", "parts": [{"text": "Proceed."}]})

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
    if tools:
        decls: list[dict[str, Any]] = []
        for t in tools:
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            decls.append({
                "name": str(fn.get("name") or ""),
                "description": str(fn.get("description") or ""),
                "parameters": _sanitize_gemini_schema(
                    fn.get("parameters") or {"type": "object", "properties": {}}
                ),
            })
        payload["tools"] = [{"functionDeclarations": decls}]
    return payload


class _ProtocolUnsupportedError(RuntimeError):
    """Internal signal to fall back to another PackyAPI wire protocol."""


async def _packy_anthropic_chat(
    *,
    origin: str,
    model: str,
    api_key: str,
    timeout_s: float,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    url = f"{origin}/v1/messages"
    system_prompt, anthropic_msgs = _to_anthropic_messages(messages)
    if not anthropic_msgs:
        anthropic_msgs = [{"role": "user", "content": "Proceed."}]
    elif anthropic_msgs[0].get("role") != "user":
        anthropic_msgs.insert(0, {"role": "user", "content": "Proceed."})

    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max(int(max_tokens or 4096), 64),
        "temperature": temperature,
        "messages": anthropic_msgs,
    }
    if system_prompt:
        payload["system"] = system_prompt
    anthropic_tools = _to_anthropic_tools(tools)
    if anthropic_tools:
        payload["tools"] = anthropic_tools

    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
        "User-Agent": "Anthropic/Python 0.50.0",
    }
    timeout = aiohttp.ClientTimeout(total=max(float(timeout_s or 120.0), 10.0))
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    start = time.monotonic()
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async def _post(req: dict[str, Any]) -> tuple[int, str]:
            async with session.post(url, headers=headers, json=req) as resp:
                return resp.status, await resp.text()

        status, body = await _post(payload)
        if status == 400 and "temperature" in body.lower() and "temperature" in payload:
            retry_payload = {k: v for k, v in payload.items() if k != "temperature"}
            status, body = await _post(retry_payload)

        latency_ms = int((time.monotonic() - start) * 1000)
        if status != 200:
            if _is_protocol_unsupported_error(status, body):
                raise _ProtocolUnsupportedError(body[:200])
            raise _format_packy_error(url, model, status, body)

        data = _json.loads(body)
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for block in data.get("content") or []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text_parts.append(str(block.get("text") or ""))
            elif btype == "thinking":
                thinking_parts.append(str(block.get("thinking") or ""))
            elif btype == "tool_use":
                tool_calls.append({
                    "id": str(block.get("id") or f"call_{len(tool_calls)}"),
                    "name": str(block.get("name") or ""),
                    "arguments": block.get("input") if isinstance(block.get("input"), dict) else {},
                })
        content = "\n".join(p for p in text_parts if p).strip()
        if not content and not tool_calls and thinking_parts:
            joined_thinking = "\n".join(thinking_parts).strip()
            if "{" in joined_thinking and "}" in joined_thinking:
                content = joined_thinking
        usage = data.get("usage") or {}
        tokens_used = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
        logger.info(
            "PACKYAPI[anthropic] model=%s latency=%dms tokens=%d content_len=%d tool_calls=%d",
            data.get("model", model),
            latency_ms,
            tokens_used,
            len(content),
            len(tool_calls),
        )
        return {
            "content": content,
            "tool_calls": tool_calls,
            "model": data.get("model", model),
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
        }


async def _packy_responses_chat(
    *,
    clean_base: str,
    model: str,
    api_key: str,
    timeout_s: float,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"{clean_base}/responses"
    instructions, input_items = _to_responses_input(messages)
    # Reasoning models on /v1/responses count hidden thinking tokens inside max_output_tokens;
    # ensure synthesis calls have headroom so long JSON reports are never truncated mid-object.
    requested_tokens = max(int(max_tokens or 4096), 64)
    if requested_tokens >= 2048:
        output_budget = max(requested_tokens, 8192)
    elif requested_tokens >= 512:
        output_budget = max(requested_tokens * 2, 2048)
    else:
        output_budget = requested_tokens
    payload: dict[str, Any] = {
        "model": model,
        "input": input_items,
        "max_output_tokens": output_budget,
    }
    if instructions:
        payload["instructions"] = instructions
    resp_tools = _to_responses_tools(tools)
    if resp_tools:
        payload["tools"] = resp_tools
        if tool_choice:
            payload["tool_choice"] = tool_choice

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "OpenAI/Python 1.65.0",
        "Authorization": f"Bearer {api_key}",
    }
    timeout = aiohttp.ClientTimeout(total=max(float(timeout_s or 120.0), 10.0))
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    start = time.monotonic()
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async def _post(req: dict[str, Any]) -> tuple[int, str]:
            async with session.post(url, headers=headers, json=req) as resp:
                return resp.status, await resp.text()

        status, body = await _post(payload)
        if status == 400 and ("tool" in body.lower() or "instructions" in body.lower()):
            retry = dict(payload)
            changed = False
            if "tool" in body.lower() and "tools" in retry:
                retry.pop("tools", None)
                retry.pop("tool_choice", None)
                changed = True
            if "instructions" in body.lower() and "instructions" in retry:
                instr = retry.pop("instructions")
                retry["input"] = [{"role": "developer", "content": instr}] + list(retry["input"])
                changed = True
            if changed:
                status, body = await _post(retry)

        latency_ms = int((time.monotonic() - start) * 1000)
        if status != 200:
            if _is_protocol_unsupported_error(status, body):
                raise _ProtocolUnsupportedError(body[:200])
            raise _format_packy_error(url, model, status, body)

        data = _json.loads(body)
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "message":
                for part in item.get("content") or []:
                    if isinstance(part, dict) and part.get("type") in ("output_text", "text"):
                        text_parts.append(str(part.get("text") or ""))
            elif itype == "function_call":
                raw_args = item.get("arguments")
                if isinstance(raw_args, str):
                    try:
                        parsed_args = _json.loads(raw_args) if raw_args.strip() else {}
                    except Exception:
                        parsed_args = {}
                elif isinstance(raw_args, dict):
                    parsed_args = raw_args
                else:
                    parsed_args = {}
                tool_calls.append({
                    "id": str(item.get("call_id") or item.get("id") or f"call_{len(tool_calls)}"),
                    "name": str(item.get("name") or ""),
                    "arguments": parsed_args,
                })
            elif itype == "reasoning":
                for s_item in item.get("summary") or []:
                    if isinstance(s_item, dict) and s_item.get("text"):
                        reasoning_parts.append(str(s_item["text"]))

        content = "\n".join(p for p in text_parts if p).strip()
        if not content and isinstance(data.get("output_text"), str):
            content = data["output_text"].strip()
        if not content and not tool_calls and reasoning_parts:
            joined_reasoning = "\n".join(reasoning_parts).strip()
            if "{" in joined_reasoning and "}" in joined_reasoning:
                content = joined_reasoning

        usage = data.get("usage") or {}
        tokens_used = int(
            usage.get("total_tokens")
            or (int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0))
        )
        logger.info(
            "PACKYAPI[responses] model=%s latency=%dms tokens=%d content_len=%d tool_calls=%d",
            data.get("model", model),
            latency_ms,
            tokens_used,
            len(content),
            len(tool_calls),
        )
        return {
            "content": content,
            "tool_calls": tool_calls,
            "model": data.get("model", model),
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
        }


async def _packy_gemini_chat(
    *,
    origin: str,
    model: str,
    api_key: str,
    timeout_s: float,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    url = f"{origin}/v1beta/models/{model}:generateContent"
    payload = _to_gemini_payload(
        messages,
        temperature=temperature,
        max_tokens=max(int(max_tokens or 4096), 64),
        tools=tools,
    )
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=max(float(timeout_s or 120.0), 10.0))
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    start = time.monotonic()
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async with session.post(url, headers=headers, json=payload) as resp:
            status = resp.status
            body = await resp.text()
        latency_ms = int((time.monotonic() - start) * 1000)
        if status != 200:
            if _is_protocol_unsupported_error(status, body):
                raise _ProtocolUnsupportedError(body[:200])
            raise _format_packy_error(url, model, status, body)

        data = _json.loads(body)
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought"):
                continue
            if "text" in part and part["text"] is not None:
                text_parts.append(str(part["text"]))
            elif isinstance(part.get("functionCall"), dict):
                fc = part["functionCall"]
                tool_calls.append({
                    "id": f"call_{len(tool_calls)}",
                    "name": str(fc.get("name") or ""),
                    "arguments": fc.get("args") if isinstance(fc.get("args"), dict) else {},
                })
        content = "\n".join(p for p in text_parts if p).strip()
        usage = data.get("usageMetadata") or {}
        tokens_used = int(usage.get("totalTokenCount") or 0)
        logger.info(
            "PACKYAPI[gemini] model=%s latency=%dms tokens=%d content_len=%d tool_calls=%d",
            model,
            latency_ms,
            tokens_used,
            len(content),
            len(tool_calls),
        )
        return {
            "content": content,
            "tool_calls": tool_calls,
            "model": data.get("modelVersion", model),
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
        }


class PackyAPIProvider(OpenAICompatibleProviderBase):
    category = ProviderCategory.LLM
    provider_name = "packyapi"
    is_multi_instance = True
    requires_api_key = True
    config_schema = PackyAPIConfig

    async def chat(
        self,
        messages: list[dict[str, Any]],
        credentials: dict,
        config: dict,
        temperature: float = 0.3,
        max_tokens: int = 8192,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cfg = self.config_schema.model_validate(config or {})
        api_key = str(credentials.get("api_key") or "").strip()
        clean_base = _normalize_compat_base_url("PACKYAPI", cfg.base_url)
        origin = _extract_origin(clean_base)
        primary = detect_packy_protocol(cfg.model)

        fallback_order: dict[str, list[str]] = {
            "anthropic": ["anthropic", "openai", "openai-response"],
            "openai-response": ["openai-response", "openai", "anthropic"],
            "gemini": ["gemini", "openai"],
            "openai": ["openai", "openai-response", "anthropic"],
        }
        protocols = fallback_order.get(primary, ["openai", "openai-response", "anthropic"])
        last_exc: Exception | None = None

        for proto in protocols:
            try:
                if proto == "anthropic":
                    return await _packy_anthropic_chat(
                        origin=origin,
                        model=cfg.model,
                        api_key=api_key,
                        timeout_s=cfg.timeout_s,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                    )
                if proto == "openai-response":
                    return await _packy_responses_chat(
                        clean_base=clean_base,
                        model=cfg.model,
                        api_key=api_key,
                        timeout_s=cfg.timeout_s,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        tool_choice=tool_choice,
                    )
                if proto == "gemini":
                    return await _packy_gemini_chat(
                        origin=origin,
                        model=cfg.model,
                        api_key=api_key,
                        timeout_s=cfg.timeout_s,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                    )
                return await openai_compatible_chat(
                    provider_label="PACKYAPI",
                    base_url=clean_base,
                    model=cfg.model,
                    timeout_s=cfg.timeout_s,
                    messages=messages,
                    api_key=api_key,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    tool_choice=tool_choice,
                )
            except _ProtocolUnsupportedError as exc:
                logger.info("PACKYAPI protocol=%s unsupported for model=%s, trying next fallback", proto, cfg.model)
                last_exc = exc
                continue
            except RuntimeError as exc:
                if proto == "openai" and _is_protocol_unsupported_error(400, str(exc)):
                    logger.info("PACKYAPI /chat/completions unsupported for model=%s, trying next fallback", cfg.model)
                    last_exc = exc
                    continue
                raise

        raise RuntimeError(f"PACKYAPI [model={cfg.model}] no supported protocol succeeded: {last_exc}")

    async def test_connection_lightweight(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Zero-token reachability check (GET /models) for periodic background schedulers."""
        return await super().test_connection(credentials, config)

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Verify BOTH /models reachability AND a real native-protocol completion call (manual UI test)."""
        models_res = await super().test_connection(credentials, config)
        if not models_res.success:
            return models_res

        cfg = self.config_schema.model_validate(config or {})
        start = time.monotonic()
        try:
            await self.chat(
                messages=[{"role": "user", "content": "Reply OK"}],
                credentials=credentials,
                config={**cfg.model_dump(), "timeout_s": min(float(cfg.timeout_s or 15.0), 20.0)},
                temperature=0.0,
                max_tokens=256,
            )
            return HealthCheckResult(
                success=True,
                status=ProviderStatus.ACTIVE,
                latency_ms=int((time.monotonic() - start) * 1000),
                rate_limit=models_res.rate_limit,
            )
        except Exception as exc:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=int((time.monotonic() - start) * 1000),
                error=str(exc)[:300],
                rate_limit=models_res.rate_limit,
            )
