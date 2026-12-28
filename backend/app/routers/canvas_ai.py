"""Canvas AI generation — natural language → StrategyRuleDSL via real tenant LLM.

Zero fake fallbacks:
- Validates prompt intent before invoking the LLM (rejects meaningless inputs like "测试").
- Resolves the current tenant's configured LLM from ProviderConfig (PostgreSQL RLS safe).
- Fails closed (HTTP 503 / 502) if no LLM is configured or the upstream LLM call fails.
- Supports ``needs_clarification: true`` when the LLM judges the prompt too vague to synthesize rules.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.security.deps import get_current_tenant_id, parse_tenant_int
from app.security.secret_redactor import redact_secrets
from app.services.dsl_validator import DSLValidator
from app.services.llm_service import create_llm_service_from_env
from app.services.research.report_builder import _extract_json_text
from app.services.research.strategy_drafter import normalize_ai_dsl
from app.services.research.symbol_resolver import resolve_symbol_sync

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/canvas", tags=["canvas-ai"])

_NOISE_PROMPTS = {
    "测试", "test", "testing", "hello", "hi", "你好", "您好", "在吗", "试试",
    "随便", "123", "1234", "123456", "aaa", "asdf", "qwer", "ok", "?", "？",
}

_TRADING_HINTS_RE = re.compile(
    r"(买|卖|做多|做空|入场|出场|止损|止盈|轮动|突破|回调|均线|金叉|死叉|放量|缩量|超卖|超买|动量|反转|网格|定投|趋势|震荡|选股|持仓|仓位|回撤|因子|风控|雷达|操纵|周期|日线|周线|小时|分钟|"
    r"rsi|ema|sma|ma\d+|macd|kdj|atr|boll|bbands|vwap|stop|profit|long|short|buy|sell|breakout|trend|momentum|rebalance|filter|timeframe|"
    r"btc|eth|sol|nvda|aapl|tsla|spy|qqq|a股|美股|港股|沪深|中证|科创|创业|公链|半导体|新能源|算力|蓝筹|\d{6}\.(?:sh|sz)|\d{5}\.hk|[a-z]{2,6}/usdt)",
    re.IGNORECASE,
)

_SYSTEM_PROMPT = """You are a senior quantitative strategy architect. Convert the user's natural-language
trading strategy description into a valid StrategyRuleDSL JSON object (schema_version "2.5").

CRITICAL GUARDRAIL — DO NOT HALLUCINATE STRATEGIES FOR NON-STRATEGY INPUT:
If the user's message is meaningless, random chat, a greeting, a bare test word, or does NOT contain enough
actionable trading intent (and there is no existing strategy being refined), respond ONLY with:
{
  "needs_clarification": true,
  "question": "<concise helpful Chinese question asking for target market/symbol, entry/exit trigger, and risk preference>"
}

