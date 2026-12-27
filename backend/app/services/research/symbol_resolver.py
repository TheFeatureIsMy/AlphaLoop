"""Resolve natural-language research prompts into canonical symbol and market scope."""
from __future__ import annotations

import logging
import re
import urllib.parse
from typing import Any

import aiohttp

from app.services.sector_catalog import get_sector_meta
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)

# Fast deterministic alias table for common CN/HK/US equities and crypto assets
ENTITY_ALIASES: dict[str, tuple[str, str]] = {
    # A-Share
    "宁德时代": ("300750.SZ", "a_share"),
    "贵州茅台": ("600519.SH", "a_share"),
    "茅台": ("600519.SH", "a_share"),
    "比亚迪": ("002594.SZ", "a_share"),
    "东方财富": ("300059.SZ", "a_share"),
    "中芯国际": ("688981.SH", "a_share"),
    "五粮液": ("000858.SZ", "a_share"),
    "招商银行": ("600036.SH", "a_share"),
    "中国平安": ("601318.SH", "a_share"),
    "中信证券": ("600030.SH", "a_share"),
    "药明康德": ("603259.SH", "a_share"),
    "迈瑞医疗": ("300760.SZ", "a_share"),
    "恒瑞医药": ("600276.SH", "a_share"),
    "隆基绿能": ("601012.SH", "a_share"),
    "海康威视": ("002415.SZ", "a_share"),
    "立讯精密": ("002475.SZ", "a_share"),
    "工业富联": ("601138.SH", "a_share"),
    "寒武纪": ("688256.SH", "a_share"),
    "紫金矿业": ("601899.SH", "a_share"),
    "长江电力": ("600900.SH", "a_share"),
    "工商银行": ("601398.SH", "a_share"),
    "美的集团": ("000333.SZ", "a_share"),
    "格力电器": ("000651.SZ", "a_share"),
    "中际旭创": ("300308.SZ", "a_share"),
    "新易盛": ("300502.SZ", "a_share"),
    "阳光电源": ("300274.SZ", "a_share"),
    "赛力斯": ("601127.SH", "a_share"),
    "北方华创": ("002371.SZ", "a_share"),
    "海光信息": ("688041.SH", "a_share"),
    # HK Stock
    "腾讯控股": ("00700.HK", "hk_stock"),
    "腾讯": ("00700.HK", "hk_stock"),
    "阿里巴巴": ("09988.HK", "hk_stock"),
    "阿里": ("09988.HK", "hk_stock"),
    "美团": ("03690.HK", "hk_stock"),
    "小米集团": ("01810.HK", "hk_stock"),
    "小米": ("01810.HK", "hk_stock"),
    "京东": ("09618.HK", "hk_stock"),
    "快手": ("01024.HK", "hk_stock"),
    "网易": ("09999.HK", "hk_stock"),
    "中海油": ("00883.HK", "hk_stock"),
    "理想汽车": ("02015.HK", "hk_stock"),
    "小鹏汽车": ("09868.HK", "hk_stock"),
    # US Stock
    "英伟达": ("NVDA", "us_stock"),
    "特斯拉": ("TSLA", "us_stock"),
    "苹果": ("AAPL", "us_stock"),
    "微软": ("MSFT", "us_stock"),
    "谷歌": ("GOOGL", "us_stock"),
    "亚马逊": ("AMZN", "us_stock"),
    "台积电": ("TSM", "us_stock"),
    "博通": ("AVGO", "us_stock"),
    "拼多多": ("PDD", "us_stock"),
    "奈飞": ("NFLX", "us_stock"),
    # Crypto
    "比特币": ("BTC/USDT", "crypto"),
    "大饼": ("BTC/USDT", "crypto"),
    "以太坊": ("ETH/USDT", "crypto"),
    "以太": ("ETH/USDT", "crypto"),
    "索拉纳": ("SOL/USDT", "crypto"),
    "狗狗币": ("DOGE/USDT", "crypto"),
    "瑞波币": ("XRP/USDT", "crypto"),
}

SECTOR_ALIASES: dict[str, tuple[str, str]] = {
    "美股半导体": ("SOXX", "us_stock"),
    "费城半导体": ("SOXX", "us_stock"),
    "美股芯片": ("SOXX", "us_stock"),
    "A股半导体": ("588000.SH", "a_share"),
    "A股芯片": ("588000.SH", "a_share"),
    "科创50": ("588000.SH", "a_share"),
    "科创板": ("588000.SH", "a_share"),
    "半导体": ("SOXX", "us_stock"),
    "芯片": ("SOXX", "us_stock"),
    "美股科技": ("QQQ", "us_stock"),
    "纳斯达克": ("QQQ", "us_stock"),
    "纳指": ("QQQ", "us_stock"),
    "AI算力": ("SMH", "us_stock"),
    "人工智能": ("QQQ", "us_stock"),
    "美股大盘": ("SPY", "us_stock"),
    "标普500": ("SPY", "us_stock"),
    "标普": ("SPY", "us_stock"),
    "A股大盘": ("510300.SH", "a_share"),
    "沪深300": ("510300.SH", "a_share"),
    "上证指数": ("000001.SH", "a_share"),
    "大A": ("510300.SH", "a_share"),
    "港股科技": ("03033.HK", "hk_stock"),
    "恒生科技": ("03033.HK", "hk_stock"),
    "恒生指数": ("02800.HK", "hk_stock"),
    "港股": ("02800.HK", "hk_stock"),
    "新能源": ("516160.SH", "a_share"),
    "光伏": ("515790.SH", "a_share"),
    "黄金": ("GLD", "us_stock"),
    "美债": ("TLT", "us_stock"),
    "加密货币": ("BTC/USDT", "crypto"),
    "币圈": ("BTC/USDT", "crypto"),
    "数字货币": ("BTC/USDT", "crypto"),
}

