"""OKX v5 CEX adapter — official REST v5 authenticated client (Spot & Perpetual SWAP).

Reference: https://www.okx.com/docs-v5/zh/
- Authentication: OK-ACCESS-KEY, OK-ACCESS-SIGN (Base64 HMAC-SHA256),
  OK-ACCESS-TIMESTAMP (UTC ISO-8601 ms), OK-ACCESS-PASSPHRASE.
- Simulated trading: same domain (https://www.okx.com) with header
  ``x-simulated-trading: 1`` and a dedicated Demo API Key.
- Safety: withdrawal & fund-transfer endpoints are strictly prohibited.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Any, Literal
from urllib.parse import urlencode

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    RateLimitInfo,
    published_number,
)
from app.services.system_trust import client_ssl_context

OKX_ALLOWED_HOSTS = (
    "www.okx.com",
    "aws.okx.com",
    "my.okx.com",
    "app.okx.com",
    "eea.okx.com",
)

ACCT_LV_LABELS: dict[str, str] = {
    "1": "现货模式 (Simple)",
    "2": "单币种保证金 (Single-Currency Margin)",
    "3": "跨币种保证金 (Multi-Currency Margin)",
    "4": "组合保证金 (Portfolio Margin)",
}

POS_MODE_LABELS: dict[str, str] = {
    "long_short_mode": "双向持仓 (开平仓模式)",
    "net_mode": "单向持仓 (买卖模式)",
}

OKX_ERROR_HINTS: dict[str, str] = {
    "50101": "API Key 与当前环境不匹配（50101）：实盘 Key 请配置 mode=live，模拟盘 Key 请在 OKX 模拟交易页单独创建并配置 mode=demo。",
    "50110": "服务器出口 IP 不在 OKX API 白名单内（50110），请在 OKX API 设置中添加服务器 IP。",
    "50111": "无效的 OK-ACCESS-KEY（50111），请核对 API Key 是否完整或已被删除。",
    "50112": "时间戳无效（50112），服务器时间与 OKX 偏差超过 30 秒。",
    "50113": "签名验证失败（50113），请核对 API Secret 是否正确且无首尾空格。",
    "50119": "API Key 不存在（50119）。",
    "50120": "Passphrase 不匹配（50120），请核对创建 API 时设置的密码。",
    "50125": "Passphrase 格式错误（50125）。",
    "51000": "委托参数错误（51000），请检查交易对、数量步长或双向持仓 posSide。",
    "51006": "委托价格超出限价区间（51006）。",
    "51008": "交易账户余额/保证金不足（51008）：如资金在「资金账户」，请先在 OKX 划转至「交易账户」。",
    "51010": "当前账户模式不支持此委托（51010），请确认账户模式(acctLv)与交易模式(tdMode)。",
    "51020": "委托数量低于该交易对最小下单量（51020）。",
    "51121": "委托数量须为合约张数步长(lotSz)的整数倍（51121）。",
}

_PROHIBITED_PATH_FRAGMENTS = (
    "withdrawal",
    "transfer",
    "saving",
    "lending",
    "subaccount/set-transfer",
    "deposit-address",
)

# Short-lived in-memory instrument spec cache: (base_url, inst_id) -> (ts, spec)
_INSTRUMENT_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_INSTRUMENT_TTL_S = 300.0


class OKXConfig(BaseModel):
    mode: Literal["live", "demo"] = Field(default="live")
    base_url: str = Field(default="https://www.okx.com")
    td_mode: Literal["cash", "cross", "isolated"] = Field(default="cash")
    timeout_s: float = Field(default=10.0)


def okx_timestamp() -> str:
    """UTC ISO-8601 timestamp with millisecond precision required by OKX v5."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sign_okx_request(
    timestamp: str,
    method: str,
    request_path: str,
    body: str,
    api_secret: str,
) -> str:
    """Compute OK-ACCESS-SIGN: Base64(HMAC-SHA256(ts + METHOD + path + body, secret))."""
    prehash = f"{timestamp}{method.upper()}{request_path}{body or ''}"
    mac = hmac.new(
        api_secret.encode("utf-8"),
        prehash.encode("utf-8"),
        hashlib.sha256,
    )
    return base64.b64encode(mac.digest()).decode("utf-8")


