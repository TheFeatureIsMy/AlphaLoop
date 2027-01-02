# Web live-data polish & market-data honesty (2027-01-01)

Status: Implemented in the working tree (not committed)

Extends `2027-01-01-web-terminal-polish-design.md` (W1–W4),
`2027-01-01-desk-density-and-zero-honesty-design.md` (W6) and
`2027-01-01-risk-data-honesty-design.md` (D1–D13).

Scope: `/radar` (and the shared symbol chart drawer), the live quote stream, the global status
tape, and the market-data layer behind them.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, `STARTER_TEMPLATES`, and the `volume_ratio` computation. No
strategy definition, rule, parameter or copy changes in this spec.

---

## 1. Findings

| # | Surface | Defect | Class |
|---|---------|--------|-------|
| W9-1 | live quote stream | A frame replayed from the backend ticker cache (60 s TTL) or left over from a dropped socket overwrote a fresher REST snapshot, and `lastTickAt` advanced on arrival rather than on exchange time — so the UI reported a live feed while showing an old price. | **Data** |
| W9-2 | `/radar` scores | `normalizePct` rescaled any value ≤ 1 by ×100. Backend manipulation scores are persisted on 0..100, so a genuine `0.5` became `50`; an absent evidence layer persists `0` and rendered as a measured zero; and the blacklist was built from a client-side `score ≥ 65` **or** a `volume_ratio ≥ 2.8 ∧ |Δ24h| ≥ 6.5` heuristic the backend never issued. | **Data** |
| W9-3 | `/radar` left column | At 300px the suspect row clipped its sector label (`DeFi 与预言机基础设施`) and squeezed the symbol; the full value was unreachable. | Display |
| W9-4 | `/radar` suspect rows | A row whose five sub-scores were all unknown still drew five stub bars and a `未评分` badge, spending ~40px of a 300px column on nothing. | IA |
| W9-5 | `/radar` right column | The verdict ticket held 344px while the chart — the reason the page exists — got 496px. | IA |
| W9-6 | `/radar`, symbol drawer | A chart could be drawn from another timeframe's bars (equity intraday fell back to daily), from a single bar, or from `keepPreviousData` while a new timeframe loaded. | **Data** |
| W9-7 | `/radar`, symbol drawer | A timeframe the upstream cannot serve was offered as an enabled tab that always failed. | Interaction |
| W9-8 | app shell | An application-answered `503` ("this symbol's candles are unavailable") was classified as a gateway outage, so the whole app announced 后端服务正在更新重启或重连中 while the backend was healthy. | **Data** |
| W9-9 | `/radar` five-dimension radar | An unscored dimension was drawn at a 14% radius, so five unknown dimensions produced a small pentagon that read as a low-risk reading. | **Data** |
| W9-10 | live quote stream | A freshly subscribed socket received nothing until the poller's next push, so `/trade` showed `暂无报价` with a `—` price for up to ~30 s while the order book, the candles and the top tape all had live data. | **Data** |
| W9-11 | live quote stream | The paper mark-to-market pass cached `{"last", "ts"}` **over** the poller's full record, destroying `change_pct` / `volume` / `bid` / `ask`. The next tick frame then carried `change_24h_pct: 0` and `volume: 0`, so `/trade` rendered a fabricated `0.00%` 24h change and `$0` turnover for a symbol the platform had real figures for. | **Data** |
| W9-12 | live quote stream | The 2.5 s tick push was nested **inside** the fetch cycle, so no frame was sent for the whole fetch. Measured: a 35.9 s gap between frames, with the cached quote ageing past the client's 30 s freshness window — `/trade` fell back to `暂无报价` for ~16 s of every ~46 s cycle. | **Data** |
| W9-13 | alert engine | `market_data_bus.get_quote` coerced a missing 24h statistic to `0.0`, and `AlertEngineService.evaluate_rule` read it with `or 0.0`. A `change_pct_below` rule with a positive threshold (`跌幅超过 1%`) therefore fired on a fabricated observation and dispatched a notification stating `当前观测值：0.0`. A single-bar candle fallback produced the same fabricated `0.0`. | **Data** |

