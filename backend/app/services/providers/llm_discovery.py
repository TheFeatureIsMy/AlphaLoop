"""LLM model auto-discovery & PackyAPI (New-API) zero-AK login provisioning.

Supports:
- Universal OpenAI-compatible `/models` discovery (PackyAPI, OpenRouter, DeepSeek, OpenAI, etc.)
- OpenRouter rich metadata parsing (context_length, pricing)
- PackyAPI `/api/pricing` enrichment (groups, ratios) and New-API account login ->
  automatic token fetch/creation (`/api/user/login` + `/api/token/`) without storing passwords.
"""
from __future__ import annotations

import ipaddress
import json as _json
import logging
from typing import Any
from urllib.parse import urljoin, urlparse

import aiohttp

from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)

_LOCAL_ONLY_PROVIDERS = frozenset({"ollama", "local_bridge"})
_PACKYAPI_ALLOWED_SUFFIXES = ("packyapi.com", "packyapi.ai", "packycode.com")


def validate_external_base_url(
    base_url: str,
    provider_name: str,
    *,
    require_packyapi_domain: bool = False,
) -> str:
    """Validate an outbound LLM base URL against SSRF / credential-exfiltration attacks."""
    raw = (base_url or "").strip()
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower()
    pname = (provider_name or "").strip().lower()

    if not host:
        raise ValueError("Base URL 缺少合法域名")

    allow_local = pname in _LOCAL_ONLY_PROVIDERS and not require_packyapi_domain
    if scheme not in ("https", "http") or (scheme == "http" and not allow_local):
        raise ValueError("外部模型接口仅允许使用 HTTPS 协议")

    if require_packyapi_domain:
        if not any(host == suf or host.endswith(f".{suf}") for suf in _PACKYAPI_ALLOWED_SUFFIXES):
            raise ValueError(
                "PackyAPI 账号一键登录仅允许连接官方域名（packyapi.com / packyapi.ai / packycode.com）"
            )

    if not allow_local:
        if host in ("localhost", "0.0.0.0") or host.endswith((".local", ".internal", ".localhost")):
            raise ValueError("禁止连接本地或内网保留地址")
        if "." not in host:
            raise ValueError("禁止连接内网单段主机名")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
                or str(ip).startswith("100.100.")  # Aliyun ECS metadata range
            ):
                raise ValueError("禁止连接私有网络、回环或云元数据 IP 地址")

    return raw

_DEFAULT_BASE_URLS: dict[str, str] = {
    "packyapi": "https://www.packyapi.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "xai": "https://api.x.ai/v1",
    "moonshot": "https://api.moonshot.cn/v1",
    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
}

_RECOMMENDED_PATTERNS: tuple[str, ...] = (
    "claude-sonnet-5-5",
    "claude-sonnet-5",
    "claude-sonnet-4-6",
    "claude-sonnet-4",
    "claude-3-7-sonnet",
    "claude-3.7-sonnet",
    "claude-3-5-sonnet",
    "claude-3.5-sonnet",
    "claude-opus-5",
    "claude-opus-4",
    "gpt-6.2-astra",
    "gpt-6.1-sol",
    "gpt-6-sol",
    "gpt-4.1",
    "gpt-4o",
    "o3-mini",
    "gemini-3.8-flash",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "kimi-k3",
    "deepseek-reasoner",
    "deepseek-r1",
    "deepseek-chat",
    "deepseek-v3",
)


def normalize_origin(base_url: str) -> str:
    """Return scheme://host[:port] from an API base URL."""
    raw = (base_url or "").strip()
    if not raw:
        return "https://www.packyapi.com"
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if not parsed.netloc:
        return "https://www.packyapi.com"
    return f"{parsed.scheme}://{parsed.netloc}"


def normalize_v1_base_url(provider_name: str, base_url: str) -> str:
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return _DEFAULT_BASE_URLS.get(provider_name.lower(), "https://api.openai.com/v1")
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    if provider_name.lower() == "packyapi" and not raw.endswith("/v1"):
        parsed = urlparse(raw)
        if parsed.path in ("", "/"):
            raw = f"{raw}/v1"
    return raw


def _is_recommended(model_id: str) -> tuple[bool, int]:
    low = model_id.lower()
    for idx, pat in enumerate(_RECOMMENDED_PATTERNS):
        if pat in low:
            return True, idx
    return False, 999


