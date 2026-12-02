# Vector - Hybrid AI Cryptocurrency Research Bot

Chart update: automatic candle-only price scaling, incremental updates, preserved time zoom/scroll, and **Reset Chart View** are implemented. See [chart fix findings, verification and changed files](docs/chart-rendering-fix.md). Run `npm test` in `frontend` for 17 chart/React regressions (tested on Node 24); `npm run test:live` optionally checks two actual public completed candles. Browser visual confirmation remains pending because computer-use access was unavailable.

Local Python/FastAPI + React research platform in `E:\WEBSITE PROJECTS\Trading BOT`.

**Internal paper trading is the only execution mode.** No live-order submission code, exchange credentials, paid AI APIs, CUDA or GPU setup is required. Model predictions, simulated executions and historical measurements are labeled separately. Missing metrics remain unavailable.

## Windows installation and startup

Requirements: Python 3.11+ (tested with 3.13), Node.js 20.19+ or 22.12+ (tested with 24), npm, and internet for installation/public market data.

```powershell
Set-Location 'E:\WEBSITE PROJECTS\Trading BOT'
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

Dependencies are already installed in this workspace; only the startup command is needed now. If Python is installed elsewhere, pass `-Python 'C:\path\python.exe'` to `scripts\install.ps1`. The Python 3.13 lockfile records tested versions; other Python versions use compatible ranges from `requirements.txt`. npm uses `package-lock.json`.

Dashboard: **http://127.0.0.1:5173**. Interactive API documentation: **http://127.0.0.1:8000/docs**.

The startup script launches hidden servers, writes logs under `logs/`, and stops its own process trees with Ctrl+C. Ports 8000/5173 must be free. Keep the backend running for protective exits. These simulated stops are not exchange-hosted orders.

Alternatively, use two PowerShell terminals:

```powershell
# Terminal 1
Set-Location 'E:\WEBSITE PROJECTS\Trading BOT\backend'
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
# Terminal 2
Set-Location 'E:\WEBSITE PROJECTS\Trading BOT\frontend'
npm run dev
```

Manual installation:

```powershell
Set-Location 'E:\WEBSITE PROJECTS\Trading BOT'
$pythonExe = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
& $pythonExe -m venv .venv
& $pythonExe -m pip --python '.venv\Scripts\python.exe' install -r backend\requirements.lock.txt
Copy-Item backend\.env.example backend\.env
Set-Location frontend
npm ci
```

The bare `python` command on this machine resolves to a Windows shim. Scripts select the actual installed interpreter.

## Research workflow

1. Overview loads public completed candles. The bot starts **STOPPED**, with a persistent **1,000 USDT virtual account**.
2. Select BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT or XRPUSDT, with 1m, 5m, 15m, 30m, 1h, 4h or 1d candles.
3. Strategy research: select a UTC range and **Download date range**, or import historical CSV. Start with at least 1,200 candles; longer independent samples are preferable.
4. Run EMA/RSI/technical baselines, or train the three models on Machine learning. The UI uses all cached candles for that selection; training date bounds are also available through the API.
5. Run hybrid/ML research or **Compare + ablate**. Model strategies exclude all dates before calibration labels became observable. Compare alternatives over the same evaluation window and inspect cost/delay stress tests and contiguous regime segments.
6. Collect new data beyond the recorded test period for forward monitoring. Once test results influence strategy changes, that test window is no longer untouched research data.
7. Start the paper bot with the desired execution timeframe. It scans all five symbols on that timeframe. Default weights require a trained model per symbol/timeframe; missing models explain WAIT. Chart selection does not silently change execution timeframe.

Not trading is an intentional outcome when checks fail. Weights and risk settings are experimental, not proven optimal.

## Implemented functionality

### Market data and causal analysis

- Credential-free Binance REST history, paginated downloads, depth snapshots and combined completed-kline WebSocket streams.
- Serialized conservative REST pacing, server-error retries, Retry-After suspension, exponential WebSocket reconnect and candle gap repair.
- Finite positive OHLC, valid ranges, nonnegative volume, timestamp alignment, contiguous history and completed-candle validation; duplicate rejection and idempotent SQLite upserts.
- EMA 9/20/50/200, SMA, Wilder-style RSI/ATR/ADX, MACD, Bollinger Bands, UTC-session VWAP, OBV, stochastic RSI and volume average. Indicators use causal exponential initialization and explicit warmup.
- Confirmed higher/lower highs/lows, support/resistance, breaks of structure, changes of character, false breakouts, consolidation and observable high-volume pivot zones. Swings are released only after right-hand confirmation; no hidden-order claims.
- Completed four-bar higher-timeframe confirmation and bullish/bearish/sideways/high/low-volatility regimes.

### CPU machine learning

- Logistic Regression, Random Forest and XGBoost; fixed seed 42.
- DOWN/NEUTRAL/UP targets from future close returns, configurable horizon and threshold floored at modeled round-trip costs.
- Chronological 55%/15%/15%/15% train/tune/calibration/test boundaries, with overlapping target windows purged by horizon.
- Training-only imputation/scaling, two validation-only parameter candidates per model, held-out sigmoid probability calibration using a frozen fitted model, and validation-F1 model selection.
- Actual test accuracy, macro precision/recall/F1, confusion matrices, log loss, multiclass Brier score, calibration ECE and held-out permutation importance.
- Independent expanding/purged walk-forward folds use fixed baseline parameters without borrowing later global tuning results.
- Versioned joblib persistence, symbol/timeframe matching and historical model-use checks. Forward monitoring requires at least 30 labels after the recorded test period; F1 deterioration or large mean-feature shifts can block entries.

### Hybrid decisions and risk

- Experimental normalized weights: ML 30%, technical 25%, structure 20%, volume 10%, higher timeframe 15%.
- Directional score in [-1,1], separate from calibrated probabilities; STRONG BUY/BUY/HOLD/SELL/STRONG SELL/WAIT with explanations.
- Data, confidence, conflict, volatility, volume, regime and cost gates. The opportunity filter is an ATR-based heuristic, not a trained expected-return estimate.
- Spot-only inventory: SELL closes a long and never opens a short. No margin or leverage.
- ATR sizing budgets estimated stop distance plus round-trip friction. Account vetoes cover daily loss, drawdown, consecutive losses, cooldown, exposure, position count, spread and stale quotes. Paper quantities respect current exchange lot/notional filters.
- Defaults: 0.5% risk/trade, 2% daily loss limit, 10% drawdown limit, two positions, 50% exposure, 1:2 initial reward/risk.
- Stops, targets, trailing stops and portfolio-loss protection use subsequent executable-side public quotes. Gaps may exceed planned losses.
- Emergency stop persists, blocks entries and attempts exits. Missing quotes leave pending exits retried by the protection loop. Reset is explicit, stopped/flat only, and preserves account history and drawdown baselines.

### Paper account, research and dashboard

- Persistent virtual cash/inventory, realized/unrealized P&L, equity snapshots, atomic account/order/position commits and duplicate-order prevention. Restart restores positions but never silently restarts entries.
- Backtests fill at a later open, apply fees/spread/slippage on both sides, simulate worse gap stops, choose stop first on ambiguous bars and liquidate remaining inventory at sample end.
- Full P&L, return, win/loss, drawdown, Sharpe/Sortino, profit factor, expectancy, fee/slippage and streak statistics; undefined metrics stay unavailable.
- Fully invested passive buy-and-hold, EMA, RSI, ML-only and technical-only alternatives; normalized component ablations, 2x/3x cost stress, later execution and contiguous regime segments.
- React/TypeScript/Vite/Tailwind dark dashboard, Lightweight Charts candles/volume/EMAs/levels/paper markers, Recharts equity/drawdown, reconnecting live updates, explanations, research CSV exports, saved-result reload, model comparison, history, risk/strategy forms and paper controls.
- OpenAPI docs, optional bearer token, local-origin/CORS checks, API request limiting, bounded CSV import and JSON operational logs.

## API map

| Area | Endpoints |
| --- | --- |
| Status/control | `GET /api/health`, `GET /api/bot/status`, `POST /api/bot/start`, `/stop`, `/emergency`, `/reset` |
| Market | `GET /api/market/history`, `/book`, `POST /api/market/download`, `/import` |
| Analysis | `GET /api/analysis`, `/api/signals` |
| Paper | `GET /api/paper/balance`, `/positions`, `/trades`, `/equity`, `POST /api/paper/positions/{symbol}/close` |
| Configuration | `GET/PUT /api/settings/risk`, `/api/settings/strategy` |
| Backtesting | `POST /api/backtests/run`, `/compare`, `GET /api/backtests` |
| Models | `POST /api/models/train`, `GET /api/models`, `/api/models/evaluation` |
| Jobs/updates | `GET /api/jobs/{job_id}`, `WS /ws` |

Training/backtests return job IDs for polling. Completed results persist; queued/running job status is process-local. One research job runs at a time. Shutdown may interrupt a job; retry after restarting. Use a single backend worker for this local virtual account.

CSV requires `time,open,high,low,close,volume`. Time is integer UNIX seconds or an ISO timestamp, not milliseconds. Future/incomplete rows, gaps and duplicates are rejected. Imported data is tagged unverified and allowed for historical research. It cannot drive live paper entries until the selected lookback is entirely refreshed from the public feed. Synthetic data exists only in deterministic test fixtures.

## Persistence and configuration

- `datasets/trading.db`: candles with provenance, signals, trades, positions, snapshots, models, backtests, risk settings, application state and event logs.
- `models/*.joblib`: trusted locally trained models. Do not import untrusted joblib files.
- `backend/.env`: optional configuration from `.env.example`; never commit secrets. Both servers bind to loopback.
- `API_TOKEN`: optionally secure local API requests; enter the same value under Risk & settings. The frontend keeps it in session storage and sends WebSocket authentication as its first message, not a logged URL. No exchange key is exposed.
- `OFFLINE=true`: disables exchange connections. Import historical CSV for research; real-time paper entries remain blocked.
- Valuations use last observed bids, falling back to entry prices until fresh quotes arrive after restart. Daily P&L starts at the first observed valuation of the UTC day.

## Validation and implementation phases

```powershell
Set-Location 'E:\WEBSITE PROJECTS\Trading BOT'
powershell -ExecutionPolicy Bypass -File .\scripts\test.ps1
```

**26 deterministic synthetic tests pass.** Coverage includes data validation/upserts, causal indicators/features/pivots, label purging, all three models/calibration, train-only scaling, hybrid gating, individual account limits/sizing, fees, stops/targets/gaps, persisted/idempotent paper orders, emergency controls, REST/auth/origin checks, CSV, asynchronous backtests, dashboard WebSocket and market reconnect/rate-limit handling. TypeScript and the production Vite build pass.

Phases completed: (1) initialization/data, (2) indicators/structure, (3) baselines/backtests, (4) model training/evaluation, (5) hybrid/risk, (6) paper execution, (7) API/dashboard, (8) tests/bundling/docs. Phase checks progressed from 7 data/analysis/backtest tests, through model and risk tests, to the 26-test integrated suite.

HTTP dashboard/API availability and actual public-data ingestion were checked. **Visual browser QA remains unverified** because this session's browser access host was unavailable; responsive appearance and chart interactions have not been visually inspected.

### Actual public-data smoke experiment: December 1, 2026

Downloaded **2,879 completed BTCUSDT hourly candles** over approximately 120 days. Training yielded **2,675 labeled rows**; XGBoost was selected by validation F1. On **402 held-out test samples**, accuracy was **29.85%**, macro F1 **0.1703**, and log loss **1.1804**. These are computed measurements, not future-performance estimates.

The out-of-sample comparison, five ablations and cost/delay stresses completed. Default hybrid and ML-only policies took **zero trades**. Passive buy-and-hold lost approximately **98.61 USDT**, EMA **7.38**, RSI **13.13**, and technical-only **1.90**, using 1,000 USDT simulations and their stated risk/exposure assumptions. Zero trades do not demonstrate a profitable edge; passive and active exposure differ.

Full actual results/timestamps/assumptions are preserved in `datasets/real-data-model-evaluation.json`, `datasets/real-data-smoke-results.json`, SQLite, and the local BTC/1h model artifact. No paper bot was started and no exchange order was submitted. This verifies a working pipeline and does **not** establish sustainable profitability.

## Limitations and extensions

- LSTM is intentionally left as an optional experiment after reliable CPU baselines.
- Binance Spot Testnet order execution is not implemented. Internal paper trading requires no credentials. A future exchange execution adapter needs separate approval and verified availability/eligibility. Live trading cannot be enabled with a setting in this project.
- Historical order-book ML features are excluded because synchronized historical books are not supplied. Current public depth pressure/spread is available at `/api/market/book`; current spread gates paper entries.
- Higher-timeframe confirmation uses causal 4x interval aggregates rather than independently selected arbitrary higher intervals.
- Backtests use fixed configurable spread/slippage, continuous historical quantities with minimum notional, and simplified liquidity. They do not reconstruct queues, historical filter changes, market impact, taxes or funding.
- Paper protection polls roughly every three seconds plus request/network latency. No protection runs while the backend is stopped or quotes are unavailable; losses can exceed configured thresholds.
- Calibration, forward F1 and mean-feature drift checks are preliminary research safeguards. Validate longer independent periods, symbols and regimes before drawing conclusions.
- This is a single-user local research application, not a production multi-user exchange execution service.

Exchange behavior follows [Binance's official public-data documentation](https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md) and [completed-kline WebSocket specification](https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md).
#   T r a d i n g - B o t - A s s i s t a n t  
 