CRYPTO_TICKERS = {
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "PEPE", "ADA", "AVAX",
    "LINK", "SUI", "TON", "DOT", "UNI", "ARB", "OP", "APT", "NEAR",
    "FIL", "LTC", "BCH", "TRX", "WIF", "SHIB",
}

NON_SYMBOL_WORDS = {
    "DEBATE", "BULL", "BEAR", "LONG", "SHORT", "HOLD", "BUY", "SELL",
    "HIGH", "LOW", "ALL", "TEST", "RAG", "DSL", "JSON", "TOP", "VS",
    "RISK", "AUTO", "AI", "ETF", "PE", "PB", "ROE", "EPS", "RSI", "EMA", "MACD",
    "MACRO", "FED", "FOMC", "CPI", "PPI", "GDP", "USD", "CNY", "RMB",
}

_CN_FILLER_RE = re.compile(
    r"(?:帮我|请你|请|麻烦|帮忙|我想|想要|想|可以|能否|能不能|一下|下|目前|当前|现在|最近|近期|"
    r"评估|分析|研究|诊断|解读|预测|看看|看下|聊一下|聊聊|查一下|查查|"
    r"加密货币|数字货币|虚拟货币|代币|币种|山寨币|主流币|土狗币|币圈|币|合约|永续|现货|链上|公链|协议|"
    r"美股|港股|A股|沪深|板块|行业|赛道|大盘|指数|"
    r"股票|个股|股价|公司|股份|行情|走势|趋势|结构|基本面|价值|估值|前景|风险|机会|怎么样|如何|能买吗|值得买吗|的|了)",
    re.IGNORECASE,
)

_CRYPTO_HINT_RE = re.compile(
    r"(?:加密货币|数字货币|代币|币种|币圈|链上|公链|永续|合约|dex|defi|token|coin|memecoin|meme|usdt|usdc|perp)",
    re.IGNORECASE,
)
_ASHARE_HINT_RE = re.compile(r"(?:A股|a股|沪深|科创板|创业板|北交所|大A|上证|深证)")
_HK_HINT_RE = re.compile(r"(?:港股|恒生|港交所|hk股)", re.IGNORECASE)
_US_HINT_RE = re.compile(r"(?:美股|纳斯达克|纳指|标普|道琼斯|华尔街)", re.IGNORECASE)


def infer_market_from_symbol(symbol: str, default_market: str = "crypto") -> str:
    s = (symbol or "").strip().upper()
    if not s or s == "AUTO":
        return default_market
    if s.startswith("SECTOR:"):
        sec_meta = get_sector_meta(s.split(":", 1)[1])
        return str(sec_meta["market_id"]) if sec_meta else default_market
    if s in ("MACRO", "ALL-MARKET"):
        return "macro"
    if s.endswith((".SH", ".SZ", ".BJ")) or re.fullmatch(r"\d{6}", s):
        return "a_share"
    if s.endswith(".HK") or re.fullmatch(r"\d{5}(?:\.HK)?", s):
        return "hk_stock"
    if "/" in s or s.endswith(("USDT", "USDC", "BUSD")):
        return "crypto"
    if re.fullmatch(r"[A-Z]{1,5}", s):
        return "crypto" if (s in CRYPTO_TICKERS and default_market in ("crypto", "all")) else "us_stock"
    return default_market


def _normalize_a_share_code(code: str) -> str:
    c = code.strip()
    if c.startswith(("5", "6", "9")):
        return f"{c}.SH"
    if c.startswith(("4", "8")):
        return f"{c}.BJ"
    return f"{c}.SZ"