def _normalize_sk(raw_key: str) -> str:
    key = (raw_key or "").strip()
    if not key:
        return ""
    return key if key.startswith("sk-") else f"sk-{key}"


def _parse_models_payload(payload: Any) -> list[dict[str, Any]]:
    raw_list: list[Any] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            raw_list = payload["data"]
        elif isinstance(payload.get("models"), list):
            raw_list = payload["models"]
    elif isinstance(payload, list):
        raw_list = payload

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_list:
        if isinstance(item, str):
            mid = item.strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            rec, rank = _is_recommended(mid)
            out.append({
                "id": mid,
                "name": mid,
                "owned_by": "",
                "context_length": None,
                "groups": [],
                "recommended": rec,
                "_rank": rank,
            })
            continue
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or item.get("model_name") or item.get("name") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        rec, rank = _is_recommended(mid)
        ctx = item.get("context_length") or item.get("max_context_length")
        try:
            ctx_int = int(ctx) if ctx is not None else None
        except (TypeError, ValueError):
            ctx_int = None
        groups = item.get("enable_groups") or item.get("supported_groups") or []
        if not isinstance(groups, list):
            groups = []
        endpoint_types = item.get("supported_endpoint_types") or []
        if not isinstance(endpoint_types, list):
            endpoint_types = []
        out.append({
            "id": mid,
            "name": str(item.get("name") or mid),
            "owned_by": str(item.get("owned_by") or item.get("vendor") or ""),
            "context_length": ctx_int,
            "groups": [str(g) for g in groups if g],
            "supported_endpoint_types": [str(e) for e in endpoint_types if e],
            "recommended": rec,
            "_rank": rank,
        })
    return out


async def fetch_llm_models(
    *,
    provider_name: str,
    base_url: str = "",
    api_key: str = "",
    timeout_s: float = 12.0,
) -> dict[str, Any]:
    """Fetch available models from an OpenAI-compatible provider (plus PackyAPI /api/pricing)."""
    pname = (provider_name or "openai").strip().lower()
    resolved_base = validate_external_base_url(
        normalize_v1_base_url(pname, base_url),
        pname,
        require_packyapi_domain=False,
    )
    origin = normalize_origin(resolved_base)
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    models: list[dict[str, Any]] = []
    groups_found: list[str] = []
    source = "models_endpoint"
    last_err = ""

    timeout = aiohttp.ClientTimeout(total=timeout_s)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        # 1. Standard OpenAI-compatible GET {base_url}/models
        try:
            async with session.get(f"{resolved_base}/models", headers=headers) as resp:
                if resp.status < 400:
                    data, _ = await _read_json_safe(resp)
                    if data is not None:
                        models = _parse_models_payload(data)
                    else:
                        last_err = f"HTTP {resp.status}: 上游 /models 返回非 JSON"
                else:
                    body = (await resp.text())[:180]
                    last_err = f"HTTP {resp.status}: {body}"
        except Exception as exc:
            last_err = str(exc)[:180]

        # 2. For PackyAPI (New-API), fetch /api/pricing to enrich groups or fallback if key not entered yet
        if pname == "packyapi":
            pricing_origins = list(dict.fromkeys([origin, _PACKYAPI_CONSOLE_ORIGIN]))
            for p_origin in pricing_origins:
                try:
                    async with session.get(f"{p_origin}/api/pricing", headers=headers) as resp:
                        if resp.status >= 400:
                            continue
                        pdata, _ = await _read_json_safe(resp)
                        if not isinstance(pdata, dict):
                            continue
                        raw_data = pdata.get("data")
                        if isinstance(pdata.get("group_ratio"), dict):
                            groups_found = list(pdata["group_ratio"].keys())
                        elif isinstance(raw_data, dict) and isinstance(raw_data.get("group_ratio"), dict):
                            groups_found = list(raw_data["group_ratio"].keys())

                        pricing_models: list[dict[str, Any]] = []
                        if isinstance(raw_data, list):
                            pricing_models = _parse_models_payload(raw_data)
                        elif isinstance(raw_data, dict):
                            ratios = raw_data.get("model_ratio") or raw_data.get("model_price") or {}
                            if isinstance(ratios, dict):
                                pricing_models = _parse_models_payload(list(ratios.keys()))

                        if not models and pricing_models:
                            models = pricing_models
                            source = "pricing_catalog"
                        elif models and pricing_models:
                            by_id = {m["id"]: m for m in pricing_models}
                            for m in models:
                                enriched = by_id.get(m["id"])
                                if enriched and enriched.get("groups") and not m.get("groups"):
                                    m["groups"] = enriched["groups"]
                        break
                except Exception as exc:
                    logger.debug("PackyAPI /api/pricing probe skipped for %s: %s", p_origin, exc)

    models.sort(key=lambda m: (m["_rank"], m["id"].lower()))
    clean_models = [{k: v for k, v in m.items() if k != "_rank"} for m in models]
    recommended_default = clean_models[0]["id"] if clean_models else ""

    return {
        "provider_name": pname,
        "base_url": resolved_base,
        "models": clean_models,
        "total": len(clean_models),
        "recommended_default": recommended_default,
        "groups": groups_found,
        "source": source,
        "warning": "" if clean_models else (last_err or "未能从上游拉取到模型列表，请检查 Base URL 或 API Key"),
    }


