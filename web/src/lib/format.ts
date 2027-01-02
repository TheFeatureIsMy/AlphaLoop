import { currencyPrefixForSymbol, type MarketScopeId } from "@/lib/market";

/**
 * Global portfolio & BFF overview accounts are denominated in USD/USDT base.
 * Never swap this symbol to ¥ / HK$ when filtering the scanner market scope.
 */
export const ACCOUNT_BASE_CURRENCY = "$";
export const ACCOUNT_BASE_CURRENCY_CODE = "USD";

/** Market-native quote currency prefix for market-scoped prices & 24h turnover only. */
export function marketCurrencySymbol(market: MarketScopeId): string {
  if (market === "a_share") return "¥";
  if (market === "hk_stock") return "HK$";
  return "$";
}

/** Signed currency formatter that always places sign before currency prefix (e.g. -$62.70, +$12.50). */
export function formatSignedCurrency(
  value: number | null | undefined,
  prefix = ACCOUNT_BASE_CURRENCY,
  decimals = 2
): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const magnitude = Math.abs(value);
  // Values that round to zero at the requested precision must never render as "-$0.00".
  const sign = magnitude < 0.5 * 10 ** -decimals ? "" : value > 0 ? "+" : "-";
  return `${sign}${prefix}${magnitude.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

/**
 * Colour tone for a signed figure. A value that rounds to zero at the displayed precision is
 * `flat`, never a gain or a loss: a fresh account's "$0.00" must not be painted bull green, and
 * a zero drawdown must not be painted bear red.
 */
export function signedTone(
  value: number | null | undefined,
  decimals = 2
): "bull" | "bear" | "flat" {
  if (value == null || !Number.isFinite(value)) return "flat";
  if (Math.abs(value) < 0.5 * 10 ** -decimals) return "flat";
  return value > 0 ? "bull" : "bear";
}

/**
 * Signed percentage with an explicit unit. A non-zero ratio keeps both its sign and its
 * magnitude: "-0.00%" and "0.00%" both claim a flat reading the value does not have, so a
 * -0.0004% drift prints as -0.0004% rather than as a signed zero.
 */
export function formatSignedPct(value: number | null | undefined, decimals = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const sign = value === 0 ? "" : value > 0 ? "+" : "-";
  return `${sign}${formatAmount(Math.abs(value), "", decimals)}%`;
}

/**
 * Signed plain number without a unit. A non-zero ratio keeps its sign and its magnitude for the
 * same reason as `formatSignedPct`: "0.00" and "-0.00" both claim a flat reading the value does
 * not have.
 */
export function formatSignedNumber(value: number | null | undefined, decimals = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const sign = value === 0 ? "" : value > 0 ? "+" : "-";
  return `${sign}${formatAmount(Math.abs(value), "", decimals)}`;
}

/**
 * A decimal amount at `decimals` places, except that a non-zero value is never rounded away: a
 * notional of 1.238e-8 printed as "0" claims the order is worth nothing, and a reward/risk of
 * 0.004 printed as "0.00R" claims there is no reward. Below the base precision the full decimal
 * expansion is printed, so the text still parses back to the value it stands for. The expansion
 * stops two digits past the first significant one: a ratio computed from live figures
 * (49.31 / 99999.97 × 100) carries binary-float noise, and printing all twenty of its decimals
 * renders `0.04931001479300444%` — noise, not information.
 */
export function formatAmount(value: number | null | undefined, prefix = "", decimals = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs === 0) return `${prefix}${abs.toFixed(decimals)}`;
  const sub = abs < 0.5 * 10 ** -decimals;
  const needed = sub ? -Math.floor(Math.log10(abs)) + 1 : decimals;
  if (needed > 20) return `${prefix}${value.toExponential()}`;
  return `${prefix}${value.toLocaleString("en-US", {
    minimumFractionDigits: needed,
    maximumFractionDigits: sub ? Math.min(20, needed + 2) : decimals,
  })}`;
}

/**
 * Drawdown magnitude, always presented as a loss. A measured drawdown is never rounded away to
 * "0.00%" — only an exact zero prints unsigned — so a 0.004% drawdown stays visible.
 */
export function formatDrawdownPct(value: number | null | undefined, decimals = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const magnitude = Math.abs(value);
  if (magnitude === 0) return `${(0).toFixed(decimals)}%`;
  return `-${formatAmount(magnitude, "", decimals)}%`;
}

/** Unsigned percentage that never prints a non-zero ratio as zero. */
export function formatPct(value: number | null | undefined, decimals = 1): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${formatAmount(value, "", decimals)}%`;
}

/**
 * The paper engine re-marks open positions every 15s, so a mark older than this was not
 * refreshed: the row still carries its last valuation and must not read as a live quote.
 */
export const STALE_MARK_SECONDS = 90;