def resolve_symbol_sync(prompt: str, default_market: str = "all") -> tuple[str, str] | None:
    """Synchronously match @mentions, codes, known Chinese/English aliases, or tickers."""
    cleaned = (prompt or "").strip()
    if not cleaned:
        return None

    # 1. Explicit @alias (Chinese or code/ticker)
    at_cn = re.search(r"@([\u4e00-\u9fa5A-Za-z0-9]{2,12})", cleaned)
    if at_cn and at_cn.group(1) in ENTITY_ALIASES:
        return ENTITY_ALIASES[at_cn.group(1)]

    at_sym = re.search(r"@([A-Za-z0-9]{1,10}(?:/[A-Za-z]{2,6}|\.(?:SH|SZ|BJ|HK))?)", cleaned)
    if at_sym:
        raw = at_sym.group(1).upper()
        if "/" in raw or raw.endswith((".SH", ".SZ", ".BJ", ".HK")):
            return raw, infer_market_from_symbol(raw, default_market)
        if re.fullmatch(r"\d{6}", raw):
            sym = _normalize_a_share_code(raw)
            return sym, "a_share"
        if re.fullmatch(r"\d{5}", raw):
            return f"{raw}.HK", "hk_stock"
        if raw in CRYPTO_TICKERS or default_market == "crypto":
            return f"{raw}/USDT", "crypto"
        return raw, "us_stock"

    # 2. Explicit exchange codes anywhere in text
    m_code = re.search(r"\b(\d{6}\.(?:SH|SZ|BJ)|\d{5}\.HK)\b", cleaned, re.IGNORECASE)
    if m_code:
        sym = m_code.group(1).upper()
        return sym, infer_market_from_symbol(sym, default_market)

    # 3. Bare 6-digit A-share / 5-digit HK stock codes
    m_cn = re.search(r"(?<!\d)(60\d{4}|68\d{4}|00\d{4}|30\d{4})(?!\d)", cleaned)
    if m_cn:
        return _normalize_a_share_code(m_cn.group(1)), "a_share"
    m_hk = re.search(r"(?<!\d)(0\d{4})(?!\d)", cleaned)
    if m_hk:
        return f"{m_hk.group(1)}.HK", "hk_stock"

    # 4. Known entity aliases (check longest match first so 贵州茅台 matches before 茅台)
    lowered = cleaned.lower()
    for alias in sorted(ENTITY_ALIASES.keys(), key=len, reverse=True):
        if alias.lower() in lowered:
            return ENTITY_ALIASES[alias]

    # 5. Explicit crypto pair (e.g. BTC/USDT or MAGMAUSDT / MAGMA-USDT)
    m_pair = re.search(r"\b([A-Za-z0-9]{2,12})[/\-](USDT|USDC|USD|BTC|ETH)\b", cleaned, re.IGNORECASE)
    if m_pair:
        sym = f"{m_pair.group(1).upper()}/{m_pair.group(2).upper()}"
        return sym, "crypto"
    m_joined_pair = re.search(r"\b([A-Za-z][A-Za-z0-9]{1,11})(USDT|USDC)\b", cleaned, re.IGNORECASE)
    if m_joined_pair:
        sym = f"{m_joined_pair.group(1).upper()}/{m_joined_pair.group(2).upper()}"
        return sym, "crypto"

    # 6. Standalone ticker tokens (respect explicit crypto intent words before assuming us_stock)
    has_crypto_hint = bool(_CRYPTO_HINT_RE.search(cleaned))
    for token in re.findall(r"\b([A-Za-z]{2,10})\b", cleaned):
        up = token.upper()
        if up in NON_SYMBOL_WORDS or up in ("USDT", "USDC", "TOKEN", "COIN", "CRYPTO", "DEFI", "PERP"):
            continue
        if up in CRYPTO_TICKERS or default_market == "crypto" or has_crypto_hint:
            return f"{up}/USDT", "crypto"
        if len(up) <= 5:
            return up, "us_stock"

    # 7. Sector / index benchmark aliases (only when no concrete ticker/company was specified)
    for sector in sorted(SECTOR_ALIASES.keys(), key=len, reverse=True):
        if sector.lower() in lowered:
            if sector in ("半导体", "芯片") and default_market == "a_share":
                return ("588000.SH", "a_share")
            return SECTOR_ALIASES[sector]

    return None


async def _lookup_eastmoney_suggest(query: str) -> tuple[str, str] | None:
    """Resolve arbitrary CN/HK/US company names via EastMoney public suggest endpoint."""
    q = query.strip()
    if len(q) < 2:
        return None
    url = (
        "https://searchapi.eastmoney.com/api/suggest/get?"
        + urllib.parse.urlencode(
            {
                "input": q,
                "type": "14",
                "token": "D43BF722C8E33BDC906FB84D85E7FAF6",
                "count": "5",
            }
        )
    )
    timeout = aiohttp.ClientTimeout(total=4)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
    except Exception as exc:
        logger.debug("EastMoney suggest failed for %r: %s", q, exc)
        return None

    rows = ((data or {}).get("QuotationCodeTable") or {}).get("Data") or []
    for item in rows:
        classify = str(item.get("Classify") or "")
        code = str(item.get("Code") or "").strip().upper()
        mkt_num = str(item.get("MktNum") or "")
        if not code:
            continue
        if classify == "AStock" or mkt_num in ("0", "1"):
            suffix = ".SH" if mkt_num == "1" else ".SZ"
            if code.startswith(("4", "8")):
                suffix = ".BJ"
            return f"{code}{suffix}", "a_share"
        if classify == "HK" or mkt_num == "116":
            return f"{code.zfill(5)}.HK", "hk_stock"
        if classify == "UsStock":
            return code, "us_stock"
    return None