_PACKYAPI_CONSOLE_ORIGIN = "https://www.packyapi.com"


async def _read_json_safe(resp: aiohttp.ClientResponse) -> tuple[Any, str]:
    """Read response text and parse JSON without leaking raw JSONDecodeError."""
    raw = await resp.text()
    stripped = (raw or "").strip()
    if not stripped:
        return None, ""
    try:
        return _json.loads(stripped), stripped
    except ValueError:
        return None, stripped


async def _post_packyapi_json(
    session: aiohttp.ClientSession,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    max_redirects: int = 2,
) -> tuple[int, Any, str, str]:
    """POST JSON to PackyAPI, following redirects ONLY to validated official PackyAPI domains."""
    current_url = url
    for _ in range(max_redirects + 1):
        async with session.post(
            current_url,
            json=payload,
            headers=headers,
            allow_redirects=False,
        ) as resp:
            status = resp.status
            location = resp.headers.get("Location") or ""
            if status in (301, 302, 303, 307, 308) and location:
                next_url = urljoin(current_url, location)
                validate_external_base_url(next_url, "packyapi", require_packyapi_domain=True)
                current_url = next_url
                continue
            parsed, raw = await _read_json_safe(resp)
            return status, parsed, raw, current_url
    return 310, None, "Too many redirects", current_url