def _extract_credentials(credentials: dict | None) -> tuple[str, str, str]:
    creds = credentials or {}
    api_key = str(creds.get("api_key") or "").strip()
    api_secret = str(creds.get("api_secret") or creds.get("secret") or "").strip()
    passphrase = str(creds.get("passphrase") or "").strip()
    return api_key, api_secret, passphrase


def _guard_okx_path(path: str) -> None:
    lower = path.lower()
    for bad in _PROHIBITED_PATH_FRAGMENTS:
        if bad in lower:
            raise ValueError(f"OKX endpoint '{path}' is prohibited by safety policy (no withdrawal/transfer)")


def _format_okx_error(code: str, msg: str) -> str:
    code_s = str(code or "").strip()
    hint = OKX_ERROR_HINTS.get(code_s)
    if hint:
        return f"{hint}（原始信息：{msg}）" if msg else hint
    return f"OKX API error {code_s}: {msg or 'unknown error'}"


def normalize_okx_inst_id(symbol: str) -> tuple[str, str]:
    """Normalize symbol to OKX v5 (instId, instType).

    Examples:
      BTC/USDT        -> ("BTC-USDT", "SPOT")
      BTC-USDT        -> ("BTC-USDT", "SPOT")
      BTCUSDT         -> ("BTC-USDT", "SPOT")
      BTC/USDT:USDT   -> ("BTC-USDT-SWAP", "SWAP")
      BTC-USDT-SWAP   -> ("BTC-USDT-SWAP", "SWAP")
      ETH-USD-SWAP    -> ("ETH-USD-SWAP", "SWAP")
    """
    raw = (symbol or "").strip().upper()
    if not raw:
        raise ValueError("symbol is required")

    if raw.endswith("-SWAP"):
        return raw, "SWAP"
    if ":" in raw:
        left = raw.split(":", 1)[0].replace("/", "-")
        return f"{left}-SWAP", "SWAP"
    if "-FUTURES" in raw:
        return raw, "FUTURES"
    if "/" in raw:
        base, quote = raw.split("/", 1)
        return f"{base}-{quote}", "SPOT"
    if "-" in raw:
        parts = raw.split("-")
        if len(parts) >= 3 and parts[2].isdigit():
            return raw, "FUTURES"
        return raw, "SPOT"

    for quote in ("USDT", "USDC", "USD", "BTC", "ETH"):
        if raw.endswith(quote) and len(raw) > len(quote):
            return f"{raw[:-len(quote)]}-{quote}", "SPOT"
    return f"{raw}-USDT", "SPOT"