## 2. W9-1 — the quote-feed state comes from the ticker cache

`useMarketTickStream` now decides freshness by the exchange `ts` carried on the frame, not by
arrival time:

- `TICK_MAX_AGE_MS = 30_000` and `isTickFresh(tick, now)` — a frame older than 30 s, or with a
  non-finite / non-positive price or timestamp, is not a live quote.
- `mergeTicks` drops stale frames, keeps the newest `ts` per symbol, and only advances
  `lastTickAt` when at least one frame was accepted. A cached-but-old quote can no longer
  override a REST snapshot, and a dropped connection cannot keep the tape green.
- `/api/overview/global-status` publishes `market_data_state` and `market_data_age_s`, and the
  shell renders the tape from that state (`live` / `stale` / `unavailable`) instead of
  inferring one from the socket.

## 3. W9-2 — a score is rendered in the unit it was delivered in

- `scorePct(v)` — backend manipulation scores are 0..100; render as delivered, `null` when
  absent. `normalizePct` is now documented and restricted to 0..1 fractions (confidence,
  completeness, similarity, layer scores).
- `layerScorePct(v, data_quality, layer)` — sub-scores fed by an optional evidence layer persist
  `0` when that layer had no data, so `0` is not a measurement there; it returns `null` unless
  `data_quality` confirms the layer was available.
- `isHighRiskLevel(level)` — the high-risk verdict comes from the backend only. The blacklist and
  the live-anomaly count read `risk_level`; the client-side score and volatility heuristic is
  gone.
- An unknown score is `null` end to end: the suspect row sorts last (`?? -1`) instead of
  masquerading as `0`, the verdict ticket refuses both thresholds and renders a neutral
  "暂无实时识庄评分" explanation, and `RadarCreateModal` reports `—` rather than `0`.

## 4. W9-3 / W9-5 — the chart gets the width

At 1440×900 the three columns are **344px / 496px / 312px** (left widened from 300px, right
narrowed from 344px, `2xl` 380px / 368px). Measured in the browser: no horizontal page overflow,
and the only truncated labels are the sidebar account name and one sector label — both carry
`title` with the full value.

## 5. W9-4 — an unknown fingerprint draws nothing

`MiniFingerprintBars` takes `Array<number | null>`; an unknown sub-score is a 2px neutral stub,
never a height. When all five are unknown the bars are not rendered at all and the `未评分`
badge carries the state. Row padding tightened (`px-2.5 gap-2.5` → `px-2 gap-2`).

## 6. W9-6 / W9-7 — a chart is never drawn from another timeframe's bars

Backend (`app/services/equity_market_data.py`, `app/services/market_data.py`, `app/routers/trace.py`):

- `is_equity_symbol` no longer routes crypto instruments to the stock feed: OKX instIds
  (`BTC-USDT-SWAP`, `BTC-USD`), perp shorthand (`BTC-PERP`, `BTC_PERP`), delivery contracts
  (`BTCUSDT_240329`) and stablecoin quotes other than USDT/USDC/BUSD (`BTCFDUSD`, `BTCTUSD`).
- `canonical_crypto_pair` splits any venue shape into `(base, quote)`; an unidentifiable pair is
  refused without a request instead of being guessed at.
- An unmapped crypto bar size returns `[]` — it no longer borrows OKX `1Dutc` candles.
- Equity intraday comes from Tencent minute bars (A-shares only, stamped UTC+8 → UTC); an
  unmapped size or another market is refused rather than substituted. A one-bar daily series is
  completed from the second upstream, because a single bar is not a series.
- `/api/v2/trace/candles` returns `effective_timeframe` when the upstream aliases (`12h` → `1d`).