Otherwise, respond ONLY with this exact JSON envelope (no prose, no markdown fences, no Python):
{
  "needs_clarification": false,
  "strategy_name": "<concise descriptive Chinese strategy title, <= 24 chars>",
  "rationale": "<2-3 concise Chinese sentences explaining the entry/exit logic and risk design>",
  "dsl": {
    "schema_version": "2.5",
    "timeframe": "1d",
    "symbols": ["BTC/USDT"],
    "entry": { "logic": "AND", "rules": [ { "type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 30 } ] },
    "exit":  { "logic": "AND", "rules": [ { "type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 70 } ] },
    "filters": [],
    "position_sizing": { "position_pct": 0.05 },
    "risk": { "stoploss": -0.05, "max_open_trades": 3, "trailing_stop": false }
  }
}

Allowed indicators: rsi, ema, sma, macd, macd_signal, bb_upper, bb_lower, atr, volume, volume_sma, close, open, high, low.
Allowed rule types:
- indicator_threshold: {"type": "indicator_threshold", "indicator": "...", "params": {"period": 14}, "operator": "<|>|<=|>=|==|!=", "value": 30}
- indicator_cross: {"type": "indicator_cross", "indicator": "close", "params": {}, "cross_indicator": "ema", "cross_params": {"period": 25}, "direction": "crosses_above|crosses_below"}
- Optional filters: {"type": "manipulation_score_filter", "max_score": 0.5}

Rules:
- Faithfully reflect EVERY concrete parameter the user mentions (timeframe, indicators, stop-loss %, max_open_trades, symbols).
- Preserve the resolved multi-market symbol (e.g. BTC/USDT, 300750.SZ, 00700.HK, NVDA) in "symbols".
- MUST include risk.stoploss (negative float e.g. -0.05), risk.max_open_trades (int >= 1), and position_sizing.position_pct (0 < float <= 1).
"""


class CanvasAIGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    symbol: str = "AUTO"
    previous_dsl: dict[str, Any] | None = None
    provider_name: str | None = Field(default=None, max_length=64)
    model_override: str | None = Field(default=None, max_length=128)


def _validate_strategy_prompt(prompt: str, *, has_previous_dsl: bool) -> str | None:
    """Return a clear Chinese error message if the prompt is clearly not a strategy instruction."""
    clean = re.sub(r"\s+", " ", (prompt or "")).strip()
    lower = clean.lower()
    if not clean or lower in _NOISE_PROMPTS or re.fullmatch(r"[\d\W_]+", clean):
        return (
            "请输入具体的交易策略描述（例如标的/市场、入场与出场条件、止损偏好），"
            "例如：「BTC 4小时 EMA7 上穿 EMA25 且放量做多，止损 -5%」或「A股半导体板块轮动，RSI<45 分批介入」。"
        )
    if not has_previous_dsl:
        # Short prompt without any trading/market/indicator keywords
        if len(clean) < 6 and not _TRADING_HINTS_RE.search(clean):
            return (
                "当前输入过于简短且未包含明确的交易逻辑（如标的、指标、买卖条件或风控要求）。"
                "请补充你的入场条件、出场条件或选股方向后再生成。"
            )
        if len(clean) < 12 and not _TRADING_HINTS_RE.search(clean):
            return (
                "未识别到明确的量化交易条件（标的/市场、指标或买卖规则）。"
                "请描述至少一条入场或选股逻辑，例如：「美股 NVDA 日线突破 20 日均线买入，跌破止损 -6%」。"
            )
    return None


@router.post("/ai-generate")
async def ai_generate(
    body: CanvasAIGenerateRequest,
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Generate or refine a StrategyRuleDSL using the tenant's real configured LLM."""
    has_prev = isinstance(body.previous_dsl, dict) and bool(body.previous_dsl)
    prompt_err = _validate_strategy_prompt(body.prompt, has_previous_dsl=has_prev)
    if prompt_err:
        raise HTTPException(status_code=422, detail=prompt_err)

    tenant_id = parse_tenant_int(tenant_raw)
    resolved = resolve_symbol_sync(body.prompt, "all")
    raw_symbol = (body.symbol or "").strip().upper()
    prev_syms = body.previous_dsl.get("symbols") if isinstance(body.previous_dsl, dict) else None
    prev_symbol = str(prev_syms[0]).strip().upper() if isinstance(prev_syms, list) and prev_syms else ""
    if resolved:
        target_symbol = resolved[0]
    elif prev_symbol and raw_symbol in ("", "AUTO", "BTC/USDT"):
        target_symbol = prev_symbol
    elif raw_symbol in ("", "AUTO", "MACRO"):
        target_symbol = "BTC/USDT"
    else:
        target_symbol = raw_symbol

    llm = create_llm_service_from_env(tenant_id=tenant_id)
    prev_block = (
        f"\nExisting Strategy Rules to refine:\n{json.dumps(body.previous_dsl, ensure_ascii=False)}\n"
        if has_prev
        else ""
    )
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Resolved default symbol hint: {target_symbol}{prev_block}\nUser instruction:\n{body.prompt.strip()}",
        },
    ]

    try:
        resp = await llm.chat(
            messages,
            temperature=0.2,
            max_tokens=4096,
            provider_name=body.provider_name or None,
            model_override=body.model_override or None,
        )
    except RuntimeError as exc:
        msg = redact_secrets(str(exc))
        if "No LLM provider configured" in msg:
            raise HTTPException(
                status_code=503,
                detail="尚未配置可用的 AI 大模型密钥，请前往「设置 → 接入配置」绑定 OpenRouter / PackyAPI / DeepSeek 等模型后再使用 AI 策略共创。",
            )
        logger.warning("[canvas-ai] LLM runtime error (tenant=%s): %s", tenant_id, msg)
        raise HTTPException(status_code=502, detail=f"AI 大模型调用失败：{msg[:220]}")
    except Exception as exc:
        msg = redact_secrets(str(exc))
        logger.warning("[canvas-ai] LLM call failed (tenant=%s): %s", tenant_id, msg)
        raise HTTPException(status_code=502, detail=f"AI 大模型调用异常：{msg[:220]}")

    try:
        content = _extract_json_text(resp.content)
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response is not a JSON object")
    except Exception as exc:
        logger.warning("[canvas-ai] Invalid JSON from LLM (%s/%s): %s", resp.provider, resp.model, exc)
        raise HTTPException(
            status_code=502,
            detail=f"大模型（{resp.provider} / {resp.model}）返回格式无法解析为策略 JSON，请换更清晰的策略描述或切换模型重试。",
        )

    if parsed.get("needs_clarification") is True:
        question = str(parsed.get("question") or "").strip() or (
            "你的描述还缺少明确的交易信号或目标市场，请补充想交易的标的、入场条件和止损偏好。"
        )
        return {
            "needs_clarification": True,
            "question": question,
            "dsl": None,
            "valid": False,
            "error_count": 0,
            "warning_count": 0,
            "errors": [],
            "warnings": [],
            "provider": resp.provider,
            "model": resp.model,
            "latency_ms": round(float(resp.latency_ms or 0)),
            "llm_error": None,
        }

    raw_dsl = parsed.get("dsl") if isinstance(parsed.get("dsl"), dict) else parsed
    rule_dsl = normalize_ai_dsl(raw_dsl, target_symbol, str(raw_dsl.get("timeframe") or "1d"))
    validation = DSLValidator().validate(rule_dsl)

    return {
        "needs_clarification": False,
        "question": None,
        "suggested_name": str(parsed.get("strategy_name") or "").strip() or None,
        "rationale": str(parsed.get("rationale") or "").strip() or None,
        "dsl": rule_dsl,
        "valid": validation.valid,
        "error_count": validation.error_count,
        "warning_count": validation.warning_count,
        "errors": [
            {"code": e.code, "path": e.path, "message": e.message, "severity": e.severity}
            for e in validation.errors
        ],
        "warnings": [
            {"code": w.code, "path": w.path, "message": w.message, "severity": w.severity}
            for w in validation.warnings
        ],
        "provider": resp.provider,
        "model": resp.model,
        "latency_ms": round(float(resp.latency_ms or 0)),
        "llm_error": None,
    }