def _quantize_step(value: float, step_str: str | None) -> str:
    """Floor-round value to an exact multiple of OKX lotSz / tickSz using Decimal."""
    dec_val = Decimal(str(value))
    if not step_str:
        return format(dec_val.normalize(), "f")
    step = Decimal(str(step_str))
    if step <= 0:
        return format(dec_val.normalize(), "f")
    units = (dec_val / step).to_integral_value(rounding=ROUND_DOWN)
    quantized = units * step
    # Match step precision without trailing scientific notation
    s = format(quantized, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _okx_state_to_unified(state: str) -> str:
    mapping = {
        "live": "open",
        "partially_filled": "partially_filled",
        "filled": "filled",
        "canceled": "canceled",
        "mmp_canceled": "canceled",
    }
    return mapping.get((state or "").lower(), (state or "unknown").lower())


class OKXProvider:
    """OKX v5 CEX adapter (Unified Account Spot & Perpetual SWAP, Live & Demo)."""

    category = ProviderCategory.CEX
    provider_name = "okx"
    is_multi_instance = False
    config_schema = OKXConfig

    def _build_headers(
        self,
        *,
        method: str,
        request_path: str,
        body_str: str,
        credentials: dict | None,
        cfg: OKXConfig,
    ) -> dict[str, str]:
        api_key, api_secret, passphrase = _extract_credentials(credentials)
        ts = okx_timestamp()
        sig = sign_okx_request(ts, method, request_path, body_str, api_secret)
        headers = {
            "OK-ACCESS-KEY": api_key,
            "OK-ACCESS-SIGN": sig,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": passphrase,
            "Content-Type": "application/json",
            "User-Agent": "AlphaLoop/2.5",
        }
        if cfg.mode == "demo":
            headers["x-simulated-trading"] = "1"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        credentials: dict | None,
        config: dict | None,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        signed: bool = True,
    ) -> dict[str, Any]:
        _guard_okx_path(path)
        cfg = self.config_schema.model_validate(config or {})
        base = cfg.base_url.rstrip("/")

        request_path = path
        if params:
            clean_params = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean_params:
                request_path = f"{path}?{urlencode(clean_params)}"

        body_str = json.dumps(payload, separators=(",", ":")) if payload is not None else ""
        if signed:
            api_key, api_secret, passphrase = _extract_credentials(credentials)
            if not (api_key and api_secret and passphrase):
                raise ValueError("OKX API 必须同时配置 API Key、API Secret 与 Passphrase")
            headers = self._build_headers(
                method=method,
                request_path=request_path,
                body_str=body_str,
                credentials=credentials,
                cfg=cfg,
            )
        else:
            headers = {"Content-Type": "application/json", "User-Agent": "AlphaLoop/2.5"}

        url = f"{base}{request_path}"
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            req_kwargs: dict[str, Any] = {"headers": headers}
            if method.upper() != "GET" and body_str:
                req_kwargs["data"] = body_str
            async with session.request(method.upper(), url, **req_kwargs) as resp:
                raw_text = await resp.text()
                try:
                    data = json.loads(raw_text) if raw_text else {}
                except Exception:
                    data = {}

                if resp.status >= 400:
                    err_code = str(data.get("code") or resp.status)
                    err_msg = str(data.get("msg") or raw_text[:180])
                    raise RuntimeError(_format_okx_error(err_code, err_msg))

                code = str(data.get("code", "0"))
                if code != "0":
                    # Order/cancel endpoints often put specific rejection inside data[0].sCode/sMsg
                    inner = (data.get("data") or [{}])[0] if isinstance(data.get("data"), list) and data.get("data") else {}
                    s_code = str(inner.get("sCode") or code)
                    s_msg = str(inner.get("sMsg") or data.get("msg") or "")
                    raise RuntimeError(_format_okx_error(s_code, s_msg))
                return data

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Verify OKX connectivity: uses signed /api/v5/account/config when keys are supplied."""
        cfg = self.config_schema.model_validate(config or {})
        api_key, api_secret, passphrase = _extract_credentials(credentials)
        has_any_cred = bool(api_key or api_secret or passphrase)
        has_all_cred = bool(api_key and api_secret and passphrase)

        if has_any_cred and not has_all_cred:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error="OKX API 必须同时填写 API Key、API Secret 与 Passphrase",
            )

        base = cfg.base_url.rstrip("/")
        path = "/api/v5/account/config" if has_all_cred else "/api/v5/public/time"
        url = f"{base}{path}"
        headers = (
            self._build_headers(
                method="GET",
                request_path=path,
                body_str="",
                credentials=credentials,
                cfg=cfg,
            )
            if has_all_cred
            else {"User-Agent": "AlphaLoop/2.5"}
        )

        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        start = time.monotonic()
        try:
            connector = aiohttp.TCPConnector(ssl=client_ssl_context())
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.get(url, headers=headers) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    raw_text = await resp.text() if hasattr(resp, "text") else ""
                    if not isinstance(raw_text, str):
                        raw_text = ""
                    body: dict[str, Any] = {}
                    if raw_text:
                        try:
                            parsed = json.loads(raw_text)
                            if isinstance(parsed, dict):
                                body = parsed
                        except Exception:
                            body = {}

                    if resp.status == 200:
                        code = str(body.get("code", "0"))
                        if code != "0":
                            return HealthCheckResult(
                                success=False,
                                status=ProviderStatus.INACTIVE if code.startswith("501") else ProviderStatus.ERROR,
                                latency_ms=latency,
                                error=_format_okx_error(code, str(body.get("msg") or "")),
                            )
                        return HealthCheckResult(
                            success=True,
                            status=ProviderStatus.ACTIVE,
                            latency_ms=latency,
                            rate_limit=None,
                        )

                    err_code = str(body.get("code") or "")
                    err_msg = str(body.get("msg") or raw_text[:140])
                    err = _format_okx_error(err_code, err_msg) if err_code else f"HTTP {resp.status}: {err_msg}"
                    status = (
                        ProviderStatus.INACTIVE
                        if resp.status in (401, 403) else ProviderStatus.ERROR
                    )
                    return HealthCheckResult(
                        success=False,
                        status=status,
                        latency_ms=latency,
                        error=err,
                    )
        except Exception as exc:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error=str(exc)[:220],
            )

    async def get_account_config(self, credentials: dict, config: dict) -> dict[str, Any]:
        """GET /api/v5/account/config — returns acctLv, posMode, perm, ip, label."""
        raw = await self._request("GET", "/api/v5/account/config", credentials, config)
        row = (raw.get("data") or [{}])[0]
        acct_lv = str(row.get("acctLv") or "2")
        pos_mode = str(row.get("posMode") or "net_mode")
        perm_raw = str(row.get("perm") or "")
        perms = [p.strip() for p in perm_raw.split(",") if p.strip()]
        return {
            "acct_lv": acct_lv,
            "acct_lv_label": ACCT_LV_LABELS.get(acct_lv, f"模式 {acct_lv}"),
            "pos_mode": pos_mode,
            "pos_mode_label": POS_MODE_LABELS.get(pos_mode, pos_mode),
            "perm": perm_raw,
            "has_trade_perm": "trade" in perms,
            "has_withdraw_perm": "withdraw" in perms,
            "ip_whitelist": str(row.get("ip") or ""),
            "label": str(row.get("label") or ""),
            "level": str(row.get("level") or ""),
            "auto_loan": bool(row.get("autoLoan", False)),
        }

    async def get_funding_balances(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        """GET /api/v5/asset/balances — read-only Funding Account balances."""
        try:
            raw = await self._request("GET", "/api/v5/asset/balances", credentials, config)
        except Exception:
            return []
        rows = raw.get("data") or []
        out: list[dict[str, Any]] = []
        for item in rows:
            bal = float(item.get("bal") or 0)
            if bal <= 0:
                continue
            out.append({
                "ccy": str(item.get("ccy") or ""),
                "bal": bal,
                "avail_bal": float(item.get("availBal") or 0),
                "frozen_bal": float(item.get("frozenBal") or 0),
            })
        return out

    async def get_account(self, credentials: dict, config: dict) -> dict[str, Any]:
        """Unified BrokerAccountSummary + OKX Trading/Funding account details."""
        cfg = self.config_schema.model_validate(config or {})
        bal_raw, acc_cfg, funding_assets = await asyncio.gather(
            self._request("GET", "/api/v5/account/balance", credentials, config),
            self.get_account_config(credentials, config),
            self.get_funding_balances(credentials, config),
        )
        b = (bal_raw.get("data") or [{}])[0]
        total_eq = float(b.get("totalEq") or 0)
        avail_eq = float(b.get("adjEq") or b.get("totalEq") or 0)

        trading_assets: list[dict[str, Any]] = []
        usdt_avail = 0.0
        for d in b.get("details") or []:
            eq = float(d.get("eq") or 0)
            cash_bal = float(d.get("cashBal") or 0)
            if eq == 0 and cash_bal == 0:
                continue
            ccy = str(d.get("ccy") or "")
            avail = float(d.get("availBal") or d.get("availEq") or 0)
            eq_usd = float(d.get("eqUsd") or 0)
            if ccy.upper() == "USDT":
                usdt_avail = avail
            trading_assets.append({
                "ccy": ccy,
                "eq": eq,
                "avail_bal": avail,
                "cash_bal": cash_bal,
                "eq_usd": round(eq_usd, 4),
            })

        funding_usdt = sum(
            float(a["avail_bal"]) for a in funding_assets if a["ccy"].upper() in ("USDT", "USDC")
        )
        return {
            "provider": self.provider_name,
            "mode": cfg.mode,
            "account_id": acc_cfg.get("label") or f"OKX-{cfg.mode.upper()}",
            "currency": "USD",
            "equity": round(total_eq, 6),
            "cash": round(usdt_avail, 6),
            "buying_power": round(avail_eq if avail_eq > 0 else usdt_avail, 6),
            "status": "ACTIVE",
            "acct_lv": acc_cfg["acct_lv"],
            "acct_lv_label": acc_cfg["acct_lv_label"],
            "pos_mode": acc_cfg["pos_mode"],
            "pos_mode_label": acc_cfg["pos_mode_label"],
            "perm": acc_cfg["perm"],
            "has_trade_perm": acc_cfg["has_trade_perm"],
            "has_withdraw_perm": acc_cfg["has_withdraw_perm"],
            "ip_whitelist": acc_cfg["ip_whitelist"],
            "trading_assets": trading_assets[:12],
            "funding_assets": funding_assets[:12],
            "funding_usdt": round(funding_usdt, 4),
        }

    async def list_positions(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        """GET /api/v5/account/positions — open SWAP / FUTURES / MARGIN positions."""
        raw = await self._request("GET", "/api/v5/account/positions", credentials, config)
        rows = raw.get("data") or []
        out: list[dict[str, Any]] = []
        for r in rows:
            pos_qty = float(r.get("pos") or 0)
            if pos_qty == 0:
                continue
            pos_side = str(r.get("posSide") or "net").lower()
            side = "short" if (pos_side == "short" or pos_qty < 0) else "long"
            out.append({
                "provider": self.provider_name,
                "symbol": str(r.get("instId") or ""),
                "side": side,
                "pos_side": pos_side,
                "mgn_mode": str(r.get("mgnMode") or ""),
                "lever": float(r.get("lever") or 1),
                "qty": abs(pos_qty),
                "avg_entry_price": float(r.get("avgPx") or 0),
                "current_price": published_number(r.get("markPx") or r.get("last")),
                "liq_price": float(r.get("liqPx") or 0) if r.get("liqPx") else None,
                "unrealized_pnl": published_number(r.get("upl")),
                "market_value": published_number(r.get("notionalUsd")),
            })
        return out

    async def list_orders(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        """GET /api/v5/trade/orders-pending + recent 7d SPOT/SWAP order history."""
        pending_task = self._request("GET", "/api/v5/trade/orders-pending", credentials, config)
        hist_spot_task = self._request(
            "GET",
            "/api/v5/trade/orders-history",
            credentials,
            config,
            params={"instType": "SPOT", "limit": "15"},
        )
        hist_swap_task = self._request(
            "GET",
            "/api/v5/trade/orders-history",
            credentials,
            config,
            params={"instType": "SWAP", "limit": "15"},
        )
        results = await asyncio.gather(pending_task, hist_spot_task, hist_swap_task, return_exceptions=True)

        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, Exception) or not isinstance(res, dict):
                continue
            for r in res.get("data") or []:
                oid = str(r.get("ordId") or "")
                if not oid or oid in seen:
                    continue
                seen.add(oid)
                px_val = r.get("px") or r.get("avgPx")
                c_time_ms = r.get("cTime")
                submitted_at = ""
                if c_time_ms and str(c_time_ms).isdigit():
                    submitted_at = datetime.fromtimestamp(int(c_time_ms) / 1000, tz=timezone.utc).isoformat()
                merged.append({
                    "provider": self.provider_name,
                    "order_id": oid,
                    "symbol": str(r.get("instId") or ""),
                    "side": str(r.get("side") or "").lower(),
                    "order_type": str(r.get("ordType") or "market").lower(),
                    "td_mode": str(r.get("tdMode") or ""),
                    "pos_side": str(r.get("posSide") or ""),
                    "qty": float(r.get("sz") or 0),
                    "filled_qty": float(r.get("accFillSz") or 0),
                    "limit_price": float(px_val) if px_val else None,
                    "status": _okx_state_to_unified(str(r.get("state") or "")),
                    "submitted_at": submitted_at,
                })
        return merged[:30]

    async def get_instrument(
        self,
        inst_id: str,
        inst_type: str,
        config: dict | None = None,
    ) -> dict[str, Any] | None:
        """Cached GET /api/v5/public/instruments for tickSz / lotSz / minSz / ctVal."""
        cfg = self.config_schema.model_validate(config or {})
        cache_key = (cfg.base_url.rstrip("/"), inst_id)
        cached = _INSTRUMENT_CACHE.get(cache_key)
        now = time.monotonic()
        if cached and (now - cached[0]) < _INSTRUMENT_TTL_S:
            return cached[1]
        try:
            raw = await self._request(
                "GET",
                "/api/v5/public/instruments",
                None,
                config,
                params={"instType": inst_type, "instId": inst_id},
                signed=False,
            )
            row = (raw.get("data") or [None])[0]
            if isinstance(row, dict):
                _INSTRUMENT_CACHE[cache_key] = (now, row)
                return row
        except Exception:
            return None
        return None

    async def place_order(
        self,
        credentials: dict,
        config: dict,
        *,
        symbol: str,
        side: str,
        qty: float,
        order_type: str = "market",
        limit_price: float | None = None,
        time_in_force: str = "gtc",
        td_mode: str | None = None,
        pos_side: str | None = None,
        tgt_ccy: str | None = None,
        reduce_only: bool = False,
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> dict[str, Any]:
        """POST /api/v5/trade/order following official OKX v5 rules.

        Safeguards:
        - Quantizes sz & px to official lotSz / tickSz & checks minSz.
        - Explicitly sets tgtCcy="base_ccy" on SPOT market orders so qty is
          always base-asset units unless caller passes tgt_ccy="quote_ccy".
        - Auto-detects account posMode (long_short_mode vs net_mode) for SWAP
          and sets posSide accordingly so OKX never rejects with 51000.
        - Inspects both outer code and inner data[0].sCode / sMsg.
        """
        cfg = self.config_schema.model_validate(config or {})
        inst_id, inst_type = normalize_okx_inst_id(symbol)
        side_l = side.strip().lower()
        if side_l not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")

        # Fetch account config + instrument metadata in parallel
        acc_cfg, inst_meta = await asyncio.gather(
            self.get_account_config(credentials, config),
            self.get_instrument(inst_id, inst_type, config),
        )
        if not acc_cfg.get("has_trade_perm", True):
            raise RuntimeError("当前 OKX API Key 未开启「交易 (trade)」权限，请前往 OKX API 管理勾选交易权限。")

        lot_sz = inst_meta.get("lotSz") if inst_meta else None
        tick_sz = inst_meta.get("tickSz") if inst_meta else None
        min_sz = float(inst_meta.get("minSz") or 0) if inst_meta else 0.0

        sz_str = _quantize_step(qty, lot_sz)
        if float(sz_str) <= 0:
            raise ValueError(f"委托数量 {qty} 经步长({lot_sz})对齐后为 0")
        if min_sz > 0 and float(sz_str) < min_sz:
            unit = "张合约" if inst_type in ("SWAP", "FUTURES") else inst_id.split("-")[0]
            raise ValueError(f"委托数量 {sz_str} {unit} 低于 OKX 最小下单量 {min_sz} {unit}")

        ord_type_l = order_type.strip().lower()
        if ord_type_l == "limit":
            if limit_price is None or limit_price <= 0:
                raise ValueError("限价单必须提供大于 0 的限价价格 (limit_price)")
            tif_l = (time_in_force or "gtc").strip().lower()
            okx_ord_type = tif_l if tif_l in ("post_only", "fok", "ioc") else "limit"
        elif ord_type_l in ("market", "post_only", "fok", "ioc"):
            okx_ord_type = ord_type_l
        else:
            okx_ord_type = "market"

        # Resolve tdMode per OKX v5 Unified Account rules
        if inst_type == "SPOT":
            resolved_td_mode = td_mode if td_mode in ("cash", "cross", "isolated") else (
                cfg.td_mode if cfg.td_mode in ("cash", "cross", "isolated") else "cash"
            )
        else:
            # Derivatives MUST be cross or isolated (never cash)
            cand = td_mode or cfg.td_mode
            resolved_td_mode = cand if cand in ("cross", "isolated") else "cross"

        body: dict[str, Any] = {
            "instId": inst_id,
            "tdMode": resolved_td_mode,
            "side": side_l,
            "ordType": okx_ord_type,
            "sz": sz_str,
        }

        if okx_ord_type in ("limit", "post_only", "fok", "ioc") and limit_price is not None:
            body["px"] = _quantize_step(limit_price, tick_sz)

        # Critical OKX v5 rule: SPOT market buy defaults to quote_ccy unless tgtCcy is specified!
        if inst_type == "SPOT" and okx_ord_type == "market":
            body["tgtCcy"] = tgt_ccy if tgt_ccy in ("base_ccy", "quote_ccy") else "base_ccy"

        # Critical OKX v5 rule: SWAP/FUTURES in long_short_mode MUST specify posSide!
        if inst_type in ("SWAP", "FUTURES"):
            if acc_cfg.get("pos_mode") == "long_short_mode":
                if pos_side in ("long", "short"):
                    body["posSide"] = pos_side
                elif reduce_only:
                    # Closing in long_short_mode: sell closes long, buy closes short
                    body["posSide"] = "long" if side_l == "sell" else "short"
                else:
                    body["posSide"] = "long" if side_l == "buy" else "short"
            else:
                body["posSide"] = "net"
                if reduce_only:
                    body["reduceOnly"] = True

        # Attach exchange-native OCO / TP-SL protection via OKX v5 attachAlgoOrds
        bracket_attached = False
        attached_sl: float | None = None
        attached_tp: float | None = None
        if not reduce_only and (stop_loss is not None or take_profit is not None):
            if stop_loss is not None and take_profit is not None:
                if side_l == "buy" and stop_loss >= take_profit:
                    raise ValueError("做多订单止损价 (stop_loss) 必须低于止盈价 (take_profit)")
                if side_l == "sell" and stop_loss <= take_profit:
                    raise ValueError("做空订单止损价 (stop_loss) 必须高于止盈价 (take_profit)")
            if limit_price is not None and limit_price > 0:
                if side_l == "buy":
                    if stop_loss is not None and stop_loss >= limit_price:
                        raise ValueError("做多限价单止损价必须低于入场限价")
                    if take_profit is not None and take_profit <= limit_price:
                        raise ValueError("做多限价单止盈价必须高于入场限价")
                else:
                    if stop_loss is not None and stop_loss <= limit_price:
                        raise ValueError("做空限价单止损价必须高于入场限价")
                    if take_profit is not None and take_profit >= limit_price:
                        raise ValueError("做空限价单止盈价必须低于入场限价")

            algo_leg: dict[str, Any] = {}
            if stop_loss is not None and stop_loss > 0:
                sl_q = _quantize_step(stop_loss, tick_sz)
                algo_leg["slTriggerPx"] = sl_q
                algo_leg["slOrdPx"] = "-1"  # Market execution on stop trigger
                algo_leg["slTriggerPxType"] = "last"
                attached_sl = float(sl_q)
            if take_profit is not None and take_profit > 0:
                tp_q = _quantize_step(take_profit, tick_sz)
                algo_leg["tpTriggerPx"] = tp_q
                algo_leg["tpOrdPx"] = "-1"  # Market execution on take-profit trigger
                algo_leg["tpTriggerPxType"] = "last"
                attached_tp = float(tp_q)
            if algo_leg:
                body["attachAlgoOrds"] = [algo_leg]
                bracket_attached = True

        raw = await self._request("POST", "/api/v5/trade/order", credentials, config, payload=body)
        row = (raw.get("data") or [{}])[0]
        s_code = str(row.get("sCode") or "0")
        if s_code != "0":
            raise RuntimeError(_format_okx_error(s_code, str(row.get("sMsg") or "")))

        return {
            "provider": self.provider_name,
            "order_id": str(row.get("ordId") or ""),
            "symbol": inst_id,
            "inst_type": inst_type,
            "td_mode": resolved_td_mode,
            "pos_side": body.get("posSide"),
            "side": side_l,
            "order_type": okx_ord_type,
            "qty": float(sz_str),
            "limit_price": float(body["px"]) if "px" in body else None,
            "stop_loss": attached_sl,
            "take_profit": attached_tp,
            "bracket_attached": bracket_attached,
            "bracket_mode": "exchange_native" if bracket_attached else "none",
            "status": "submitted",
        }

    async def cancel_order(
        self,
        credentials: dict,
        config: dict,
        order_id: str,
        *,
        symbol: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/v5/trade/cancel-order (requires instId + ordId)."""
        inst_id: str | None = None
        if symbol:
            inst_id, _ = normalize_okx_inst_id(symbol)
        else:
            # Look up pending orders to resolve instId automatically
            pend = await self._request("GET", "/api/v5/trade/orders-pending", credentials, config)
            for row in pend.get("data") or []:
                if str(row.get("ordId") or "") == str(order_id):
                    inst_id = str(row.get("instId") or "")
                    break

        if not inst_id:
            raise ValueError("OKX 撤单需要提供交易对 (symbol / instId)，且当前未在挂单列表中找到该订单号")

        raw = await self._request(
            "POST",
            "/api/v5/trade/cancel-order",
            credentials,
            config,
            payload={"instId": inst_id, "ordId": str(order_id)},
        )
        row = (raw.get("data") or [{}])[0]
        s_code = str(row.get("sCode") or "0")
        if s_code != "0":
            raise RuntimeError(_format_okx_error(s_code, str(row.get("sMsg") or "")))
        return {
            "provider": self.provider_name,
            "order_id": str(order_id),
            "symbol": inst_id,
            "cancelled": True,
        }

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)