Web (`RadarReplayStage.tsx`, `SymbolChartDrawer.tsx`, `lib/market.tsx`):

- A chart requires **≥ 2 candles**; one bar renders an explicit single-bar state, an error
  renders an unavailable state that names the symbol **and** the timeframe, and `placeholderData`
  is never rendered.
- `isEquitySymbol` mirrors the backend classifier (kept in sync, unit-tested on both sides) and
  `EQUITY_TIMEFRAMES` disables the bar sizes the upstream cannot serve; a disabled tab is
  `aria-disabled`, states its reason in `title`, and ignores clicks and keyboard navigation.
- A mismatch note (`数据源未提供 X 周期，已按实际 Y 周期绘制`) is printed under the chart when the
  upstream aliased, and a `改用日线查看` action lets the user switch — a user-driven switch to a
  served timeframe is honest, a silent substitution is not.

## 7. W9-8 — an application-answered 503 is not a backend outage

`isGatewayOutageResponse(status, contentType)` in `lib/api.ts`: `502` / `504` are gateway
failures; a `503` counts as an outage only when it did not come from the application (no JSON
content type). An app-answered 503 now dispatches `alphaloop:backend-reachable` instead, so a
single unavailable symbol no longer raises a global maintenance banner.

## 8. W9-9 — an unscored dimension has no radius

The five-dimension radar draws its polygon only when all five dimensions are scored. A partial
set draws scored spokes and dots with a `已评分 n/5 维 · 未评分维度不绘制` caption; no score draws
the axis frame, a centred `暂无评分`, and the same caption. The 12% minimum radius is gone — a
real score maps to its own radius, including 0.

## 9. W9-10 / W9-11 / W9-12 — the quote feed must not depend on the poll cycle

Three separate defects made the live quote feed unreliable. All three are server-side; the
client's freshness rule (`isTickFresh`, 30 s on the exchange `ts`) was already correct and is
unchanged.

**W9-10 — a new subscriber is served immediately.** `send_market_tick_snapshot(ws)` sends the
current ticker-cache snapshot to a socket the moment it subscribes to `market_ticks`
(`routers/websocket.py`). The frame is labelled `source_mode: "cache_snapshot"` and carries each
tick's exchange `ts`, so a snapshot of a stale cache is still judged stale by the client rather
than presented as live. Symbols without a usable positive price are dropped, never sent as `0`.

**W9-11 — a partial record can no longer destroy a full one.** `TickerCache.set_price(symbol,
price, ts)` fills in a bare price only when no usable record exists; an entry the poller published
keeps its `change_pct` / `volume` / `bid` / `ask`. `paper_signal_service._batch_fetch_prices` uses
it for both its crypto and equity fills. Before, `set()` replaced the record wholesale and the
next frame carried `change_24h_pct: 0, volume: 0`.

**W9-12 — the push no longer waits on the fetch.**

- `run_binance_ticker_stream` runs the poll as its own task and pushes on a fixed 2.5 s cadence,
  so a slow or failing upstream cannot stall the frame stream. A failed poll backs the *poll* off
  for 30 s while the push continues. Cache replays are labelled `source_mode: "cache_replay"`
  instead of claiming `live_exchange`.
- `_fetch_binance_rest_tickers` fetches its four independent payloads concurrently instead of
  back to back, and races the two spot mirrors keeping the first usable payload —
  `data-api.binance.vision` measured 22 s for the same 3779 rows that `api.binance.com` returns in
  5 s. Measured whole-market crypto fetch: **22–30 s → 6–9 s**.

Together these keep the worst-case quote age (≈ fetch + push interval) inside the client's 30 s
window.

## 10. W9-13 — an unknown 24h change is not a measured zero