async def packyapi_login_and_provision(
    *,
    username: str,
    password: str,
    base_url: str = "https://www.packyapi.com/v1",
    group: str = "default",
    token_name: str = "AlphaLoop Auto",
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Authenticate against PackyAPI (New-API) and auto-provision an API key + live model list.

    Passwords are used strictly in-memory for the single login request and never persisted.
    """
    resolved_base = validate_external_base_url(
        normalize_v1_base_url("packyapi", base_url),
        "packyapi",
        require_packyapi_domain=True,
    )
    inferred_origin = normalize_origin(resolved_base)
    # api-slb.packyapi.com is an inference-only SLB node; www.packyapi.ai may redirect/serve landing HTML.
    # Always route console account auth through www.packyapi.com when an SLB/brand host is selected.
    inferred_host = (urlparse(inferred_origin).hostname or "").lower()
    console_origin = (
        _PACKYAPI_CONSOLE_ORIGIN
        if inferred_host.startswith("api-slb.") or inferred_host.endswith("packyapi.ai")
        else inferred_origin
    )
    clean_group = (group or "default").strip() or "default"

    timeout = aiohttp.ClientTimeout(total=timeout_s)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    jar = aiohttp.CookieJar(unsafe=True)

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, cookie_jar=jar) as session:
        # Step 1: Login to PackyAPI New-API session (follows redirects only across official PackyAPI domains)
        login_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "AlphaLoop/2.5 (PackyAPI Client)",
        }
        status, login_data, raw_body, final_login_url = await _post_packyapi_json(
            session,
            f"{console_origin}/api/user/login",
            {"username": username.strip(), "password": password},
            login_headers,
        )
        console_origin = normalize_origin(final_login_url)

        if not isinstance(login_data, dict):
            snippet_low = raw_body[:400].lower()
            if (
                status in (403, 503)
                or "cloudflare" in snippet_low
                or "turnstile" in snippet_low
                or "just a moment" in snippet_low
                or "<html" in snippet_low
            ):
                raise ValueError(
                    f"PackyAPI 控制台启用了人机验证或防火墙保护（HTTP {status}），暂不支持服务端代登。"
                    "请点击右上角「打开控制台」复制一个 sk-... 令牌填入下方 API Key，填完即可一键自动拉取全部可用模型与分组。"
                )
            raise ValueError(
                f"PackyAPI 登录接口返回非 JSON 响应（HTTP {status}），请改用控制台复制的 sk-... 令牌填入下方 API Key。"
            )

        if status >= 400 or not login_data.get("success"):
            msg = str(login_data.get("message") or f"HTTP {status}")
            if "turnstile" in msg.lower() or "验证码" in msg or "captcha" in msg.lower():
                raise ValueError(
                    f"PackyAPI 登录需要完成人机验证码（{msg}）。请点击右上角「打开控制台」复制 sk-... 令牌填入下方 API Key，填完即可自动拉取全部模型。"
                )
            raise ValueError(
                f"PackyAPI 账号登录失败：{msg}（若你是 GitHub/第三方免密登录账号，请直接复制控制台令牌粘贴到下方 API Key）"
            )

        user_obj = login_data.get("data") or {}
        user_id = user_obj.get("id")
        if user_id is None:
            raise ValueError("PackyAPI 登录返回缺少用户 ID，请改用 API Key 接入")

        auth_headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "New-Api-User": str(user_id),
            "User-Agent": "AlphaLoop/2.5 (PackyAPI Client)",
        }

        async def _list_tokens() -> list[dict[str, Any]]:
            async with session.get(f"{console_origin}/api/token/?p=0&size=20", headers=auth_headers) as tok_resp:
                if tok_resp.status >= 400:
                    return []
                tdata, _ = await _read_json_safe(tok_resp)
                if not isinstance(tdata, dict) or not tdata.get("success"):
                    return []
                inner = tdata.get("data")
                if isinstance(inner, list):
                    return [t for t in inner if isinstance(t, dict)]
                if isinstance(inner, dict) and isinstance(inner.get("items"), list):
                    return [t for t in inner["items"] if isinstance(t, dict)]
                return []

        def _pick_token(tokens: list[dict[str, Any]]) -> dict[str, Any] | None:
            active = [t for t in tokens if int(t.get("status") or 0) == 1 and str(t.get("key") or "").strip()]
            # 1. Exact AlphaLoop token in requested group
            for t in active:
                if str(t.get("name") or "") == token_name and (str(t.get("group") or "default") == clean_group):
                    return t
            # 2. Any active token in requested group
            for t in active:
                if str(t.get("group") or "default") == clean_group:
                    return t
            # 3. Any active token at all
            return active[0] if active else None

        tokens = await _list_tokens()
        chosen = _pick_token(tokens)
        created_new = False

        # Step 2: Auto-create an AlphaLoop token if none active
        if chosen is None:
            payload = {
                "name": token_name,
                "remain_quota": 0,
                "unlimited_quota": True,
                "expired_time": -1,
                "group": clean_group,
                "model_limits_enabled": False,
                "model_limits": "",
                "allow_ips": "",
            }
            c_status, cdata, _, _ = await _post_packyapi_json(
                session,
                f"{console_origin}/api/token/",
                payload,
                auth_headers,
            )
            if c_status >= 400 or not isinstance(cdata, dict) or not cdata.get("success"):
                msg = cdata.get("message") if isinstance(cdata, dict) else f"HTTP {c_status}"
                raise ValueError(f"PackyAPI 自动创建令牌失败：{msg}")
            created_new = True
            tokens = await _list_tokens()
            chosen = _pick_token(tokens)

        if chosen is None or not str(chosen.get("key") or "").strip():
            raise ValueError("已登录 PackyAPI，但未能读取到可用令牌，请在 PackyAPI 控制台手动创建一次令牌")

        api_key = _normalize_sk(str(chosen["key"]))
        resolved_group = str(chosen.get("group") or clean_group)
        resolved_token_name = str(chosen.get("name") or token_name)

    # Step 3: Auto-fetch live model list with the provisioned token
    catalog = await fetch_llm_models(
        provider_name="packyapi",
        base_url=resolved_base,
        api_key=api_key,
        timeout_s=timeout_s,
    )

    return {
        "api_key": api_key,
        "base_url": resolved_base,
        "group": resolved_group,
        "token_name": resolved_token_name,
        "created_new_token": created_new,
        "user_id": user_id,
        "username": str(user_obj.get("username") or username.strip()),
        "models": catalog["models"],
        "total_models": catalog["total"],
        "recommended_default": catalog["recommended_default"] or "claude-sonnet-4-20250514",
        "groups": catalog["groups"],
    }
