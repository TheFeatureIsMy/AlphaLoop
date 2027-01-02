import assert from "node:assert/strict";
import {
  ACCOUNT_BASE_CURRENCY,
  ACCOUNT_BASE_CURRENCY_CODE,
  clockTime,
  exactNumber,
  formatAmount,
  formatChartCrosshairTime,
  formatChartTickMark,
  formatExitReasonCn,
  formatHotspotSourceCn,
  formatOrderStatusCn,
  formatOrderTypeCn,
  formatPct,
  formatPrice,
  formatSideLabelCn,
  formatSignedCurrency,
  formatSignedPct,
  formatSourceTypeCn,
  formatStatusCn,
  formatTradingModeCn,
  formatVolume,
  isMarketOrderType,
  isStaleMark,
  marketCurrencySymbol,
  significantPriceDigits,
  smallestSizeDecimals,
  STALE_MARK_SECONDS,
} from "@/lib/format";

export const tests: Array<[string, () => void]> = [
  [
    "formatSignedCurrency places sign before currency prefix",
    () => {
      assert.equal(formatSignedCurrency(-62.7), "-$62.70");
      assert.equal(formatSignedCurrency(75.2), "+$75.20");
      assert.equal(formatSignedCurrency(0), "$0.00");
      assert.equal(formatSignedCurrency(-1234.5, "¥", 2), "-¥1,234.50");
      assert.equal(formatSignedCurrency(null), "—");
      assert.equal(formatSignedCurrency(Number.NaN), "—");
    },
  ],
  [
    "global account base currency stays USD while marketCurrencySymbol maps quotes",
    () => {
      assert.equal(ACCOUNT_BASE_CURRENCY, "$");
      assert.equal(ACCOUNT_BASE_CURRENCY_CODE, "USD");
      assert.equal(marketCurrencySymbol("a_share"), "¥");
      assert.equal(marketCurrencySymbol("hk_stock"), "HK$");
      assert.equal(marketCurrencySymbol("us_stock"), "$");
      assert.equal(marketCurrencySymbol("crypto"), "$");
      assert.equal(marketCurrencySymbol("all"), "$");
    },
  ],
  [
    "formatPrice handles multi-market prefixes and small crypto decimals",
    () => {
      assert.equal(formatPrice(84500.5, "BTC/USDT"), "$84,500.50");
      // Five significant digits, so a sub-cent price is never printed at its rounded neighbour.
      assert.equal(formatPrice(0.00012, "PEPE/USDT"), "$0.00012000");
      assert.equal(formatPrice(0.216, "DIA/USDT"), "$0.21600");
      assert.equal(formatPrice(1520.5, "600519.SH"), "¥1,520.50");
      assert.equal(formatPrice(385.2, "00700.HK"), "HK$385.20");
      assert.equal(formatPrice(undefined, "NVDA"), "—");
    },
  ],
  [
    "formatVolume compacts B/M/K without turning small numbers into $0M",
    () => {
      assert.equal(formatVolume(2_500_000_000, "$"), "$2.5B");
      assert.equal(formatVolume(14_250_000, "¥"), "¥14.25M");
      assert.equal(formatVolume(42_000, "HK$"), "HK$42K");
      assert.equal(formatVolume(850, "$"), "$850");
      // A value one unit below a boundary must not print as "$1000K".
      assert.equal(formatVolume(999_999, "$"), "$1M");
      assert.equal(formatVolume(0.004, "$"), "$0.0040");
      assert.equal(formatVolume(null), "—");
    },
  ],
  [
    "formatAmount never prints a non-zero amount as zero",
    () => {
      assert.equal(formatAmount(1234.567, "$"), "$1,234.57");
      assert.equal(formatAmount(0, "$"), "$0.00");
      // A 1.238e-8 notional rendered as "0" would claim the order is worth nothing.
      assert.equal(formatAmount(1.238e-8, "$"), "$0.00000001238");
      assert.equal(formatAmount(0.004, ""), "0.0040");
      assert.equal(formatAmount(2.5, ""), "2.50");
      assert.equal(formatAmount(1e-30, ""), "1e-30");
      assert.equal(formatAmount(null), "—");
      assert.equal(formatAmount(Number.NaN), "—");
      // A ratio built from live figures carries binary-float noise; twenty decimals of it is
      // noise, not information, so the expansion stops two digits past the first significant one.
      assert.equal(formatAmount((49.31 / 99999.97) * 100, "", 0), "0.04931");
    },
  ],
  [
    "formatPct never prints a non-zero ratio as zero",
    () => {
      assert.equal(formatPct(8.123), "8.1%");
      // A 0.04% drawdown rendered as "0.0%" would claim there is no drawdown.
      assert.equal(formatPct(0.04), "0.040%");
      assert.equal(formatPct(0), "0.0%");
      assert.equal(formatPct(null), "—");
      // Exposure of 0.049% must not round to "0.0%" next to an open position.
      assert.equal(formatPct((49.31 / 99999.97) * 100, 1), "0.04931%");
      assert.equal(formatPct((49.31 / 99999.97) * 100, 2), "0.05%");
    },
  ],
  [
    "formatSignedPct keeps the sign and the magnitude of a non-zero ratio",
    () => {
      assert.equal(formatSignedPct(8.123), "+8.12%");
      assert.equal(formatSignedPct(-8.123), "-8.12%");
      assert.equal(formatSignedPct(0), "0.00%");
      // Neither "0.00%" nor "-0.00%" may stand in for a measured drift.
      assert.equal(formatSignedPct(-0.0004), "-0.00040%");
      // Above the rounding threshold a plain round is honest: 0.0493% is 0.05%, not a zero.
      assert.equal(formatSignedPct(0.0493), "+0.05%");
      assert.equal(formatSignedPct(null), "—");
      assert.equal(formatSignedPct(Number.NaN), "—");
    },
  ],
  [
    "isStaleMark flags only a mark the engine stopped refreshing",
    () => {
      // The paper engine re-marks every 15s, so a fresh mark and a frozen one are far apart.
      assert.equal(isStaleMark(15), false);
      assert.equal(isStaleMark(STALE_MARK_SECONDS), false);
      assert.equal(isStaleMark(STALE_MARK_SECONDS + 1), true);
      assert.equal(isStaleMark(3600), true);
      // An absent or unparseable age is unknown, never a claim that the mark is live.
      assert.equal(isStaleMark(null), false);
      assert.equal(isStaleMark(undefined), false);
      assert.equal(isStaleMark(Number.NaN), false);
    },
  ],
  [
    "formatStatusCn and formatExitReasonCn localize backend statuses cleanly",
    () => {
      assert.equal(formatStatusCn("passed"), "已通过");
      assert.equal(formatStatusCn("READY"), "已就绪");
      assert.equal(formatStatusCn("blocked"), "已拦截");
      assert.equal(formatStatusCn("paper"), "模拟运行");
      assert.equal(formatStatusCn(null), "—");
      assert.equal(formatExitReasonCn("stop_loss"), "硬止损触发");
      assert.equal(formatExitReasonCn("emergency-stop"), "风控熔断退出");
      assert.equal(formatHotspotSourceCn("cls_cn"), "东方财富 7×24");
      assert.equal(formatHotspotSourceCn("crypto_rss"), "CoinTelegraph");
      assert.equal(formatHotspotSourceCn("fear_greed"), "恐慌贪婪指数");
    },
  ],
  [
    "formatChartTickMark prints the same Chinese axis labels on every browser locale",
    () => {
      const sec = Date.UTC(2027, 0, 1, 9, 30, 15) / 1000;
      assert.equal(formatChartTickMark(sec, 0), "2027年");
      assert.equal(formatChartTickMark(sec, 1), "1月");
      assert.equal(formatChartTickMark(sec, 2), "1日");
      assert.equal(formatChartTickMark(sec, 3), "09:30");
      assert.equal(formatChartTickMark(sec, 4), "09:30:15");
      assert.equal(formatChartTickMark("2026-12-29", 2), "29日");
      assert.equal(formatChartTickMark({ year: 2026, month: 12, day: 29 }, 2), "29日");
    },
  ],
  [
    "formatChartTickMark refuses a time shape it does not own",
    () => {
      assert.equal(formatChartTickMark(null, 2), null);
      assert.equal(formatChartTickMark(undefined, 2), null);
      assert.equal(formatChartTickMark("yesterday", 2), null);
      assert.equal(formatChartTickMark({}, 2), null);
      assert.equal(formatChartTickMark(Number.NaN, 2), null);
      assert.equal(formatChartTickMark(0, 9), null);
    },
  ],
  [
    "formatChartCrosshairTime prints the same timestamp on every browser locale",
    () => {
      assert.equal(formatChartCrosshairTime(Date.UTC(2027, 0, 1, 9, 30, 15) / 1000), "2027-01-01 09:30:15");
      assert.equal(formatChartCrosshairTime(Date.UTC(2027, 0, 1, 9, 30, 0) / 1000), "2027-01-01 09:30");
      assert.equal(formatChartCrosshairTime("2026-12-29"), "2026-12-29");
      assert.equal(formatChartCrosshairTime({ year: 2026, month: 12, day: 29 }), "2026-12-29");
      // A shape it does not own prints nothing rather than a locale-formatted guess.
      assert.equal(formatChartCrosshairTime(null), "");
      assert.equal(formatChartCrosshairTime(Number.NaN), "");
    },
  ],
  [
    "order, side and venue formatters localize enums without inventing values",
    () => {
      assert.equal(formatOrderStatusCn("partially_filled"), "部分成交");
      assert.equal(formatOrderStatusCn("PENDING_NEW"), "待成交");
      assert.equal(formatOrderStatusCn("weird_status"), "weird_status");
      assert.equal(formatOrderStatusCn(null), "—");
      assert.equal(formatOrderTypeCn("STOP_MARKET"), "止损市价");
      assert.equal(formatOrderTypeCn(null), "—");
      assert.equal(formatSideLabelCn("LONG"), "做多");
      assert.equal(formatSideLabelCn("sell"), "做空");
      // Only a market-style order may print 市价 when the price field is empty.
      assert.equal(isMarketOrderType("market"), true);
      assert.equal(isMarketOrderType("STOP_MARKET"), true);
      assert.equal(isMarketOrderType("limit"), false);
      assert.equal(isMarketOrderType(null), false);
      assert.equal(formatTradingModeCn("futures"), "合约");
      // An undeclared venue mode is unknown, never 现货.
      assert.equal(formatTradingModeCn(null), "—");
    },
  ],
  [
    "formatSourceTypeCn gives one source one name on every page",
    () => {
      assert.equal(formatSourceTypeCn("market_scanner"), "全市场扫描");
      assert.equal(formatSourceTypeCn("SCANNER"), "全市场扫描");
      assert.equal(formatSourceTypeCn("deployment:42"), "策略部署");
      assert.equal(formatSourceTypeCn("deployment:42:partial"), "策略部署");
      assert.equal(formatSourceTypeCn("unified_paper"), "统一模拟盘");
      // An account mode falls through to the run-mode wording; broker demo is never 实盘.
      assert.equal(formatSourceTypeCn("broker_demo"), "券商模拟");
      assert.equal(formatSourceTypeCn("live"), "实盘");
      assert.equal(formatSourceTypeCn("mystery_feed"), "mystery_feed");
      assert.equal(formatSourceTypeCn(null), "未知来源");
    },
  ],
  [
    "exactNumber pads a dense column without dropping a digit the value needs",
    () => {
      assert.equal(exactNumber(49214.39, 2, 14), "49,214.39");
      assert.equal(exactNumber(1.5, 4, 20), "1.5000");
      // A level resting below the tick precision must not print as a price that is not in the book.
      assert.equal(exactNumber(0.000001234, 2, 20), "0.000001234");
      // A sub-tick spread must never print as 0.00, which would claim a free market.
      assert.equal(exactNumber(0.00000012, 2, 20), "0.00000012");
      for (const value of [49214.39, 0.000001234, 0.00000012, 1234.5, 0.1 + 0.2]) {
        const printed = exactNumber(value, 2, 20);
        assert.equal(Number(printed.replace(/,/g, "")), value, `round-trip failed for ${printed}`);
      }
    },
  ],
  [
    "exactNumber falls back to an exponential that still round-trips when the plain form overruns",
    () => {
      const wide = 123456789012.345;
      const printedWide = exactNumber(wide, 2, 10);
      assert.ok(printedWide.includes("e+"), printedWide);
      assert.equal(Number(printedWide), wide);

      // A value below 1e-20 has no plain form inside a 20-char column; printing its decimals
      // would show a real size as zero.
      const tiny = exactNumber(1e-25, 2, 20);
      assert.ok(!/^0\.0+$/.test(tiny), tiny);
      assert.equal(Number(tiny), 1e-25);
    },
  ],
  [
    "smallestSizeDecimals derives precision from the smallest size the column must print",
    () => {
      assert.equal(smallestSizeDecimals([0.5, 0.00011, 0.02]), 5);
      assert.equal(smallestSizeDecimals([12.5, 3]), 2);
      // No positive size means no measurement to derive precision from.
      assert.equal(smallestSizeDecimals([]), 4);
      assert.equal(smallestSizeDecimals([0, -1]), 4);
      assert.equal(smallestSizeDecimals([1e-12]), 8);
      for (const size of [0.00011, 12.5, 1e-9, 0.5]) {
        const printed = exactNumber(size, smallestSizeDecimals([size]), 20);
        assert.equal(Number(printed.replace(/,/g, "")), size, `round-trip failed for ${printed}`);
      }
    },
  ],
  [
    "clockTime prints wall-clock time, and nothing when there is no usable instant",
    () => {
      assert.equal(clockTime(null), null);
      assert.equal(clockTime(undefined), null);
      assert.equal(clockTime(""), null);
      assert.equal(clockTime("yesterday"), null);

      const iso = "2026-01-01T12:34:56Z";
      const at = new Date(iso);
      const expected = [at.getHours(), at.getMinutes(), at.getSeconds()]
        .map((part) => String(part).padStart(2, "0"))
        .join(":");
      assert.equal(clockTime(iso), expected);
    },
  ],
  [
    "significantPriceDigits keeps about five significant digits at every magnitude",
    () => {
      assert.equal(significantPriceDigits(49214.39), 2);
      assert.equal(significantPriceDigits(1.2345), 4);
      assert.equal(significantPriceDigits(0.000012345), 8);
      assert.equal(significantPriceDigits(0), 2);
      assert.equal(significantPriceDigits(-1), 2);
      for (const price of [49214.39, 1.2345, 0.000012345, 0.5]) {
        const printed = exactNumber(price, significantPriceDigits(price), 20);
        assert.equal(Number(printed.replace(/,/g, "")), price, `round-trip failed for ${printed}`);
      }
    },
  ],
];