`market_data_bus.get_quote` reports `change_pct_24h: None` when the source carries no 24h
statistic — a ticker-cache record with only a price, or a candle fallback with a single bar
(no previous close to compare against). `AlertEngineService.evaluate_rule` refuses to evaluate a
`change_pct_above` / `change_pct_below` rule on an unknown change and returns
`reason: "change_pct_unavailable"` without touching `last_observed_value`, mirroring the existing
`quote_unavailable` path. A real measured change still fires and still records its observation.

`get_quote` has exactly two consumers (`alert_engine_service`, `paper.py`, which reads only
`price`), so the `None` never reaches a response model or an iOS decoder.

## 11. Verification

- `web/src/lib/__tests__/market.test.ts` — classifier mirror and timeframe support.
- `web/src/lib/__tests__/apiOutage.test.ts` — app-answered 503 vs proxy-shaped outage.
- `backend/tests/test_symbol_classification.py`, `test_crypto_symbol_and_bar_honesty.py`,
  `test_equity_timeframe_honesty.py` — venue shapes, canonical pairs, unmapped bar sizes, CST
  stamping, single-bar completion, effective timeframe.
- `backend/tests/providers/realtime/test_ticker_cache.py` — `set_price` never clobbers a full
  record, fills an uncovered symbol, replaces an unusable record.
- `backend/tests/test_batch3_roadmap_features.py::test_subscribe_sends_cached_quote_snapshot` —
  a fresh subscriber is served at once; a price-only record reports `change_24h_pct: None`.
- `backend/tests/test_alert_engine_service.py` — a change-threshold rule refuses an unknown
  change for both directions and still fires on a measured one; `get_quote` reports `None` for a
  price-only record and for a single-bar fallback, and a real change for two bars.
- `npx tsc -b --force`, `npm run test:unit` (30 passed), `npm run build` clean.
- Browser (1440×900, dev stack): A-share 1h and 1d draw real charts, the 4h tab is disabled with
  its reason, SPY intraday shows the unavailable state with the daily CTA, SPY daily shows the
  single-bar state, BTC 1h / 4h draw with every tab enabled; no outage banner appears for a
  domain 503; the unscored radar shows `0/5 维已评分` with no polygon.
- Column measurement at 1440×900: 344 / 496 / 312, `pageOverflowX: false`, two truncated labels,
  both with `title`.
- **Live quote stream, measured against the dev stack** (60 s direct WS client):
  `frames=36`, `maxGapMs=2508` (was 35 892), `maxTickAgeMs=18807` (was 30 364) — the worst-case
  quote age now sits inside the client's 30 s freshness window. The first frame arrives at
  **+78 ms** as `cache_snapshot` with `n=160`.
- **Browser probe on `/trade`**: the badge reads `实时报价` and the BTC tick carries real
  statistics — `price 49147.7`, `change_24h_pct -4.048`, `volume 12565324654.54` — instead of the
  fabricated `change_24h_pct: 0` / `volume: 0` produced before W9-11.
- Whole-market crypto fetch `_fetch_live_parts(market_id="crypto")`: **22–30 s → 5.9–9.1 s**, `n=901`.

## 12. iOS handoff (no `macos-app/**` edit)

- `/api/v2/trace/candles` gained `effective_timeframe`; equity `2h` / `4h` / `1m` and HK/US
  intraday now answer `503`; A-share `5m` / `15m` / `30m` / `1h` return real bars stamped in UTC.
  `IOSMarketAPI.allowedTimeframes` includes `12h`, which still resolves to daily and now reports
  it.
- `is_equity_symbol` treats OKX / perp / delivery / FDUSD / TUSD shapes as crypto, which changes
  the market label in `order_ticket_notifier`, `dryrun_handler` and `paper_signal_service`.

## 13. Deferred

- Design-token re-platforming (a single token scale for radius, spacing and type) is not done;
  the VOLT language is applied per surface.
- Coin icons are **not** vendored from a third-party CDN. `SymbolIcon` keeps its deterministic
  monogram fallback, which needs no network and cannot show another project's asset.
