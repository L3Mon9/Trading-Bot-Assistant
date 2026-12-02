import asyncio
import contextlib
import logging
import time
import uuid
import joblib
import numpy as np
import pandas as pd
from app.core.config import SYMBOLS, INTERVALS, ROOT, RiskSettings, StrategySettings
from app.database.store import Store, StateRecord, RiskRecord, Signal, Snapshot, ModelRecord, BacktestRecord, AppLog
from app.data.market import MarketData, validate_candles
from app.machine_learning.features import enrich, FEATURES
from app.machine_learning.models import predict, train_models, monitor
from app.strategies.hybrid import decision, regime
from app.paper_trading.engine import PaperEngine
from app.backtesting.engine import simulate, baseline_signals, buy_and_hold, Costs

log = logging.getLogger(__name__)


class Runtime:
    def __init__(self, config):
        self.config = config
        self.store = Store(config.database_url)
        self.risk = RiskSettings(**self.store.get(RiskRecord, 'active', {}))
        self.strategy = StrategySettings(**self.store.get(StateRecord, 'strategy', {}))
        self.market = MarketData(config, self.store)
        self.paper = PaperEngine(self.store, self.risk)
        self.running = False  # Restart never silently resumes automatic entries.
        self.interval = '1m'
        self.analyses = {}
        self.bundles = {}
        self.monitor_reports = {}
        self.stop_event = asyncio.Event()
        self.tasks = []
        self.stream_task = None
        self.clients = set()
        self.jobs = {}
        self.job_lock = asyncio.Lock()
        self.last_error = None
        self.last_processed = self.store.get(StateRecord, 'last_processed', {})
        for metadata in reversed(self.store.all(ModelRecord, 500)):
            path = ROOT / 'models' / metadata['path']
            if path.is_file():
                try:
                    self.bundles[(metadata['symbol'], metadata['interval'])] = joblib.load(path)
                except Exception:
                    log.exception('model_restore_failed')

    async def start_services(self):
        if not self.config.offline:
            self.stream_task = asyncio.create_task(self.stream_loop())
        self.tasks.append(asyncio.create_task(self.protection_loop()))

    async def close(self):
        self.stop_event.set()
        for task in self.tasks + ([self.stream_task] if self.stream_task else []):
            task.cancel()
        for task in self.tasks + ([self.stream_task] if self.stream_task else []):
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.market.close()

    async def history(self, symbol, interval, limit=1000, refresh=False):
        rows = self.store.candles(symbol, interval, limit)
        fresh = rows and time.time() - rows[-1]['time'] - INTERVALS[interval] < INTERVALS[interval] * 1.5
        error = None
        if not self.config.offline and (refresh or not fresh or len(rows) < min(500, limit)):
            try:
                await self.market.history(symbol, interval, limit)
                rows = self.store.candles(symbol, interval, limit)
            except Exception as exc:
                error = str(exc)
                self.last_error = f'Public market data unavailable: {exc}'
        return rows, error

    async def stream_loop(self):
        # Reconcile each symbol's completed history before every new WebSocket session.
        for symbol in SYMBOLS:
            await self.history(symbol, self.interval, 1000, refresh=True)
        await self.market.stream(self.on_candle, self.stop_event, self.interval)

    async def analysis(self, symbol, interval, refresh=False):
        rows, error = await self.history(symbol, interval, 1000, refresh)
        if len(rows) < 220:
            return {'symbol': symbol, 'interval': interval, 'signal': 'WAIT', 'probabilities': None, 'risk_status': 'BLOCKED', 'explanation': error or 'At least 220 completed candles are required', 'updated_at': time.time(), 'source': 'unavailable', 'candles': len(rows)}
        try:
            validate_candles(rows, interval)
            complete = True
        except ValueError:
            complete = False
        frame = await asyncio.to_thread(enrich, pd.DataFrame(rows), INTERVALS[interval])
        row = frame.iloc[-1]
        public_only = all(r.get('source') == 'Binance public OHLCV' for r in rows)
        reliable = complete and public_only and not row[FEATURES].isna().any() and time.time() - row.time - INTERVALS[interval] <= INTERVALS[interval] * 1.5 and not self.config.offline and error is None
        bundle = self.bundles.get((symbol, interval))
        probs, version, horizon, degraded = None, None, 5, False
        if bundle and not row[FEATURES].isna().any():
            probs = (await asyncio.to_thread(predict, bundle, frame.tail(1)))[0]
            m = bundle['metadata']
            version, horizon = m['version'], m['horizon']
            report = self.monitor_reports.get((symbol, interval))
            if not report or report['candle_time'] != int(row.time):
                report = {**await asyncio.to_thread(monitor, bundle, pd.DataFrame(rows), INTERVALS[interval]), 'candle_time': int(row.time)}
                self.monitor_reports[(symbol, interval)] = report
            degraded = report['degraded']
        result = decision(row, probs, self.strategy, self.risk, symbol in self.paper.positions, reliable, version, horizon, degraded)
        result.update(symbol=symbol, interval=interval, updated_at=time.time(), source=', '.join(sorted({r.get('source', 'unknown') for r in rows})),
                      data_reliable=reliable, error=error, price=float(row.close), atr=float(row.atr), monitoring=self.monitor_reports.get((symbol, interval)),
                      indicators={k: float(row[k]) if np.isfinite(row[k]) else None for k in ['ema_9', 'ema_20', 'ema_50', 'ema_200', 'rsi', 'macd', 'atr', 'adx', 'bb_upper', 'bb_lower', 'vwap', 'obv', 'stoch_rsi']})
        if self.paper.account['emergency']:
            result.update(signal='WAIT', risk_status='BLOCKED', explanation='Emergency kill switch latched')
        self.analyses[(symbol, interval)] = result
        return result

    async def on_candle(self, symbol, interval, row):
        try:
            rows = self.store.candles(symbol, interval, 2)
            if rows and row['time'] > rows[-1]['time'] + INTERVALS[interval]:
                # Backfill the gap; never act on the missed historical signals.
                await self.market.download_range(symbol, interval, rows[-1]['time'] + INTERVALS[interval], row['time'])
            self.store.save_candles(symbol, interval, [row])
            key = f'{symbol}:{interval}'
            if self.last_processed.get(key, 0) >= row['time']:
                return
            result = await self.analysis(symbol, interval)
            self.last_processed[key] = row['time']
            self.store.put_many([(StateRecord, 'last_processed', self.last_processed), (Signal, f'{key}:{row["time"]}', result)])
            if self.running and result.get('data_reliable'):
                book = await self.market.book(symbol)
                self.paper.protect(symbol, book)
                order_id = f'{key}:{row["time"]}:{result["signal"]}'
                if result['signal'] in ['BUY', 'STRONG BUY']:
                    # All held assets require fresh valuation before portfolio risk approval.
                    for held in list(self.paper.positions):
                        held_book = await self.market.book(held)
                        self.paper.mark(held, held_book['bid'])
                    filters = await self.market.exchange_filters(symbol)
                    execution = self.paper.buy(symbol, book, result['atr'], filters, order_id)
                    result['execution'] = execution
                    result['risk_status'] = 'APPROVED' if execution['executed'] else 'BLOCKED'
                    if not execution['executed']:
                        result['explanation'] += '; ' + execution['reason']
                elif result['signal'] in ['SELL', 'STRONG SELL']:
                    result['execution'] = self.paper.sell(symbol, book, order_id)
                self.store.put(Signal, f'{key}:{row["time"]}', result)
            await self.broadcast()
        except Exception as exc:
            self.last_error = f'Signal processing failed safely: {exc}'
            log.exception('signal_processing_failed')

    async def protection_loop(self):
        while not self.stop_event.is_set():
            try:
                if not self.config.offline:
                    for symbol in list(self.paper.positions):
                        try:
                            book = await self.market.book(symbol)
                            self.paper.protect(symbol, book)
                        except Exception as exc:
                            self.last_error = f'Protection quote unavailable for {symbol}; exit may be delayed: {exc}'
                summary = self.paper.summary()
                if self.paper.positions or self.running:
                    self.store.put(Snapshot, str(int(time.time() // 60)), {'time': int(time.time()), 'equity': summary['equity'], 'drawdown': summary['drawdown']})
                await self.broadcast()
            except Exception:
                log.exception('protection_loop_error')
            await asyncio.sleep(3)

    def status(self):
        return {'running': self.running, 'mode': 'paper', 'live_trading_enabled': False, 'offline': self.config.offline,
                'emergency': self.paper.account['emergency'], 'interval': self.interval, 'market_connected': self.market.connected,
                'last_market_event': self.market.last_event or None, 'last_error': self.last_error or self.market.last_error,
                'symbols': SYMBOLS, 'timeframes': list(INTERVALS), 'updated_at': time.time()}

    async def broadcast(self):
        message = {'type': 'update', 'status': self.status(), 'account': self.paper.summary(), 'analyses': list(self.analyses.values())}
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(message), timeout=2)
            except Exception:
                self.clients.discard(ws)

    async def start_bot(self, interval):
        if self.config.offline:
            raise ValueError('Paper execution requires live public data; offline mode only supports research')
        if self.paper.account['emergency']:
            raise ValueError('Emergency stop is latched. Close positions and explicitly reset before starting.')
        if interval != self.interval:
            if self.paper.positions:
                raise ValueError('Close existing positions before changing execution timeframe')
            self.interval = interval
            if self.stream_task:
                self.stream_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self.stream_task
            self.stream_task = asyncio.create_task(self.stream_loop())
        self.running = True
        self.store.put(AppLog, uuid.uuid4().hex, {'event': 'bot_start', 'interval': interval, 'mode': 'paper', 'time': time.time()})
        return self.status()

    async def emergency(self):
        self.running = False
        self.paper.emergency()
        results = {}
        for symbol in list(self.paper.positions):
            try:
                results[symbol] = self.paper.protect(symbol, await self.market.book(symbol))
            except Exception as exc:
                results[symbol] = {'executed': False, 'reason': f'Exit pending fresh public quote: {exc}'}
        self.store.put(AppLog, uuid.uuid4().hex, {'event': 'emergency_stop', 'time': time.time(), 'results': results})
        return {'status': self.status(), 'exits': results, 'pending_exits': list(self.paper.positions)}

    def launch_job(self, kind, action):
        if any(j['status'] in ['queued', 'running'] for j in self.jobs.values()):
            raise ValueError('A research job is already running; wait for it to finish')
        job_id = uuid.uuid4().hex
        self.jobs[job_id] = {'id': job_id, 'kind': kind, 'status': 'queued', 'created_at': time.time()}

        async def run():
            async with self.job_lock:
                self.jobs[job_id]['status'] = 'running'
                try:
                    result = await asyncio.to_thread(action)
                    self.jobs[job_id].update(status='completed', result=result)
                except Exception as exc:
                    log.exception('research_job_failed')
                    self.jobs[job_id].update(status='failed', error=str(exc))
        self.tasks.append(asyncio.create_task(run()))
        return self.jobs[job_id]

    def train(self, request):
        rows = self.store.candles(request.symbol, request.interval, 100000, request.start, request.end)
        if not rows:
            raise ValueError('No cached candles; download or import historical data first')
        validate_candles(rows, request.interval)
        minimum_threshold = 2 * (self.risk.fee + self.risk.slippage) + request.spread
        threshold = max(request.threshold, minimum_threshold)
        bundle = train_models(pd.DataFrame(rows), request.symbol, request.interval, INTERVALS[request.interval], request.horizon, threshold)
        bundle['metadata']['data_sources'] = sorted({r.get('source', 'unknown') for r in rows})
        self.store.put(ModelRecord, bundle['metadata']['version'], bundle['metadata'])
        self.bundles[(request.symbol, request.interval)] = bundle
        return bundle['metadata']

    def backtest(self, request, compare=False):
        rows = self.store.candles(request.symbol, request.interval, 100000, request.start, request.end)
        validate_candles(rows, request.interval)
        if len(rows) < 250:
            raise ValueError('Need at least 250 contiguous cached candles in selected date range')
        frame = enrich(pd.DataFrame(rows), INTERVALS[request.interval])
        costs = Costs(request.fee, request.slippage, request.spread, request.delay)
        risk = self.risk.model_copy(update={'initial_capital': request.initial_capital, 'fee': request.fee, 'slippage': request.slippage})
        bundle = self.bundles.get((request.symbol, request.interval))
        needs_model = request.strategy in ['hybrid', 'ml'] or compare
        probs, warmup = None, 220
        if needs_model:
            if not bundle:
                raise ValueError('Train a model for this symbol/timeframe before hybrid, ML or ablation research')
            metadata = bundle['metadata']
            eligible = np.flatnonzero((frame.time >= metadata['trained_observed_until']) & frame[FEATURES].notna().all(axis=1))
            if not len(eligible) or len(frame) - eligible[0] < 20:
                raise ValueError('Need at least 20 out-of-sample candles after model calibration; extend range beyond training window')
            warmup = max(220, int(eligible[0]))
            probs = np.tile([0., 1., 0.], (len(frame), 1))
            valid = frame[FEATURES].notna().all(axis=1)
            probs[valid] = predict(bundle, frame[valid])
        horizon = bundle['metadata']['horizon'] if bundle else 5

        def hybrid_signals(strategy):
            signals, holding = ['HOLD'] * len(frame), False
            # Holding is evaluated by simulator; bearish exits remain valid instructions,
            # and simulator prevents shorts when flat.
            for i in range(warmup, len(frame)):
                row = frame.iloc[i]
                if row[FEATURES].isna().any():
                    signals[i] = 'WAIT'
                else:
                    signals[i] = decision(row, probs[i] if probs is not None else None, strategy, risk, holding=True, horizon=horizon)['signal']
            return signals

        def execute(name, strategy=None, multiplier=1., delay=None):
            c = Costs(costs.fee * multiplier, costs.slippage * multiplier, costs.spread * multiplier, delay or costs.delay)
            if name == 'buy_hold':
                return buy_and_hold(frame, risk, c, request.interval, warmup)
            signals = hybrid_signals(strategy or self.strategy) if name == 'hybrid' else baseline_signals(frame, name, probs)
            return simulate(frame, signals, risk, c, request.interval, warmup)

        if not compare:
            result = execute(request.strategy)
        else:
            results = {name: execute(name) for name in ['hybrid', 'buy_hold', 'ema', 'rsi', 'ml', 'technical']}
            ablations = {}
            for removed in ['ml', 'technical', 'structure', 'volume', 'multi_timeframe']:
                values = self.strategy.model_dump()
                total = 1 - values[removed]
                if total <= 0:
                    continue
                for key in ['ml', 'technical', 'structure', 'volume', 'multi_timeframe']:
                    values[key] = 0 if key == removed else values[key] / total
                ablations[f'without_{removed}'] = execute('hybrid', StrategySettings(**values))['metrics']
            stress = {f'costs_{m}x': execute('hybrid', multiplier=m)['metrics'] for m in [2, 3]}
            stress['delay_3_bars'] = execute('hybrid', delay=max(3, costs.delay))['metrics']
            # Contiguous regime segments; do not stitch disjoint candles into fake sequences.
            regimes = {}
            labels = [regime(frame.iloc[i]) for i in range(warmup, len(frame))]
            hybrid_sequence = hybrid_signals(self.strategy)
            start = warmup
            for i in range(warmup + 1, len(frame) + 1):
                if i == len(frame) or labels[i - warmup] != labels[start - warmup]:
                    if i - start >= 20:
                        segment = frame.iloc[start:i].reset_index(drop=True)
                        original = hybrid_sequence[start:i]
                        regimes[f'{labels[start-warmup]}:{int(segment.time.iloc[0])}'] = simulate(segment, original, risk, costs, request.interval, 0)['metrics']
                    start = i
            result = {'strategies': results, 'ablations': ablations, 'stress': stress, 'regime_segments': regimes}
        result.update(symbol=request.symbol, interval=request.interval, evaluated_from=int(frame.time.iloc[warmup]),
                      evaluated_to=int(frame.time.iloc[-1]), dataset_rows=len(frame), model_version=bundle['metadata']['version'] if needs_model else None,
                      source=', '.join(sorted({r.get('source', 'unknown') for r in rows})), caution='Research simulation; estimated costs, no guarantee of profitability')
        self.store.put(BacktestRecord, uuid.uuid4().hex, result)
        return result
