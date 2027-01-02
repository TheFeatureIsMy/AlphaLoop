import { useEffect, useId, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Calculator,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  Pause,
  Play,
  Rocket,
  ShieldCheck,
  Square,
  Trash2,
  Zap,
} from "lucide-react";
import { DEPTH_STALE_AFTER_S, useDepthBook } from "@/components/desk/DepthLadder";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useActiveContext } from "@/lib/activeContext";
import { formatAmount, formatPct, formatPrice, formatStatusCn } from "@/lib/format";
import { useSubmitBrokerOrder } from "@/lib/hooks";
import { currencyPrefixForSymbol } from "@/lib/market";
import { useToast } from "@/lib/toast";
import { isTickFresh, useMarketTickStream, type LiveTick } from "@/lib/useMarketStream";
import {
  useControlDeployment,
  useDeleteDeployment,
  useExecutionDriversStatus,
  useFetchNautilusBundle,
  usePaperBrokerAccount,
  usePositionSizer,
  useStrategyDeployments,
  type PositionSizeResponse,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

const QUICK_SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA"];

/** A depth level the user clicked, published by the page that owns both the book and the ticket. */
export interface PickedLevel {
  /** Monotonic, so two clicks on the same price both register and a re-render never re-applies one. */
  seq: number;
  /** The symbol whose book the level came from, so it can never be filled into another market. */
  symbol: string;
  price: number;
}

/**
 * Right-rail Unified Quick Order Ticket (Paper / Broker Demo / Live)
 * with inline collapsible Institutional R-Multiple Position Sizer.
 */
export function QuickOrderTicketCard({
  onOrderPlaced,
  ticksBySymbol,
  pickedLevel,
}: {
  onOrderPlaced?: (status: "pending" | "filled") => void;
  /** Supplied by a parent that already owns the tick stream, so the page opens one socket, not two. */
  ticksBySymbol?: Record<string, LiveTick>;
  /** A price clicked in the order book. Applied once, verbatim, and only to its own symbol. */
  pickedLevel?: PickedLevel | null;
}) {
  const [searchParams] = useSearchParams();
  const { activeSymbol, setActiveSymbol, accountMode } = useActiveContext();
  const { notify } = useToast();
  // Pairs each visible field label with its control; ids stay unique if two tickets ever mount.
  const uid = useId();

  const { data: paperAccount } = usePaperBrokerAccount();
  const sizer = usePositionSizer();
  const submitOrder = useSubmitBrokerOrder();
  const marketStream = useMarketTickStream(ticksBySymbol == null);
  const ticks = ticksBySymbol ?? marketStream.ticksBySymbol;

  const urlSym = searchParams.get("symbol");
  const isPaperMode = accountMode === "paper";

  const [symbol, setSymbol] = useState(urlSym || activeSymbol || "BTC/USDT");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [orderType, setOrderType] = useState<"market" | "limit">("market");
  const [provider, setProvider] = useState<string>(isPaperMode ? "paper" : "auto");
  const [qty, setQty] = useState("0.01");
  const [limitPrice, setLimitPrice] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [orderLeverage, setOrderLeverage] = useState<number>(1);
  const [marginMode, setMarginMode] = useState<"cash" | "isolated" | "cross" | "reg_t_2x" | "day_trade_4x">("cash");
  const [confirmLiveModal, setConfirmLiveModal] = useState(false);

  // Collapsible R-Multiple Position Sizer
  const [showSizer, setShowSizer] = useState(false);
  const [equity, setEquity] = useState("");
  const [riskPct, setRiskPct] = useState("1.0");
  const [leverage, setLeverage] = useState("1");
  const [sizerEntry, setSizerEntry] = useState("");
  const [sizeRes, setSizeRes] = useState<PositionSizeResponse | null>(null);

  // The URL only seeds the symbol once. After that `activeSymbol` is the shared source of truth, so
  // the market context panel and this ticket can never name different symbols.
  const appliedUrlSym = useRef<string | null>(null);
  useEffect(() => {
    if (urlSym && urlSym !== appliedUrlSym.current) {
      appliedUrlSym.current = urlSym;
      setActiveSymbol(urlSym.toUpperCase());
      return;
    }
    if (activeSymbol) setSymbol(activeSymbol);
  }, [urlSym, activeSymbol, setActiveSymbol]);

  const appliedPick = useRef<number | null>(null);

  useEffect(() => {
    setProvider(isPaperMode ? "paper" : "auto");
    if (isPaperMode && paperAccount?.equity) {
      setEquity(String(Math.round(paperAccount.equity)));
    }
  }, [isPaperMode, paperAccount?.equity]);

  const effectiveProvider = isPaperMode ? "paper" : provider;
  const cleanSym = symbol.trim().toUpperCase();
  const isCryptoSym = cleanSym.includes("/") || /(USDT|USDC|FDUSD|-PERP)$/.test(cleanSym);
  const isAShareSym = /\.(SH|SZ|BJ)$/.test(cleanSym) || /^\d{6}$/.test(cleanSym);
  const isUSSym = !isCryptoSym && !isAShareSym && !cleanSym.endsWith(".HK");
  const qtyNum = Number(qty);
  const limitNum = Number(limitPrice);
  const slNum = stopLoss ? Number(stopLoss) : undefined;
  const tpNum = takeProfit ? Number(takeProfit) : undefined;
  const effLeverage = isAShareSym
    ? 1
    : isUSSym
    ? marginMode === "day_trade_4x"
      ? 4
      : marginMode === "reg_t_2x"
      ? 2
      : 1
    : Math.max(1, Math.min(20, orderLeverage));
  const ccyPrefix = currencyPrefixForSymbol(cleanSym);
  const liveTick = ticks[cleanSym];
  const liveRefPrice = isTickFresh(liveTick) ? liveTick.price : null;
  // The ladder beside the chart is a venue quote too, so a market order's notional falls back to a
  // fresh book mid instead of claiming no quote exists on a page that shows a live book. The book
  // is only fetched while it is actually needed.
  const needBookQuote = orderType === "market" && liveRefPrice == null && cleanSym.length > 0;
  const depthQ = useDepthBook(cleanSym, needBookQuote);
  const bookMid = (() => {
    const book = depthQ.data;
    if (!book || book.state !== "healthy") return null;
    const ageS = (Date.now() - new Date(book.as_of).getTime()) / 1000;
    if (!Number.isFinite(ageS) || ageS > DEPTH_STALE_AFTER_S) return null;
    const mid =
      book.mid != null && Number.isFinite(book.mid) && book.mid > 0
        ? book.mid
        : book.best_bid != null && book.best_ask != null && book.best_bid > 0 && book.best_ask >= book.best_bid
        ? (book.best_bid + book.best_ask) / 2
        : null;
    return mid != null && Number.isFinite(mid) && mid > 0 ? mid : null;
  })();
  const marketRefPrice = liveRefPrice ?? bookMid;
  // A market order has no typed price, so the notional can only be resolved from a fresh quote.
  const refPrice = orderType === "limit" ? (limitNum > 0 ? limitNum : null) : marketRefPrice;
  const estNotional = refPrice != null && Number.isFinite(qtyNum) && qtyNum > 0 ? refPrice * qtyNum : null;
  const estMargin = estNotional != null ? estNotional / effLeverage : null;
  // The sizer owns the liquidation formula; show its number only while it still matches this ticket.
  const sizerEntryNum = Number(sizerEntry || limitPrice);
  const sizeResMatchesTicket =
    sizeRes != null &&
    sizeRes.symbol === cleanSym &&
    sizeRes.side === side &&
    Math.abs(sizeRes.leverage - effLeverage) < 1e-6 &&
    Number.isFinite(sizerEntryNum) &&
    sizerEntryNum > 0 &&
    Math.abs(sizeRes.entry_price - sizerEntryNum) <= Math.max(1e-6, Math.abs(sizerEntryNum) * 1e-6);
  const estLiqPrice = sizeResMatchesTicket ? sizeRes.est_liquidation_price ?? null : null;
  const estNotionalHint =
    estNotional != null
      ? undefined
      : refPrice == null
      ? orderType === "limit"
        ? "未填写限价，名义价值与保证金无法估算"
        : "暂无实时报价，市价单的名义价值与保证金无法估算"
      : "未填写有效数量，名义价值与保证金无法估算";

  useEffect(() => {
    if (!pickedLevel || pickedLevel.seq === appliedPick.current) return;
    // Consumed even when refused: a later symbol change must never retroactively fill a price the
    // user did not pick for that symbol.
    appliedPick.current = pickedLevel.seq;
    if (pickedLevel.symbol !== cleanSym) {
      notify(
        "盘口与委托标的不一致",
        `该档位属于 ${pickedLevel.symbol}，当前委托标的为 ${cleanSym}，未填入限价。`,
        "amber"
      );
      return;
    }
    setOrderType("limit");
    // Shortest round-trip text for the double, so the ticket's price is the venue's price.
    setLimitPrice(String(pickedLevel.price));
  }, [pickedLevel, cleanSym, notify]);

  const blockers: string[] = [];
  if (!cleanSym) blockers.push("请填写标的");
  if (!Number.isFinite(qtyNum) || qtyNum <= 0) blockers.push("请填写有效的委托数量");
  if (orderType === "limit" && !(limitNum > 0)) blockers.push("请填写限价价格");
  if (orderType === "market" && marketRefPrice == null) blockers.push("暂无该标的实时报价，无法确认名义金额");
  if (stopLoss && !(slNum != null && slNum > 0)) blockers.push("止损价必须为正数");
  if (takeProfit && !(tpNum != null && tpNum > 0)) blockers.push("止盈价必须为正数");
  if (refPrice != null) {
    if (slNum != null && slNum > 0) {
      if (side === "buy" && slNum >= refPrice) blockers.push("做多止损价必须低于入场价");
      if (side === "sell" && slNum <= refPrice) blockers.push("做空止损价必须高于入场价");
    }
    if (tpNum != null && tpNum > 0) {
      if (side === "buy" && tpNum <= refPrice) blockers.push("做多止盈价必须高于入场价");
      if (side === "sell" && tpNum >= refPrice) blockers.push("做空止盈价必须低于入场价");
    }
  }
  const submitBlocked = blockers.length > 0;

  const executeOrder = () => {
    if (submitBlocked) {
      notify("请先修正委托参数", blockers[0], "amber");
      return;
    }

    submitOrder.mutate(
      {
        symbol: cleanSym,
        side,
        qty: qtyNum,
        order_type: orderType,
        limit_price: orderType === "limit" ? limitNum : undefined,
        provider_name: effectiveProvider === "auto" ? undefined : effectiveProvider,
        stop_loss: slNum && slNum > 0 ? slNum : undefined,
        take_profit: tpNum && tpNum > 0 ? tpNum : undefined,
        leverage: effLeverage,
        margin_mode: isCryptoSym
          ? effLeverage > 1
            ? marginMode === "cross"
              ? "cross"
              : "isolated"
            : "cash"
          : isUSSym
          ? marginMode === "reg_t_2x" || marginMode === "day_trade_4x"
            ? marginMode
            : "cash"
          : "cash",
      },
      {
        onSuccess: (res) => {
          const r = (res ?? {}) as {
            provider?: string;
            order_id?: string;
            status?: string;
            fill_price?: number | null;
            limit_price?: number | null;
            bracket_mode?: string;
          };
          const isPending = r.status === "pending";
          const bracketNote =
            r.bracket_mode === "exchange_native"
              ? " · 已挂交易所原生止盈止损"
              : r.bracket_mode === "broker_bridge"
              ? " · 已透传券商止损"
              : "";
          if (isPending) {
            notify(
              "限价挂单已提交",
              `${cleanSym} ${side === "buy" ? "做多" : "做空"} × ${qtyNum} @ ${r.limit_price ?? limitNum}，已进入「当前委托 / 挂单」等待成交`,
              "amber"
            );
            onOrderPlaced?.("pending");
          } else {
            notify(
              effectiveProvider === "paper" ? "模拟委托已成交" : "交易委托已提交",
              `${(r.provider || effectiveProvider).toUpperCase()} · ${cleanSym} × ${qtyNum}${
                r.fill_price ? ` @ ${r.fill_price}` : ""
              }${bracketNote}`,
              "bull"
            );
            onOrderPlaced?.("filled");
          }
        },
        onError: (e) =>
          notify("委托被拒", e instanceof Error ? e.message : "请检查行情报价、通道配置或风控锁", "bear"),
      }
    );
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (submitBlocked) return;
    if (effectiveProvider === "paper") {
      executeOrder();
    } else {
      setConfirmLiveModal(true);
    }
  };

  const handleCalculateSize = () => {
    const ep = Number(sizerEntry || limitPrice);
    const sl = Number(stopLoss);
    const eq = Number(equity);
    const rp = Number(riskPct);
    if (!ep || !sl || !eq || !rp) {
      notify("请补全测算参数", "需填写入场价、止损价、账户净值与单笔风险 %", "amber");
      return;
    }
    sizer.mutate(
      {
        symbol: cleanSym,
        side,
        entry_price: ep,
        stop_loss: sl,
        take_profit: takeProfit ? Number(takeProfit) : undefined,
        account_equity: eq,
        risk_pct: rp,
        leverage: Number(leverage) || 1,
      },
      {
        onSuccess: (res) => {
          setSizeRes(res);
          if (res.recommended_qty > 0) {
            setQty(String(res.recommended_qty));
            if (orderType === "limit" && !limitPrice) {
              setLimitPrice(String(ep));
            }
          }
        },
        onError: (e) => notify("仓位测算失败", e instanceof Error ? e.message : "请检查止损方向", "bear"),
      }
    );
  };

  return (
    <>
      {/* `overflow-clip` (not `overflow-hidden`): clipping must not create a scroll container, or the
          sticky submit bar below would resolve against this card instead of the order rail. */}
      <VoltCard className="overflow-clip" data-fab-avoid>
        <div className="flex items-center justify-between gap-2 border-b border-border bg-surface/45 px-4 py-3">
          <div className="flex items-center gap-2">
            <Zap className="size-4 text-accent-text" />
            <span className="font-display text-[13.5px] font-bold text-text">快速下单</span>
          </div>
          <span
            className={cn(
              "rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-semibold",
              isPaperMode
                ? "border-accent/35 bg-accent-soft text-accent-text"
                : accountMode === "broker_demo"
                ? "border-warn/35 bg-warn/15 text-warn"
                : "border-danger/40 bg-danger/15 text-danger"
            )}
          >
            {isPaperMode ? "模拟账本 · 免真钱" : accountMode === "broker_demo" ? "券商模拟通道" : "实盘通道"}
          </span>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3 p-4">
          {/* Order Type Tabs */}
          <div className="grid grid-cols-2 gap-1 rounded-lg border border-border bg-surface p-0.5 font-mono text-[11.5px]">
            <button
              type="button"
              onClick={() => setOrderType("market")}
              className={cn(
                "rounded-md py-1.5 font-semibold transition",
                orderType === "market" ? "bg-card text-text shadow-sm" : "text-text-3 hover:text-text"
              )}
            >
              市价成交
            </button>
            <button
              type="button"
              onClick={() => setOrderType("limit")}
              className={cn(
                "rounded-md py-1.5 font-semibold transition",
                orderType === "limit" ? "bg-card text-text shadow-sm" : "text-text-3 hover:text-text"
              )}
            >
              限价挂单
            </button>
          </div>

          {/* Direction Toggle */}
          <div className="grid grid-cols-2 gap-1.5 font-mono text-[12px]">
            <button
              type="button"
              onClick={() => setSide("buy")}
              className={cn(
                "rounded-lg border py-2 font-bold transition",
                side === "buy"
                  ? "border-bull/50 bg-bull text-on-bull shadow-sm"
                  : "border-border bg-surface text-text-3 hover:text-text"
              )}
            >
              买入 / 做多
            </button>
            <button
              type="button"
              onClick={() => setSide("sell")}
              className={cn(
                "rounded-lg border py-2 font-bold transition",
                side === "sell"
                  ? "border-bear/50 bg-bear text-on-bear shadow-sm"
                  : "border-border bg-surface text-text-3 hover:text-text"
              )}
            >
              卖出 / 做空
            </button>
          </div>

          {/* Symbol + Quick Presets */}
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label htmlFor={`${uid}-symbol`} className="font-mono text-[10.5px] text-text-3">标的</label>
              <div className="flex items-center gap-1">
                {QUICK_SYMBOLS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => {
                      setSymbol(s);
                      setActiveSymbol(s);
                    }}
                    className={cn(
                      "inline-flex min-h-[24px] items-center rounded px-1.5 py-0.5 font-mono text-[10px] transition",
                      cleanSym === s
                        ? "bg-accent-soft font-semibold text-accent-text"
                        : "bg-surface text-text-3 hover:text-text"
                    )}
                  >
                    {s.replace("/USDT", "")}
                  </button>
                ))}
              </div>
            </div>
            <input
              id={`${uid}-symbol`}
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              onBlur={() => setActiveSymbol(symbol)}
              onKeyDown={(e) => {
                if (e.key === "Enter") setActiveSymbol(symbol);
              }}
              placeholder="BTC/USDT / NVDA / 600519.SH"
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 font-mono text-[12.5px] font-bold uppercase text-text focus:border-accent"
            />
          </div>

          {/* Broker Selector (only shown in non-paper mode) */}
          {!isPaperMode && (
            <div>
              <label htmlFor={`${uid}-provider`} className="mb-1 block font-mono text-[10.5px] text-text-3">路由通道</label>
              <select
                id={`${uid}-provider`}
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] text-text focus:border-accent"
              >
                <option value="auto">自动按市场路由（OKX / Alpaca / 富途）</option>
                <option value="okx">OKX V5</option>
                <option value="alpaca">Alpaca 美股</option>
                <option value="futu">富途港美股</option>
              </select>
            </div>
          )}

          {/* Price (limit) + Qty */}
          <div className={cn("grid gap-2", orderType === "limit" ? "grid-cols-2" : "grid-cols-1")}>
            {orderType === "limit" && (
              <div>
                <label htmlFor={`${uid}-limit`} className="mb-1 block font-mono text-[10.5px] text-text-3">限价价格</label>
                <input
                  id={`${uid}-limit`}
                  type="number"
                  step="any"
                  value={limitPrice}
                  onChange={(e) => setLimitPrice(e.target.value)}
                  placeholder="触发成交价"
                  className="tnum h-9 w-full rounded-lg border border-accent/45 bg-surface px-2.5 font-mono text-[12.5px] text-text focus:border-accent"
                />
              </div>
            )}
            <div>
              <label htmlFor={`${uid}-qty`} className="mb-1 block font-mono text-[10.5px] text-text-3">
                数量 ({cleanSym.includes("/") ? cleanSym.split("/")[0] : "股/张"})
              </label>
              <input
                id={`${uid}-qty`}
                type="number"
                min="0.0001"
                step="any"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                placeholder="如 0.05 或 10"
                className="tnum h-9 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12.5px] text-text focus:border-accent"
              />
            </div>
          </div>

          {/* Market-Adaptive Leverage (Crypto Perpetual) & Margin (US Stock) Selector */}
          {isCryptoSym && (
            <div className="rounded-lg border border-border bg-surface/65 p-2.5">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="font-mono text-[10.5px] text-text-3">合约杠杆倍数</span>
                {effLeverage > 1 ? (
                  <div className="flex items-center gap-1">
                    {(["isolated", "cross"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => setMarginMode(m)}
                        className={cn(
                          "inline-flex min-h-[24px] items-center rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold transition",
                          (marginMode === m || (m === "isolated" && marginMode !== "cross"))
                            ? "bg-accent-soft text-accent-text"
                            : "text-text-3 hover:text-text"
                        )}
                      >
                        {m === "isolated" ? "逐仓" : "全仓"}
                      </button>
                    ))}
                  </div>
                ) : (
                  // 1x submits `margin_mode: "cash"`, so a highlighted 逐仓/全仓 chip would
                  // announce a margin mode the order does not carry.
                  <span className="font-mono text-[10px] text-text-3">现货 · 无保证金模式</span>
                )}
              </div>
              <div className="grid grid-cols-6 gap-1 font-mono text-[10.5px]">
                {[1, 2, 3, 5, 10, 20].map((lv) => (
                  <button
                    key={lv}
                    type="button"
                    onClick={() => {
                      setOrderLeverage(lv);
                      setLeverage(String(lv));
                      if (lv === 1) setMarginMode("cash");
                      else if (marginMode === "cash") setMarginMode("isolated");
                    }}
                    className={cn(
                      "rounded-md border py-1 font-bold transition",
                      orderLeverage === lv
                        ? lv >= 10
                          ? "border-danger/60 bg-danger/15 text-danger"
                          : "border-accent/60 bg-accent-soft text-accent-text"
                        : "border-border bg-card text-text-3 hover:text-text"
                    )}
                  >
                    {lv === 1 ? "现货" : `${lv}x`}
                  </button>
                ))}
              </div>
            </div>
          )}

          {isUSSym && (
            <div className="rounded-lg border border-border bg-surface/65 p-2.5">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="font-mono text-[10.5px] text-text-3">美股融资模式 (Alpaca / IBKR)</span>
                <span className="font-mono text-[10px] font-semibold text-accent-text">{effLeverage}x 购买力</span>
              </div>
              <div className="grid grid-cols-3 gap-1 font-mono text-[10.5px]">
                {(
                  [
                    { id: "cash", label: "现金 1x", lv: 1 },
                    { id: "reg_t_2x", label: "隔夜融资 2x", lv: 2 },
                    { id: "day_trade_4x", label: "日内融资 4x", lv: 4 },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setMarginMode(opt.id);
                      setOrderLeverage(opt.lv);
                      setLeverage(String(opt.lv));
                    }}
                    className={cn(
                      "rounded-md border py-1.5 font-bold transition",
                      marginMode === opt.id
                        ? opt.lv >= 4
                          ? "border-warn/60 bg-warn/15 text-warn"
                          : "border-accent/60 bg-accent-soft text-accent-text"
                        : "border-border bg-card text-text-3 hover:text-text"
                    )}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Optional SL / TP */}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`${uid}-sl`} className="mb-1 block font-mono text-[10.5px] text-danger">止损价 (SL · 可选)</label>
              <input
                id={`${uid}-sl`}
                type="number"
                step="any"
                value={stopLoss}
                onChange={(e) => setStopLoss(e.target.value)}
                placeholder={side === "buy" ? "默认 -3%" : "默认 +3%"}
                className="tnum h-8 w-full rounded-lg border border-danger/35 bg-surface px-2.5 font-mono text-[12px] text-text"
              />
            </div>
            <div>
              <label htmlFor={`${uid}-tp`} className="mb-1 block font-mono text-[10.5px] text-ok">止盈价 (TP · 可选)</label>
              <input
                id={`${uid}-tp`}
                type="number"
                step="any"
                value={takeProfit}
                onChange={(e) => setTakeProfit(e.target.value)}
                placeholder={side === "buy" ? "默认 +6%" : "默认 -6%"}
                className="tnum h-8 w-full rounded-lg border border-ok/35 bg-surface px-2.5 font-mono text-[12px] text-text"
              />
            </div>
          </div>

          <div
            data-fab-avoid
            className="space-y-1 rounded-lg bg-surface/70 px-3 py-2 font-mono text-[11px] text-text-2"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="shrink-0">名义价值</span>
              <strong className="tnum whitespace-nowrap text-text" title={estNotionalHint}>
                {formatAmount(estNotional, ccyPrefix)}
              </strong>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="shrink-0">{effLeverage > 1 ? "所需保证金" : "所需资金"}</span>
              <strong className="tnum whitespace-nowrap text-text" title={estNotionalHint}>
                {formatAmount(estMargin, ccyPrefix)}
              </strong>
            </div>
            {effLeverage > 1 ? (
              <div className="flex items-center justify-between gap-2 text-[10.5px]">
                <span className="shrink-0">预估强平警戒价 ({effLeverage}x)</span>
                <strong
                  className={cn("tnum whitespace-nowrap", estLiqPrice == null ? "text-text-3" : "text-danger")}
                  title={
                    estLiqPrice == null
                      ? "当前委托参数尚未取得匹配的强平估算；提交前会按最新参数重新计算"
                      : undefined
                  }
                >
                  {formatPrice(estLiqPrice, cleanSym)}
                </strong>
              </div>
            ) : (
              // A cash order has no liquidation price, so there is nothing to estimate.
              <div className="flex items-center justify-between gap-2 text-[10.5px]">
                <span className="shrink-0">强平</span>
                <strong className="tnum whitespace-nowrap text-text-3">现货无强平</strong>
              </div>
            )}
            {orderType === "market" && liveRefPrice == null && bookMid != null && (
              <div className="text-[10.5px] text-text-3">按盘口中间价估算，实时报价恢复后自动改用实时价</div>
            )}
          </div>

          {orderType === "limit" && isPaperMode && (
            <div className="rounded-lg border border-accent/25 bg-accent-soft/25 px-2.5 py-1.5 text-[11px] leading-relaxed text-text-2">
              限价挂单在行情未触及前会保留在「当前委托 / 挂单」，可随时撤单；价格触发后自动成交转为持仓。
            </div>
          )}

          {submitBlocked && (
            <div
              role="alert"
              className="flex items-start gap-1.5 rounded-lg border border-warn/35 bg-warn/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-warn"
            >
              <AlertTriangle className="mt-0.5 size-3 shrink-0" />
              <span>{blockers.join("；")}</span>
            </div>
          )}

          <div className="sticky bottom-0 z-10 -mx-4 -mb-4 bg-card/95 px-4 pb-4 pt-1 backdrop-blur-md">
            <VoltButton
              type="submit"
              variant="primary"
              className="w-full"
              loading={submitOrder.isPending}
              disabled={submitBlocked}
            >
              <Rocket className="size-3.5" />
              {orderType === "limit"
                ? isPaperMode
                  ? `提交模拟限价${side === "buy" ? "买" : "卖"}单`
                  : `提交限价${side === "buy" ? "买" : "卖"}单`
                : isPaperMode
                ? `市价模拟${side === "buy" ? "开多" : "开空"}`
                : `提交市价${side === "buy" ? "买" : "卖"}单`}
            </VoltButton>
          </div>

          {/* Collapsible R-Multiple Risk Position Sizer */}
          <div className="rounded-xl border border-border bg-surface/45">
            <button
              type="button"
              aria-expanded={showSizer}
              onClick={() => setShowSizer((v) => !v)}
              className="flex w-full items-center justify-between px-3 py-2 text-left text-[11.5px] font-semibold text-text-2 transition hover:text-text"
            >
              <span className="inline-flex items-center gap-1.5">
                <Calculator className="size-3.5 text-accent-text" />
                以风险定仓位（R 倍数反算数量）
              </span>
              {showSizer ? <ChevronUp className="size-3.5 text-text-3" /> : <ChevronDown className="size-3.5 text-text-3" />}
            </button>

            {showSizer && (
              <div className="space-y-2.5 border-t border-border px-3 py-3">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor={`${uid}-sizer-entry`} className="mb-1 block font-mono text-[10px] text-text-3">参考入场价</label>
                    <input
                      id={`${uid}-sizer-entry`}
                      type="number"
                      step="any"
                      value={sizerEntry || limitPrice}
                      onChange={(e) => setSizerEntry(e.target.value)}
                      placeholder="入场价"
                      className="tnum h-8 w-full rounded-lg border border-border bg-card px-2 font-mono text-[11.5px] text-text"
                    />
                  </div>
                  <div>
                    <label htmlFor={`${uid}-sizer-equity`} className="mb-1 block font-mono text-[10px] text-text-3">账户净值</label>
                    <input
                      id={`${uid}-sizer-equity`}
                      type="number"
                      value={equity}
                      onChange={(e) => setEquity(e.target.value)}
                      className="tnum h-8 w-full rounded-lg border border-border bg-card px-2 font-mono text-[11.5px] text-text"
                    />
                  </div>
                  <div>
                    <label htmlFor={`${uid}-sizer-risk`} className="mb-1 block font-mono text-[10px] text-text-3">单笔风险 (%)</label>
                    <input
                      id={`${uid}-sizer-risk`}
                      type="number"
                      step="0.25"
                      value={riskPct}
                      onChange={(e) => setRiskPct(e.target.value)}
                      className="tnum h-8 w-full rounded-lg border border-border bg-card px-2 font-mono text-[11.5px] text-text"
                    />
                  </div>
                  <div>
                    <label htmlFor={`${uid}-sizer-leverage`} className="mb-1 block font-mono text-[10px] text-text-3">杠杆倍数</label>
                    <input
                      id={`${uid}-sizer-leverage`}
                      type="number"
                      min="1"
                      max="50"
                      value={leverage}
                      onChange={(e) => setLeverage(e.target.value)}
                      className="tnum h-8 w-full rounded-lg border border-border bg-card px-2 font-mono text-[11.5px] text-text"
                    />
                  </div>
                </div>

                <VoltButton
                  type="button"
                  size="sm"
                  variant="secondary"
                  className="w-full"
                  loading={sizer.isPending}
                  onClick={handleCalculateSize}
                >
                  <Calculator className="size-3.5" /> 测算并填入上方数量
                </VoltButton>

                {sizeRes && (
                  <div className="space-y-1.5 rounded-lg border border-accent/30 bg-card p-2.5 font-mono text-[11px]">
                    <div className="flex items-center justify-between">
                      <span className="text-text-3">建议数量</span>
                      <strong className="tnum text-[13px] text-accent-text">{sizeRes.recommended_qty}</strong>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-text-3">1R 风险预算</span>
                      <strong className="tnum text-danger">
                        {formatAmount(sizeRes.risk_budget, ccyPrefix)}
                      </strong>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-text-3">名义价值 / 盈亏比</span>
                      <span className="tnum text-text">
                        {formatAmount(sizeRes.notional_value, ccyPrefix)}
                        {sizeRes.reward_risk_ratio != null
                          ? ` · ${formatAmount(sizeRes.reward_risk_ratio, "")}R`
                          : ""}
                      </span>
                    </div>
                    {sizeRes.warnings.length > 0 && (
                      <div className="flex items-start gap-1 rounded bg-warn/12 px-2 py-1 text-[10.5px] text-warn">
                        <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                        <span>{sizeRes.warnings.join("；")}</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </form>
      </VoltCard>

      {/* Live / Broker Order Confirmation Modal */}
      {confirmLiveModal && (
        <ObsidianModal
          open
          onClose={() => setConfirmLiveModal(false)}
          tone="amber"
          maxWidth="max-w-[420px]"
          title="确认发送直连交易委托？"
          subtitle="该委托将通过已绑定的交易所/券商通道实时提交，请核对标的、方向与风控止损。"
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setConfirmLiveModal(false)}>
                取消
              </VoltButton>
              <VoltButton
                variant="primary"
                loading={submitOrder.isPending}
                onClick={() => {
                  setConfirmLiveModal(false);
                  executeOrder();
                }}
              >
                确认下单
              </VoltButton>
            </>
          }
        >
          <div className="space-y-1.5 rounded-xl border border-border bg-surface p-3.5 font-mono text-[12.5px] text-text">
            <div>通道：{effectiveProvider.toUpperCase()}</div>
            <div>标的：{cleanSym}</div>
            <div>方向：{side === "buy" ? "买入 / 做多" : "卖出 / 做空"}</div>
            <div>
              数量：{qty} · {orderType === "limit" ? `限价 ${limitPrice}` : "市价"}
            </div>
            {(stopLoss || takeProfit) && (
              <div className="text-[11.5px] text-text-2">
                止损 {stopLoss || "—"} / 止盈 {takeProfit || "—"}
              </div>
            )}
          </div>
        </ObsidianModal>
      )}
    </>
  );
}

/**
 * Managed Multi-Asset Automated DSL Strategy Deployments Panel
 * (rendered inside the 4th tab "策略托管" of ExecutionCenterPage).
 */
export function ManagedDeploymentsPanel() {
  const { notify } = useToast();
  const { data: depData } = useStrategyDeployments();
  const { data: driversData } = useExecutionDriversStatus();
  const fetchNautilusBundle = useFetchNautilusBundle();
  const controlDep = useControlDeployment();
  const deleteDep = useDeleteDeployment();

  const deployments = depData?.deployments ?? [];
  const nautilusDriver = driversData?.drivers?.find((d) => d.driver === "nautilus_sidecar");

  const handleDownloadNautilus = (depId: number) => {
    fetchNautilusBundle.mutate(depId, {
      onSuccess: (bundle) => {
        const blob = new Blob([bundle.strategy_code], { type: "text/x-python;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = bundle.strategy_filename;
        a.click();
        URL.revokeObjectURL(url);
        notify(
          "NautilusTrader 策略包已导出",
          `${bundle.strategy_filename}（启动命令：${bundle.launch_command}）`,
          "bull"
        );
      },
      onError: (e) => notify("导出 Nautilus 策略失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Cpu className="size-4 text-accent-text" />
          <div>
            <div className="font-display text-[13.5px] font-bold text-text">
              多资产自动策略托管 ({deployments.length})
            </div>
            <div className="text-[11.5px] text-text-3">
              Native OMS（支持交易所原生止盈止损）与 NautilusTrader Sidecar 双驱动运行
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1.5 font-mono text-[10.5px]">
          <span className="inline-flex items-center gap-1 rounded-md border border-ok/35 bg-ok-soft px-2 py-0.5 text-ok">
            <ShieldCheck className="size-3" /> Bracket SL/TP
          </span>
          <span
            title={nautilusDriver?.detail || "NautilusTrader Sidecar 状态"}
            className={cn(
              "rounded-md border px-2 py-0.5",
              nautilusDriver?.healthy
                ? "border-ok/35 bg-ok-soft text-ok"
                : "border-border bg-surface text-text-3"
            )}
          >
            Nautilus: {nautilusDriver?.healthy ? "ONLINE" : "STANDBY"}
          </span>
        </div>
      </div>

      {deployments.length === 0 ? (
        <div className="flex h-36 flex-col items-center justify-center rounded-xl border border-dashed border-border p-4 text-center text-[12px] text-text-3">
          <div>暂无已部署的自动托管策略</div>
          <div className="mt-1 text-[11.5px]">
            前往「策略工坊」打开任意策略，点击「部署到直连托管运行」即可自动巡检下单。
          </div>
        </div>
      ) : (
        <div className="space-y-2.5">
          {deployments.map((dep) => {
            const running = dep.status === "active";
            return (
              <div
                key={dep.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface/60 px-3.5 py-2.5"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <SymbolIcon symbol={dep.symbols[0] || "BTC/USDT"} size={16} />
                    <span className="truncate font-semibold text-text">{dep.name}</span>
                    <span
                      className={cn(
                        "rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase",
                        running
                          ? "bg-ok-soft text-ok"
                          : dep.status === "paused"
                          ? "bg-warn/15 text-warn"
                          : "bg-surface-2 text-text-3"
                      )}
                    >
                      {formatStatusCn(dep.status)}
                    </span>
                    <span className="rounded bg-card px-1.5 py-0.5 font-mono text-[10px] text-accent-text">
                      {dep.broker_provider.toUpperCase()} · {dep.timeframe}
                    </span>
                    <span
                      className={cn(
                        "rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase",
                        dep.engine_driver === "nautilus_sidecar"
                          ? "bg-violet/15 text-violet"
                          : "bg-surface-2 text-text-2"
                      )}
                    >
                      {dep.engine_driver === "nautilus_sidecar" ? "NAUTILUS" : "NATIVE"}
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-text-3">
                    {(() => {
                      const dnaState = (dep.sidecar_metadata?.adaptive_dna_state ?? null) as Record<string, unknown> | null;
                      if (dep.engine_profile === "adaptive_dna_v3_1h") {
                        const univSize = Number(dnaState?.universe_size || 0);
                        const regime = typeof dnaState?.macro_regime === "string" ? dnaState.macro_regime : null;
                        const ddPct = typeof dnaState?.current_dd_pct === "number" ? Number(dnaState.current_dd_pct) : null;
                        const shadowMap = (dnaState?.engine_shadow ?? {}) as Record<string, boolean>;
                        // An absent shadow map means the sidecar has not reported engine states yet,
                        // so neither the engine count nor the online ratio may be invented.
                        const totalEng = Object.keys(shadowMap).length;
                        const activeCnt = totalEng > 0 ? Object.values(shadowMap).filter((v) => !v).length : null;
                        return (
                          <>
                            <span className="rounded bg-bull/15 px-1.5 py-0.5 text-bull">
                              自进化{totalEng > 0 ? ` ${totalEng} 引擎` : "引擎"} ·{" "}
                              {univSize > 0 ? `${univSize} 永续` : "标的池待同步"}
                            </span>
                            {regime && (
                              <span className={regime === "TRANSITION" ? "text-warn" : "text-accent-text"}>
                                · 大盘 {regime}
                                {activeCnt != null ? ` · 在线 ${activeCnt}/${totalEng}` : ""}
                              </span>
                            )}
                            {ddPct != null && ddPct > 0 && (
                              <span className={ddPct >= 8 ? "text-warn" : "text-text-3"}>
                                · 回撤 {formatPct(ddPct)}
                              </span>
                            )}
                          </>
                        );
                      }
                      const apexState = (dep.sidecar_metadata?.apex_state ?? null) as Record<string, unknown> | null;
                      if (dep.engine_profile === "apex_512_monster_4h") {
                        const univSize = Number(apexState?.universe_size || 0);
                        const breadthRaw =
                          typeof apexState?.alt_breadth_7d === "number"
                            ? Number(apexState.alt_breadth_7d)
                            : null;
                        // The engine reuses its 0.35 module default whenever fewer than 15 fresh 4h
                        // samples exist and persists no freshness flag, so that value is not measured.
                        const breadthKnown = breadthRaw != null && Math.abs(breadthRaw - 0.35) > 1e-9;
                        const breadth = breadthKnown ? formatPct(breadthRaw * 100) : "—";
                        const gateOk =
                          typeof apexState?.market_gate_ok === "boolean" ? apexState.market_gate_ok : null;
                        return (
                          <>
                            <span className="rounded bg-accent/12 px-1.5 py-0.5 text-accent-text">
                              全市场动态扫描 · {univSize > 0 ? `${univSize} 永续` : "标的池待同步"}
                            </span>
                            <span
                              className={
                                gateOk === true ? "text-ok" : gateOk === false ? "text-warn" : "text-text-3"
                              }
                            >
                              · 7d广度 {breadth}
                              {gateOk != null ? ` (${gateOk ? "狩猎开启" : "过热观望"})` : ""}
                            </span>
                          </>
                        );
                      }
                      if (dep.universe_mode === "dynamic_screener" || dep.universe_mode === "scanner_replay") {
                        const topK = Number(dep.universe_top_k || 0);
                        return (
                          <span className="rounded bg-accent/12 px-1.5 py-0.5 text-accent-text">
                            全市场动态池{topK > 0 ? ` · Top ${topK} 永续` : ""}
                          </span>
                        );
                      }
                      return <span>{dep.symbols.join(", ")}</span>;
                    })()}
                    <span>· 风险 {dep.risk_per_trade_pct}%/笔</span>
                    <span>· 成交 {dep.total_orders} 单</span>
                    {dep.last_signal && <span>· 最近信号 {dep.last_signal}</span>}
                  </div>
                  {dep.last_error && (
                    <div className="mt-1 truncate font-mono text-[10.5px] text-danger">{dep.last_error}</div>
                  )}
                </div>

                <div className="flex shrink-0 items-center gap-1">
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    loading={controlDep.isPending}
                    onClick={() =>
                      controlDep.mutate(
                        { id: dep.id, action: "run-now" },
                        {
                          onSuccess: (res) =>
                            notify(
                              dep.engine_driver === "nautilus_sidecar" ? "Sidecar 同步完成" : "立即评估完成",
                              `${dep.name} · ${
                                dep.engine_driver === "nautilus_sidecar"
                                  ? res.synced
                                    ? "已推送至 Nautilus 容器"
                                    : "Sidecar 离线（可点击右侧下载策略包）"
                                  : `信号 ${String(res.evaluation?.signal ?? "hold")}`
                              }`,
                              "bull"
                            ),
                          onError: (e) => notify("评估失败", e instanceof Error ? e.message : "请重试", "bear"),
                        }
                      )
                    }
                  >
                    {dep.engine_driver === "nautilus_sidecar" ? "同步容器" : "立即评估"}
                  </VoltButton>
                  <button
                    type="button"
                    title="导出 NautilusTrader 专业实盘策略文件"
                    onClick={() => handleDownloadNautilus(dep.id)}
                    className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-accent-text"
                  >
                    <Download className="size-3.5" />
                  </button>
                  <button
                    type="button"
                    title={running ? "暂停" : "恢复"}
                    onClick={() => controlDep.mutate({ id: dep.id, action: running ? "pause" : "resume" })}
                    className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-text"
                  >
                    {running ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
                  </button>
                  <button
                    type="button"
                    title="停止"
                    onClick={() => controlDep.mutate({ id: dep.id, action: "stop" })}
                    className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-warn"
                  >
                    <Square className="size-3.5" />
                  </button>
                  <button
                    type="button"
                    title="删除部署"
                    onClick={() => deleteDep.mutate(dep.id)}
                    className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-3 hover:text-danger"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** Backward-compatible export */
export function V3ExecutionToolsPanel() {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      <div className="xl:col-span-5">
        <QuickOrderTicketCard />
      </div>
      <VoltCard className="p-5 xl:col-span-7">
        <ManagedDeploymentsPanel />
      </VoltCard>
    </div>
  );
}