_SECTOR_INTENT_RULES: list[tuple[tuple[str, ...], str]] = [
    (("depin", "ai算力与depin", "算力代币"), "crypto_ai_depin"),
    (("公链", "layer1", "l1公链"), "crypto_l1"),
    (("defi", "预言机", "去中心化金融"), "crypto_defi_infra"),
    (("meme", "土狗", "迷因"), "crypto_meme"),
    (("a股半导体", "a股芯片", "国产芯片", "光模块", "科创芯片"), "a_ai_semi"),
    (("新能源", "锂电", "光伏", "储能", "比亚迪链"), "a_nev_battery"),
    (("券商", "证券", "红利银行", "大金融", "金融板块"), "a_finance_broker"),
    (("大消费", "白酒", "白马龙头", "消费板块"), "a_consumer_core"),
    (("美股半导体", "美股芯片", "费城半导体", "ai算力", "半导体", "芯片"), "us_ai_semi"),
    (("大模型", "云软件", "美股科技", "saas"), "us_bigtech_cloud"),
    (("robotaxi", "自动驾驶"), "us_ev_autonomy"),
    (("宽基", "避险etf", "股债商品"), "us_macro_etf"),
    (("港股科网", "港股科技", "科网", "恒生科技", "互联网平台"), "hk_internet"),
    (("港股汽车", "智能汽车", "消费硬件"), "hk_smart_ev_hw"),
    (("港股硬科技", "港股红利", "高股息"), "hk_semi_energy"),
]


def resolve_sector_from_prompt(prompt: str, default_market: str = "all") -> tuple[str, str] | None:
    lowered = (prompt or "").strip().lower()
    if not lowered:
        return None
    if ("板块" not in lowered and "行业" not in lowered and "赛道" not in lowered and "轮动" not in lowered
            and "篮子" not in lowered and "整体" not in lowered and "全市场" not in lowered):
        # Allow unambiguous sector phrases even without suffix if not conflicting with specific company aliases
        pass
    for kws, sec_id in _SECTOR_INTENT_RULES:
        if any(kw in lowered for kw in kws):
            # Respect explicit A-share market context for generic semiconductor keywords
            if sec_id == "us_ai_semi" and default_market == "a_share" and "美股" not in lowered:
                sec_id = "a_ai_semi"
            elif sec_id == "crypto_ai_depin" and default_market == "us_stock":
                sec_id = "us_ai_semi"
            elif sec_id == "crypto_ai_depin" and default_market == "a_share":
                sec_id = "a_ai_semi"
            sec = get_sector_meta(sec_id)
            if sec:
                return f"SECTOR:{sec['id']}", str(sec["market_id"])
    return None


async def resolve_symbol_and_market(
    user_prompt: str | None,
    explicit_symbol: str = "",
    explicit_market: str = "crypto",
) -> tuple[str, str]:
    """Resolve symbol and market from prompt + explicit parameters, never silently forcing BTC on equity queries."""
    sym_clean = (explicit_symbol or "").strip().upper()
    if sym_clean.startswith("SECTOR:"):
        sec = get_sector_meta(sym_clean.split(":", 1)[1])
        return (f"SECTOR:{sec['id']}", str(sec["market_id"])) if sec else (sym_clean, explicit_market or "all")
    prompt_clean = (user_prompt or "").strip()

    # Check synchronous prompt resolution first when explicit symbol is AUTO/empty or missing from prompt
    if prompt_clean:
        # Respect explicit @mentions first; otherwise prefer sector basket mode when query asks about 行业/板块/赛道/轮动
        has_explicit_at = bool(re.search(r"@[\u4e00-\u9fa5A-Za-z0-9]{1,12}", prompt_clean))
        local_match = resolve_symbol_sync(prompt_clean, explicit_market)
        is_sector_query = any(w in prompt_clean for w in ("板块", "行业", "赛道", "轮动", "组合", "全市场"))
        sector_match = resolve_sector_from_prompt(prompt_clean, explicit_market) if (not has_explicit_at and (is_sector_query or not local_match)) else None
        if sector_match and (is_sector_query or not local_match):
            return sector_match
        if local_match:
            matched_sym, matched_mkt = local_match
            if sym_clean in ("", "AUTO", "MACRO") or (
                (sym_clean in ("BTC/USDT", "NVDA", "600519.SH", "00700.HK") and matched_sym != sym_clean)
                or sym_clean not in prompt_clean.upper()
            ):
                return matched_sym, matched_mkt

        # For unlisted Chinese company names when symbol wasn't explicitly specified in prompt
        if sym_clean in ("", "AUTO", "MACRO") or sym_clean not in prompt_clean.upper():
            stripped = _CN_FILLER_RE.sub(" ", prompt_clean)
            cn_candidates = re.findall(r"[\u4e00-\u9fa5]{2,8}", stripped)
            for cand in cn_candidates:
                em_match = await _lookup_eastmoney_suggest(cand)
                if em_match:
                    return em_match

        # Free-form consultation / macro question without a concrete stock or coin:
        # Respect active non-all market benchmark, or route "all" to global MACRO mode instead of BTC/USDT.
        if sym_clean in ("", "AUTO", "MACRO") or sym_clean not in prompt_clean.upper():
            scope_benchmarks = {
                "a_share": ("510300.SH", "a_share"),
                "hk_stock": ("02800.HK", "hk_stock"),
                "us_stock": ("SPY", "us_stock"),
                "crypto": ("BTC/USDT", "crypto"),
                "macro": ("MACRO", "macro"),
                "all": ("MACRO", "macro"),
            }
            return scope_benchmarks.get(explicit_market or "all", ("MACRO", "macro"))

    if sym_clean and sym_clean != "AUTO":
        inferred = infer_market_from_symbol(sym_clean, explicit_market or "crypto")
        final_market = "macro" if inferred == "macro" else (inferred if explicit_market in ("", "all") else explicit_market)
        return sym_clean, final_market

    # Pure generic market query fallback based on active market scope (when prompt is empty)
    defaults = {
        "a_share": ("600519.SH", "a_share"),
        "hk_stock": ("00700.HK", "hk_stock"),
        "us_stock": ("NVDA", "us_stock"),
        "crypto": ("BTC/USDT", "crypto"),
        "macro": ("MACRO", "macro"),
    }
    return defaults.get(explicit_market, ("MACRO", "macro"))


