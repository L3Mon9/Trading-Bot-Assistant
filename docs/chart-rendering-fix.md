# Candlestick viewport and live-update fix

## Findings

The installed and locked Lightweight Charts version is **5.3.0**. This patch uses its `chart.addSeries`, `priceScale().applyOptions`, marker-plugin `autoScale`, `update`, and `detach` APIs. No chart library upgrade was required.

The old component allowed the price axis to enter manual scaling and never restored automatic price scaling when data refreshed. Its viewport was initialized only once per selection. A manually fixed Y range can therefore remain around old prices while new candles move beyond it. The actual initiating browser gesture/state could not be inspected because native computer-use approval timed out; the defect and recovery are covered by API-boundary tests rather than a claim to have observed that gesture.

Other verified implementation problems compounded viewport reliability: every polling refresh replaced the entire rolling history with `setData`, no runtime OHLCV/timestamp validation ran before rendering, EMA/marker autoscale contributions were unrestricted, and outstanding requests from a previous selection could write into the current selection. React already retained its chart instance across ordinary renders; that behavior is preserved and now tested, including StrictMode cleanup.

## Changes

- Explicit candle-only automatic Y scaling, re-enabled on every history refresh. Price-axis dragging cannot silently disable it; time zoom and horizontal scrolling remain interactive.
- `setData` for initial history, real historical corrections/backfills, selection changes and bounded-history pruning. `update` for changed latest bars and new bars.
- Retains up to 20,000 displayed candles as the API's 1,000-candle window advances. Normal updates do not call viewport-reset methods. Historical replacements rebase fractional logical ranges around a timestamp anchor. This preserves time zoom/scroll, with normal library following when the latest bar is visible.
- Reset Chart View enables autoscaling, restores approximately 100 recent candles and scrolls to real time. Pair/timeframe switches clear old candles/annotations and initialize a fresh view without recreating the chart instance.
- Numeric-string normalization, finite/positive valid OHLC ranges, nonnegative volume, UTC-second timestamps, defensive exact-millisecond conversion, sorting and deterministic timestamp deduplication. Invalid rows are logged/skipped; no replacement market prices are generated.
- EMA series share the candle axis but return no autoscale contribution. Price lines are annotations, not price-range inputs in Lightweight Charts. Marker autoscale is disabled. Volume uses an independent scale.
- Explicit ResizeObserver-driven container resizing, animation-frame cancellation, marker detachment and chart removal. Shared dashboard WebSocket handlers/timers are disposed and late callbacks ignored.
- Abort superseded market requests and reject results from obsolete selections before state updates. History is tagged with its selection so old candles cannot be temporarily relabeled during a React render.
- Browser diagnostics prefix invalid data, stale snapshots, update failures, level/marker failures and resize failures with the selected market.

## Verification

Run from `frontend` with Node 24 (the TypeScript-stripping unit runner needs a recent Node release):

```powershell
npm ci
npm test
npm run build
# Optional public-network smoke test; waits up to 180 seconds for 2 closed bars.
npm run test:live
```

`scripts/test.ps1` also runs these frontend regressions before the production build.

Results on December 1, 2026:

- **10 data/controller tests passed**, including 200 consecutive actual public BTC bars replayed through a rolling 1,000-bar window. Updates kept autoscale enabled, matched the real OHLCV, avoided history replacement and preserved a user-panned fractional time range.
- **7 React tests passed**, checking stable instances, actual prop updates, reset behavior, pair/timeframe clearing, ResizeObserver resizing, StrictMode disposal and WebSocket heartbeat/reconnect/late-message cleanup. The canvas/library boundary is mocked; these tests do not inspect rendered pixels.
- TypeScript and the production Vite build passed.
- A separate **live public Binance check passed with two new completed BTC 1m candles**, with closes **61,306.36** and **61,282.74 USDT**. Both used incremental `update` calls; autoscale stayed enabled, there were no additional viewport resets and no diagnostic errors. This checks actual data through the controller API contract, not the browser canvas. The complete result is in `logs/chart-live-verification.json`.

**Visual verification is blocked:** browser-tab access reported that its host was unavailable, and native-window inspection timed out waiting for computer-use approval. Continuous live API updates and React behavior are tested, but actual browser canvas visibility/price coordinates have not been visually confirmed in this session. To finish manual QA, reload the dashboard, click Reset Chart View, observe at least two closed bars, pan/zoom, and switch markets/timeframes. Do not enable the trading bot for chart QA.

## All changed/added files

| File | Purpose |
| --- | --- |
| `frontend/src/components/MarketChart.tsx` | Stable chart lifecycle, scaling, overlays, reset control, resizing and diagnostics |
| `frontend/src/components/chartController.ts` | Initial/incremental data synchronization and viewport management |
| `frontend/src/components/chartData.ts` | Numeric/time validation, reconciliation, EMA calculation and range rebasing |
| `frontend/src/App.tsx` | Selection-tagged history and superseded-response guards |
| `frontend/src/services/api.ts` | Optional fetch abort signal |
| `frontend/src/hooks/useFeed.ts` | Socket callback/timer disposal and late-message guard |
| `frontend/src/styles.css` | Sized chart container and reset-button positioning |
| `frontend/package.json` | Test commands and test-only dependencies |
| `frontend/package-lock.json` | Reproducible test dependency installation |
| `frontend/vitest.config.ts` | jsdom React test runner configuration |
| `frontend/tests/chart.test.mjs` | Controller/data regressions and real-history replay |
| `frontend/tests/market-chart.react.test.tsx` | Component lifecycle, resize, reset and switching regressions |
| `frontend/tests/feed.react.test.tsx` | WebSocket lifecycle regressions |
| `frontend/tests/fixtures/btcusdt-public.json` | 1,200 recorded public BTC candles with provenance |
| `frontend/tests/chart-live.mjs` | Optional real-public-stream controller smoke check |
| `scripts/test.ps1` | Includes frontend regressions in verification |
| `README.md` | Chart fix/testing reference |
| `docs/chart-rendering-fix.md` | Findings, verification limits and this file inventory |
| `logs/chart-live-verification.json` | Generated local verification artifact (git-ignored) |

Trading strategies, machine learning, backend market feeds, orders and risk-management code were not changed.

API references: [price scale](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/IPriceScaleApi), [series autoscale provider](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/SeriesOptionsCommon), [marker autoscale](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/SeriesMarkersOptions).