export function isStaleMark(ageSeconds: number | null | undefined): boolean {
  return typeof ageSeconds === "number" && Number.isFinite(ageSeconds) && ageSeconds > STALE_MARK_SECONDS;
}

/**
 * Coerce an untyped API field to a finite number, or null when it carries no measurement.
 * A missing metric stays unknown instead of collapsing to a measured zero.
 */
export function numOrNull(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/**
 * Prints a number with at least `minDigits` decimals so a dense column stays aligned, and never
 * rounds away digits the value actually needs. A level resting at 0.000001234 printed as
 * 0.00000123 claims liquidity at a price that is not in the book; a sub-tick spread printed at the
 * tick precision prints 0.00 and claims a free market. A value whose decimal form would overrun its
 * column falls back to the shortest exponential that still round-trips, so a wide number is never
 * truncated into its neighbour.
 */
export function exactNumber(value: number, minDigits: number, maxChars = 20): string {
  const plain = value.toLocaleString("en-US", {
    minimumFractionDigits: minDigits,
    maximumFractionDigits: 20,
  });
  // A plain form that no longer parses back to the value has rounded the measurement away —
  // 1e-25 prints as "0.00" at the 20-decimal ceiling — so the exponential stands in for it too.
  if (plain.length > maxChars || Number(plain.replace(/,/g, "")) !== value) {
    return value.toExponential();
  }
  return plain;
}

/**
 * Decimals for a size column, derived from the smallest size it has to print. A fixed precision
 * would render a 0.00011 BTC print as "0.00" — a trade that happened, shown as absent.
 */
export function smallestSizeDecimals(sizes: number[]): number {
  let min = Infinity;
  for (const size of sizes) {
    if (size > 0 && size < min) min = size;
  }
  if (!Number.isFinite(min)) return 4;
  return Math.min(8, Math.max(2, 1 - Math.floor(Math.log10(min))));
}

/** Wall-clock time of an ISO instant, or null when there is no usable instant to print. */
export function clockTime(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return null;
  return at.toLocaleTimeString("zh-CN", { hour12: false });
}

/**
 * Decimal places that preserve ~5 significant digits for the given magnitude.
 * Sub-cent assets (SHIB/PEPE style) need more decimals than a fixed rule allows;
 * large prices stay at 2 so table columns keep a stable width.
 */
export function significantPriceDigits(abs: number): number {
  if (abs <= 0) return 2;
  const digits = 5 - 1 - Math.floor(Math.log10(abs));
  return Math.min(8, Math.max(2, digits));
}

/**
 * Institutional financial price formatter with deterministic fixed decimal places
 * so numbers align cleanly down every table column.
 */
export function formatPrice(
  value: number | null | undefined,
  symbol?: string,
  opts?: { withPrefix?: boolean }
): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const withPrefix = opts?.withPrefix ?? true;
  const pfx = withPrefix && symbol ? currencyPrefixForSymbol(symbol) : "";
  const abs = Math.abs(value);
  const digits = significantPriceDigits(abs);

  return `${pfx}${value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

/**
 * Compact turnover / liquidity formatter (B / M / K) — never renders "$0M" for sub-$1M assets.
 * Uses locale compact notation so boundaries such as 999,999 print as "$1M" instead of "$1000K".
 */
export function formatVolume(value: number | null | undefined, prefix = "$"): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs < 1) return formatAmount(value, prefix, 2);
  const compact = new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: abs >= 1e9 ? 2 : abs >= 1e6 ? 2 : 1,
  }).format(value);
  return `${prefix}${compact}`;
}

const STATUS_CN: Record<string, string> = {
  succeeded: "已完成",
  completed: "已完成",
  running: "运行中",
  active: "运行中",
  healthy: "正常",
  normal: "正常",
  ok: "正常",
  allow: "放行",
  pass: "已通过",
  passed: "已通过",
  ready: "已就绪",
  not_ready: "待达标",
  warning: "预警",
  warn: "预警",
  unavailable: "不可测",
  unknown: "未知",
  restricted: "已限流",
  rate_limited: "已限流",
  blocked: "已拦截",
  standby: "待机",
  pending: "排队中",
  queued: "排队中",
  paused: "已暂停",
  stopped: "已停止",
  failed: "失败",
  error: "异常",
  cancelled: "已取消",
  timeout: "已超时",
  draft: "草稿",
  validated: "已校验",
  backtested: "已回测",
  paper: "模拟运行",
  paper_running: "模拟运行中",
  paper_passed: "模拟通过",
  live_pending: "待实盘审批",
  live_small: "小仓实盘中",
  live_full: "全仓实盘",
  rejected: "已驳回",
  approved: "已批准",
  confirmed: "已确认",
  applied: "已应用",
  submitted: "已提交",
  superseded: "已被替代",
  expired: "已过期",
  archived: "已归档",
  enabled: "已启用",
  disabled: "已停用",
  inactive: "未激活",
  degraded: "降级",
  shadow: "影子对照",
  // Readiness ladder (live_readiness_service.grand_status)
  not_live: "未实盘",
  needs_config: "待配置",
  needs_validation: "待验证",
  ready_for_live: "可实盘",
  // Readiness gate values
  unconfigured: "未配置",
  not_configured: "未配置",
  optional: "可选",
  "unconfigured (optional)": "未配置（可选）",
  none: "无",
  online: "在线",
  available: "可用",
  probe_error: "探测异常",
  unverified: "未验证",
  "invalid id": "ID 非法",
  "not configured": "未配置",
  "connection error": "连接失败",
  "no response": "无响应",
  "no version": "无版本",
};

export function formatStatusCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase();
  return STATUS_CN[key] ?? raw;
}

const ORDER_STATUS_CN: Record<string, string> = {
  new: "已报单",
  pending: "待成交",
  pending_new: "待成交",
  accepted: "已受理",
  submitted: "已提交",
  open: "未成交",
  partially_filled: "部分成交",
  partial_filled: "部分成交",
  filled: "已成交",
  closed: "已关闭",
  canceled: "已撤销",
  cancelled: "已撤销",
  cancelling: "撤单中",
  pending_cancel: "撤单中",
  rejected: "已拒绝",
  expired: "已过期",
  replaced: "已改单",
};

/** Order lifecycle wording; an unlisted status falls back to the generic status dictionary. */
export function formatOrderStatusCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase();
  return ORDER_STATUS_CN[key] ?? formatStatusCn(raw);
}

const ORDER_TYPE_CN: Record<string, string> = {
  market: "市价",
  limit: "限价",
  stop: "止损",
  stop_loss: "止损",
  stop_market: "止损市价",
  stop_limit: "止损限价",
  take_profit: "止盈",
  take_profit_market: "止盈市价",
};

export function formatOrderTypeCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase();
  return ORDER_TYPE_CN[key] ?? raw;
}

export function formatSideLabelCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase();
  if (key === "long" || key === "buy") return "做多";
  if (key === "short" || key === "sell") return "做空";
  return raw;
}

/**
 * A market-style order has no limit price to quote — stop-market and take-profit-market included.
 * Only these may print 市价 when the price field is empty; any other order with no price has an
 * unknown price, not a market one.
 */
export function isMarketOrderType(raw: string | null | undefined): boolean {
  return (raw ?? "").trim().toLowerCase().includes("market");
}

const TRADING_MODE_CN: Record<string, string> = {
  spot: "现货",
  margin: "杠杆",
  futures: "合约",
};

/** The venue's trading mode; an undeclared mode stays unknown rather than defaulting to 现货. */
export function formatTradingModeCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  return TRADING_MODE_CN[raw.trim().toLowerCase()] ?? raw;
}

const RUN_MODE_CN: Record<string, string> = {
  paper: "模拟运行",
  dry_run: "模拟运行",
  broker_demo: "券商模拟",
  live: "实盘",
  live_full: "实盘",
  live_small: "小仓实盘",
  backtest: "回测",
};

/**
 * A run mode is real money or it is not, so an unrecognised mode is returned verbatim rather than
 * falling through to a simulated label — `live_small` / `live_full` must never read as 模拟.
 */
export function formatRunModeCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  return RUN_MODE_CN[key] ?? raw;
}

const SOURCE_TYPE_CN: Record<string, string> = {
  scanner: "全市场扫描",
  market_scanner: "全市场扫描",
  strategy_paper: "策略模拟盘",
  strategy: "策略信号",
  manipulation: "反操纵雷达",
  manipulation_radar: "反操纵雷达",
  ai_research: "AI 投研",
  research: "AI 投研",
  ai_studio: "AI 投研室",
  trading_agents: "AI 投研代理",
  tradingagents: "AI 投研代理",
  agent: "AI 代理",
  manual_combat: "作战终端自选",
  combat_terminal: "作战终端",
  manual: "手动",
  canvas: "画布",
  signal_center: "信号中心",
  unified_paper: "统一模拟盘",
  ai_copilot: "AI 副驾",
  failure_cluster: "失败聚类",
  paper: "模拟盘",
};

/**
 * Where a signal or a position came from. One dictionary for every page: the same source used to
 * read as three different names depending on which screen rendered it. A deployment-scoped paper
 * position carries its deployment id inside `source_type`, so the whole prefix collapses to one
 * label. An unlisted value falls through to the run-mode wording and then to the raw string.
 */
export function formatSourceTypeCn(raw: string | null | undefined): string {
  if (!raw) return "未知来源";
  const key = raw.trim().toLowerCase();
  if (key.startsWith("deployment:")) return "策略部署";
  return SOURCE_TYPE_CN[key] ?? formatRunModeCn(raw);
}

const EXIT_REASON_CN: Record<string, string> = {
  stop_loss: "硬止损触发",
  stoploss: "硬止损触发",
  trailing_stop_loss: "移动止损",
  trailing_stop: "移动止损",
  take_profit: "止盈触发",
  roi: "目标止盈",
  exit_signal: "策略平仓信号",
  sell_signal: "策略卖出信号",
  force_exit: "强制平仓",
  timeout: "持仓超时退出",
  emergency_stop: "风控熔断退出",
  manual: "手动平仓",
  end_of_test: "回测结束平仓",
};

export function formatExitReasonCn(raw: string | null | undefined): string {
  if (!raw) return "—";
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  return EXIT_REASON_CN[key] ?? raw;
}

const HOTSPOT_SOURCE_CN: Record<string, string> = {
  cls_cn: "东方财富 7×24",
  crypto_rss: "CoinTelegraph",
  fear_greed: "恐慌贪婪指数",
  cryptopanic: "CryptoPanic",
  cryptocompare_news: "CryptoCompare 新闻",
  cryptocompare_social: "CryptoCompare 社交",
  finnhub: "Finnhub 快讯",
  tiingo: "Tiingo 资讯",
  lunarcrush: "LunarCrush",
  x: "X 社交",
  twitter: "X 社交",
  news: "财经快讯",
  social: "社交舆情",
};

export function formatHotspotSourceCn(raw: string | null | undefined): string {
  if (!raw) return "情报源";
  const key = raw.trim().toLowerCase();
  return HOTSPOT_SOURCE_CN[key] ?? raw;
}

/** A feed item without a usable time prints nothing rather than an invented one. */
export function feedTimeCn(iso: string | null | undefined): { short: string; full: string } | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return {
    short: d.toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }),
    full: d.toLocaleString("zh-CN", { hour12: false }),
  };
}

/**
 * Chart time labels must not depend on the browser locale: the terminal is Chinese, so an en-US
 * browser prints the same axis as "25 / Jan / 2027". Mirrors the chart library's basis (UTC
 * components read as wall-clock) with the labels a zh-CN browser produces, so every client shows
 * the same axis. Returns null for a time shape it does not own, which falls back to the library
 * default instead of guessing.
 */
export function formatChartTickMark(time: unknown, tickMarkType: number): string | null {
  const parts = readChartTimeParts(time);
  if (!parts) return null;
  const { year, month, day, hours, minutes, seconds } = parts;
  const two = (n: number) => String(n).padStart(2, "0");
  // 0 Year · 1 Month · 2 DayOfMonth · 3 Time · 4 TimeWithSeconds (lightweight-charts TickMarkType)
  switch (tickMarkType) {
    case 0:
      return `${year}年`;
    case 1:
      return `${month}月`;
    case 2:
      return `${day}日`;
    case 3:
      return `${two(hours)}:${two(minutes)}`;
    case 4:
      return `${two(hours)}:${two(minutes)}:${two(seconds)}`;
    default:
      return null;
  }
}

/**
 * Crosshair time label, under the same locale rule as the axis. The library's default prints
 * "01 1月 '27" next to an axis that reads "2027年", and it changes with the browser locale.
 */
export function formatChartCrosshairTime(time: unknown): string {
  const parts = readChartTimeParts(time);
  if (!parts) return "";
  const two = (n: number) => String(n).padStart(2, "0");
  const date = `${parts.year}-${two(parts.month)}-${two(parts.day)}`;
  if (typeof time !== "number") return date;
  const clock = `${two(parts.hours)}:${two(parts.minutes)}`;
  return parts.seconds === 0 ? `${date} ${clock}` : `${date} ${clock}:${two(parts.seconds)}`;
}

function readChartTimeParts(
  time: unknown
): { year: number; month: number; day: number; hours: number; minutes: number; seconds: number } | null {
  if (typeof time === "number" && Number.isFinite(time)) {
    const d = new Date(time * 1000);
    if (Number.isNaN(d.getTime())) return null;
    return {
      year: d.getUTCFullYear(),
      month: d.getUTCMonth() + 1,
      day: d.getUTCDate(),
      hours: d.getUTCHours(),
      minutes: d.getUTCMinutes(),
      seconds: d.getUTCSeconds(),
    };
  }
  if (typeof time === "string") {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(time);
    if (!m) return null;
    return { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]), hours: 0, minutes: 0, seconds: 0 };
  }
  if (time && typeof time === "object" && "year" in time && "month" in time && "day" in time) {
    const bd = time as { year: number; month: number; day: number };
    return { year: bd.year, month: bd.month, day: bd.day, hours: 0, minutes: 0, seconds: 0 };
  }
  return null;
}