# ══════════════════════════════════════════════════════════════════════
# Live Multi-Market Disambiguation (Binance / OKX / DexScreener / EastMoney)
# ══════════════════════════════════════════════════════════════════════


def _detect_prompt_market_hint(prompt: str, fallback: str = "all") -> str:
    if _CRYPTO_HINT_RE.search(prompt):
        return "crypto"
    if _ASHARE_HINT_RE.search(prompt):
        return "a_share"
    if _HK_HINT_RE.search(prompt):
        return "hk_stock"
    if _US_HINT_RE.search(prompt):
        return "us_stock"
    return fallback or "all"


def _fmt_usd_compact(val: float | None) -> str:
    if val is None or val <= 0:
        return ""
    if val >= 1e9:
        return f"${val / 1e9:.2f}B"
    if val >= 1e6:
        return f"${val / 1e6:.2f}M"
    if val >= 1e3:
        return f"${val / 1e3:.1f}K"
    return f"${val:.0f}"


def _fmt_price(val: float | None) -> str:
    if val is None or val <= 0:
        return ""
    if val >= 100:
        return f"${val:,.2f}"
    if val >= 1:
        return f"${val:.4f}"
    return f"${val:.6f}"


async def _search_crypto_cex_and_dex(base_token: str) -> list[dict[str, Any]]:
    """Query Binance Spot/Futures, OKX Spot, and DexScreener concurrently for a crypto token."""
    import asyncio

    token = re.sub(r"[^A-Za-z0-9]", "", (base_token or "").upper())
    if not token or len(token) < 2:
        return []
    pair_bn = f"{token}USDT"
    pair_okx = f"{token}-USDT"
    timeout = aiohttp.ClientTimeout(total=5)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}

    async def _probe_binance_spot(session: aiohttp.ClientSession) -> dict[str, Any] | None:
        try:
            async with session.get(f"https://api.binance.com/api/v3/ticker/24hr?symbol={pair_bn}", headers=headers) as r:
                if r.status != 200:
                    return None
                d = await r.json(content_type=None)
                price = float(d.get("lastPrice") or 0)
                qvol = float(d.get("quoteVolume") or 0)
                chg = float(d.get("priceChangePercent") or 0)
                if price <= 0:
                    return None
                return {
                    "symbol": f"{token}/USDT",
                    "display_name": f"{token} / USDT (Binance 现货)",
                    "market": "crypto",
                    "asset_subtype": "crypto_cex",
                    "exchange_or_chain": "Binance Spot",
                    "price_text": f"{_fmt_price(price)} ({chg:+.2f}%) · 24h量 {_fmt_usd_compact(qvol)}",
                    "confidence": 0.96,
                    "asset_meta": {"venue": "binance_spot", "base": token, "quote": "USDT", "last_price": price},
                }
        except Exception:
            return None

    async def _probe_binance_perp(session: aiohttp.ClientSession) -> dict[str, Any] | None:
        try:
            async with session.get(f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={pair_bn}", headers=headers) as r:
                if r.status != 200:
                    return None
                d = await r.json(content_type=None)
                price = float(d.get("lastPrice") or 0)
                qvol = float(d.get("quoteVolume") or 0)
                chg = float(d.get("priceChangePercent") or 0)
                if price <= 0:
                    return None
                return {
                    "symbol": f"{token}/USDT",
                    "display_name": f"{token} / USDT (Binance 永续合约)",
                    "market": "crypto",
                    "asset_subtype": "crypto_perp",
                    "exchange_or_chain": "Binance Futures",
                    "price_text": f"{_fmt_price(price)} ({chg:+.2f}%) · 24h量 {_fmt_usd_compact(qvol)}",
                    "confidence": 0.92,
                    "asset_meta": {"venue": "binance_futures", "base": token, "quote": "USDT", "last_price": price},
                }
        except Exception:
            return None

    async def _probe_okx_spot(session: aiohttp.ClientSession) -> dict[str, Any] | None:
        try:
            async with session.get(f"https://www.okx.com/api/v5/market/ticker?instId={pair_okx}", headers=headers) as r:
                if r.status != 200:
                    return None
                d = await r.json(content_type=None)
                rows = d.get("data") if isinstance(d, dict) else None
                if not rows:
                    return None
                item = rows[0]
                price = float(item.get("last") or 0)
                qvol = float(item.get("volCcy24h") or 0)
                if price <= 0:
                    return None
                return {
                    "symbol": f"{token}/USDT",
                    "display_name": f"{token} / USDT (OKX 现货)",
                    "market": "crypto",
                    "asset_subtype": "crypto_cex",
                    "exchange_or_chain": "OKX Spot",
                    "price_text": f"{_fmt_price(price)} · 24h量 {_fmt_usd_compact(qvol)}",
                    "confidence": 0.90,
                    "asset_meta": {"venue": "okx_spot", "base": token, "quote": "USDT", "last_price": price},
                }
        except Exception:
            return None

    async def _probe_dexscreener(session: aiohttp.ClientSession) -> list[dict[str, Any]]:
        try:
            url = f"https://api.dexscreener.com/latest/dex/search?q={urllib.parse.quote(token)}"
            async with session.get(url, headers=headers) as r:
                if r.status != 200:
                    return []
                d = await r.json(content_type=None)
                pairs = (d or {}).get("pairs") or []
                out: list[dict[str, Any]] = []
                seen_keys: set[tuple[str, str]] = set()
                # Prioritize exact baseToken symbol match, then highest liquidity
                def _pair_rank(p: dict[str, Any]) -> tuple[int, float]:
                    bsym = str(((p.get("baseToken") or {}).get("symbol") or "")).upper()
                    exact = 1 if bsym == token else 0
                    liq = float(((p.get("liquidity") or {}).get("usd") or 0))
                    return (exact, liq)

                for p in sorted(pairs, key=_pair_rank, reverse=True):
                    bt = p.get("baseToken") or {}
                    bsym = str(bt.get("symbol") or "").upper()
                    bname = str(bt.get("name") or bsym)
                    chain = str(p.get("chainId") or "").lower()
                    dex = str(p.get("dexId") or "")
                    pair_addr = str(p.get("pairAddress") or "")
                    if not bsym or not pair_addr:
                        continue
                    dedup_key = (chain, bsym)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    price = float(p.get("priceUsd") or 0)
                    liq = float(((p.get("liquidity") or {}).get("usd") or 0))
                    vol24 = float(((p.get("volume") or {}).get("h24") or 0))
                    fdv = float(p.get("fdv") or 0)
                    chg24 = float(((p.get("priceChange") or {}).get("h24") or 0))
                    parts = [x for x in [
                        f"{_fmt_price(price)} ({chg24:+.1f}%)" if price > 0 else "",
                        f"流动性 {_fmt_usd_compact(liq)}" if liq > 0 else "",
                        f"24h量 {_fmt_usd_compact(vol24)}" if vol24 > 0 else "",
                        f"FDV {_fmt_usd_compact(fdv)}" if fdv > 0 else "",
                    ] if x]
                    out.append({
                        "symbol": f"{bsym}/USDT",
                        "display_name": f"{bname} ({bsym})",
                        "market": "crypto",
                        "asset_subtype": "crypto_dex",
                        "exchange_or_chain": f"{chain.upper()} · {dex}",
                        "price_text": " · ".join(parts) or "链上 DEX 池",
                        "confidence": 0.86 if bsym == token else 0.65,
                        "asset_meta": {
                            "venue": "dexscreener",
                            "chain_id": chain,
                            "dex_id": dex,
                            "pair_address": pair_addr,
                            "base_address": str(bt.get("address") or ""),
                            "base_symbol": bsym,
                            "base_name": bname,
                            "price_usd": price,
                            "liquidity_usd": liq,
                            "volume_24h": vol24,
                            "fdv": fdv,
                        },
                    })
                    if len(out) >= 4:
                        break
                return out
        except Exception:
            return []

    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        bn_spot, bn_perp, okx_spot, dex_list = await asyncio.gather(
            _probe_binance_spot(session),
            _probe_binance_perp(session),
            _probe_okx_spot(session),
            _probe_dexscreener(session),
        )

    results: list[dict[str, Any]] = []
    if bn_spot:
        results.append(bn_spot)
    elif bn_perp:
        results.append(bn_perp)
    if okx_spot and not bn_spot:
        results.append(okx_spot)
    results.extend(dex_list)
    return results


async def _search_eastmoney_candidates(query: str, market_filter: str = "all") -> list[dict[str, Any]]:
    """Return top matching A-share/HK/US equity candidates from EastMoney Suggest."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    url = (
        "https://searchapi.eastmoney.com/api/suggest/get?"
        + urllib.parse.urlencode(
            {
                "input": q,
                "type": "14",
                "token": "D43BF722C8E33BDC906FB84D85E7FAF6",
                "count": "6",
            }
        )
    )
    timeout = aiohttp.ClientTimeout(total=4)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return []
                data = await resp.json(content_type=None)
    except Exception:
        return []

    rows = ((data or {}).get("QuotationCodeTable") or {}).get("Data") or []
    out: list[dict[str, Any]] = []
    for item in rows:
        classify = str(item.get("Classify") or "")
        code = str(item.get("Code") or "").strip().upper()
        name = str(item.get("Name") or code).strip()
        mkt_num = str(item.get("MktNum") or "")
        if not code:
            continue
        if classify == "AStock" or mkt_num in ("0", "1"):
            suffix = ".SH" if mkt_num == "1" else ".SZ"
            if code.startswith(("4", "8")):
                suffix = ".BJ"
            sym, mkt, ex = f"{code}{suffix}", "a_share", "沪深 A 股"
        elif classify == "HK" or mkt_num == "116":
            sym, mkt, ex = f"{code.zfill(5)}.HK", "hk_stock", "香港联交所"
        elif classify == "UsStock":
            sym, mkt, ex = code, "us_stock", "美股市场"
        else:
            continue
        if market_filter not in ("all", "macro", "") and mkt != market_filter:
            continue
        out.append({
            "symbol": sym,
            "display_name": f"{name} ({sym})",
            "market": mkt,
            "asset_subtype": mkt,
            "exchange_or_chain": ex,
            "price_text": str(item.get("SecurityTypeName") or ex),
            "confidence": 0.90 if code == q.upper() or name == q else 0.72,
            "asset_meta": {"name": name, "code": code},
        })
        if len(out) >= 5:
            break
    return out


async def resolve_target_candidates(
    prompt: str,
    *,
    market_hint: str = "all",
    research_mode: str = "target_trading",
) -> dict[str, Any]:
    """Resolve user prompt into either an exact verified target or disambiguation candidates."""
    import asyncio

    cleaned = (prompt or "").strip()
    if not cleaned:
        return {
            "status": "unresolved",
            "detected_market": market_hint,
            "query_term": "",
            "reason": "请输入需要研究的标的、代码或主题。",
            "candidates": [],
        }

    detected_market = _detect_prompt_market_hint(cleaned, market_hint)

    # 1. Board screening / industry discovery / explicit SECTOR: -> non-ticker research directly
    if research_mode in ("industry_discovery", "board_screening"):
        sec = resolve_sector_from_prompt(cleaned, detected_market)
        sym = sec[0] if sec else (f"BOARD:{detected_market.upper()}" if research_mode == "board_screening" else f"INDUSTRY:{detected_market.upper()}")
        mkt = sec[1] if sec else detected_market
        return {
            "status": "non_ticker",
            "detected_market": mkt,
            "query_term": cleaned[:60],
            "resolved_symbol": sym,
            "resolved_market": mkt,
            "resolved_subtype": research_mode,
            "candidates": [],
        }

    if cleaned.upper().startswith("SECTOR:") or "SECTOR:" in cleaned.upper():
        m_sec = re.search(r"SECTOR:([a-z0-9_]+)", cleaned, re.IGNORECASE)
        if m_sec:
            sec_meta = get_sector_meta(m_sec.group(1))
            mkt = str(sec_meta["market_id"]) if sec_meta else detected_market
            return {
                "status": "non_ticker",
                "detected_market": mkt,
                "query_term": m_sec.group(0),
                "resolved_symbol": f"SECTOR:{m_sec.group(1)}",
                "resolved_market": mkt,
                "resolved_subtype": "sector",
                "candidates": [],
            }

    # 2. Exact unambiguous exchange codes (300750.SZ, 00700.HK, 600519)
    m_code = re.search(r"\b(\d{6}\.(?:SH|SZ|BJ)|\d{5}\.HK)\b", cleaned, re.IGNORECASE)
    if m_code:
        sym = m_code.group(1).upper()
        mkt = infer_market_from_symbol(sym)
        return {
            "status": "exact",
            "detected_market": mkt,
            "query_term": sym,
            "resolved_symbol": sym,
            "resolved_market": mkt,
            "resolved_subtype": mkt,
            "candidates": [],
        }
    m_cn = re.search(r"(?<!\d)(60\d{4}|68\d{4}|00\d{4}|30\d{4})(?!\d)", cleaned)
    if m_cn:
        sym = _normalize_a_share_code(m_cn.group(1))
        return {
            "status": "exact",
            "detected_market": "a_share",
            "query_term": sym,
            "resolved_symbol": sym,
            "resolved_market": "a_share",
            "resolved_subtype": "a_share",
            "candidates": [],
        }

    # 3. Known Chinese/English entity aliases (宁德时代, 比特币, 英伟达...)
    lowered = cleaned.lower()
    for alias in sorted(ENTITY_ALIASES.keys(), key=len, reverse=True):
        if alias.lower() in lowered:
            sym, mkt = ENTITY_ALIASES[alias]
            return {
                "status": "exact",
                "detected_market": mkt,
                "query_term": alias,
                "resolved_symbol": sym,
                "resolved_market": mkt,
                "resolved_subtype": "crypto_cex" if mkt == "crypto" else mkt,
                "candidates": [],
            }

    # 4. Explicit crypto pair or major known crypto ticker (e.g. BTC/USDT, @SOL, MAGMAUSDT)
    crypto_query: str | None = None
    m_pair = re.search(r"\b([A-Za-z0-9]{2,12})[/\-](USDT|USDC|USD)\b", cleaned, re.IGNORECASE)
    m_joined = re.search(r"\b([A-Za-z][A-Za-z0-9]{1,11})(USDT|USDC)\b", cleaned, re.IGNORECASE)
    if m_pair:
        crypto_query = m_pair.group(1).upper()
        detected_market = "crypto"
    elif m_joined:
        crypto_query = m_joined.group(1).upper()
        detected_market = "crypto"

    # Extract any Latin ticker/name tokens (e.g., MAGMA, NVDA, MA, MAG)
    latin_tokens = [
        t.upper()
        for t in re.findall(r"\b([A-Za-z][A-Za-z0-9]{1,11})\b", cleaned)
        if t.upper() not in NON_SYMBOL_WORDS
        and t.upper() not in ("USDT", "USDC", "TOKEN", "COIN", "CRYPTO", "DEFI", "PERP", "SECTOR")
    ]
    if not crypto_query and latin_tokens:
        first_tok = latin_tokens[0]
        if first_tok in CRYPTO_TICKERS:
            return {
                "status": "exact",
                "detected_market": "crypto",
                "query_term": first_tok,
                "resolved_symbol": f"{first_tok}/USDT",
                "resolved_market": "crypto",
                "resolved_subtype": "crypto_cex",
                "candidates": [],
            }

    # If user explicitly typed a known major US ticker with no crypto hint
    known_us = {"NVDA", "AAPL", "MSFT", "TSLA", "GOOGL", "GOOG", "AMZN", "META", "AMD", "TSM", "AVGO", "NFLX", "SPY", "QQQ", "SOXX", "SMH", "COIN", "MSTR", "PLTR", "PDD", "BABA"}
    if not crypto_query and detected_market != "crypto" and latin_tokens and latin_tokens[0] in known_us:
        return {
            "status": "exact",
            "detected_market": "us_stock",
            "query_term": latin_tokens[0],
            "resolved_symbol": latin_tokens[0],
            "resolved_market": "us_stock",
            "resolved_subtype": "us_stock",
            "candidates": [],
        }

    # 5. Live multi-market search for uncertain/unlisted tokens or Chinese company names!
    search_latin = crypto_query or (latin_tokens[0] if latin_tokens else "")
    stripped_cn = _CN_FILLER_RE.sub(" ", cleaned)
    cn_terms = [c for c in re.findall(r"[\u4e00-\u9fa5]{2,8}", stripped_cn) if len(c) >= 2]

    candidates: list[dict[str, Any]] = []
    if search_latin:
        tasks = []
        if detected_market in ("crypto", "all"):
            tasks.append(_search_crypto_cex_and_dex(search_latin))
        if detected_market != "crypto":
            tasks.append(_search_eastmoney_candidates(search_latin, market_filter=detected_market))
        nested = await asyncio.gather(*tasks)
        for grp in nested:
            candidates.extend(grp)
    elif cn_terms:
        em_cands = await _search_eastmoney_candidates(cn_terms[0], market_filter=detected_market)
        candidates.extend(em_cands)

    # Decide exact vs ambiguous vs unresolved
    if not candidates:
        # Pure macro/sector question without a ticker?
        if not search_latin and not cn_terms:
            sec = resolve_sector_from_prompt(cleaned, detected_market)
            if sec:
                return {
                    "status": "non_ticker",
                    "detected_market": sec[1],
                    "query_term": cleaned[:60],
                    "resolved_symbol": sec[0],
                    "resolved_market": sec[1],
                    "resolved_subtype": "sector",
                    "candidates": [],
                }
            return {
                "status": "non_ticker",
                "detected_market": "macro" if detected_market == "all" else detected_market,
                "query_term": cleaned[:60],
                "resolved_symbol": "MACRO",
                "resolved_market": "macro",
                "resolved_subtype": "macro",
                "candidates": [],
            }
        return {
            "status": "unresolved",
            "detected_market": detected_market,
            "query_term": search_latin or (cn_terms[0] if cn_terms else cleaned[:30]),
            "reason": f"未在主流交易所（Binance / OKX / 链上 DEX / 沪深港美股）检索到「{search_latin or (cn_terms[0] if cn_terms else cleaned[:20])}」的有效交易标的，请核对拼写、补充合约地址或改用行业/宏观主题研判。",
            "candidates": [],
        }

    # Exact fast-path ONLY when we have an unambiguous high-confidence single primary CEX listing
    # (and not a super-short 2-3 char fragment like "MA"/"MAG" that could be an IME typo!)
    is_short_fragment = bool(search_latin and len(search_latin) <= 3 and len(cleaned) <= 5)
    top = candidates[0]
    if (
        not is_short_fragment
        and top.get("asset_subtype") == "crypto_cex"
        and detected_market == "crypto"
    ):
        return {
            "status": "exact",
            "detected_market": "crypto",
            "query_term": search_latin,
            "resolved_symbol": top["symbol"],
            "resolved_market": "crypto",
            "resolved_subtype": "crypto_cex",
            "resolved_meta": top.get("asset_meta") or {},
            "candidates": candidates[:5],
        }

    # Otherwise: show crisp disambiguation modal so user confirms exact market & token!
    q_label = search_latin or (cn_terms[0] if cn_terms else cleaned[:24])
    if is_short_fragment:
        reason = f"输入「{q_label}」较短，可能存在跨市场重名或输入未完成，请确认目标标的："
    elif detected_market == "crypto" and top.get("asset_subtype") == "crypto_dex":
        reason = f"「{q_label}」未在 Binance/OKX 主流现货上架，已在链上 DEX 检索到以下活跃池，请选择你要分析的具体链与代币："
    else:
        reason = f"检索到多个与「{q_label}」相关的跨市场标的，请先确认市场与具体代码再开始深度推演："

    return {
        "status": "ambiguous",
        "detected_market": detected_market,
        "query_term": q_label,
        "reason": reason,
        "candidates": candidates[:6],
    }
