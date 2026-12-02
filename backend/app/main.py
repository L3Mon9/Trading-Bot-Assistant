import asyncio
import contextlib
import io
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import pandas as pd
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.openapi.utils import get_openapi
from app.core.config import settings, RiskSettings, StrategySettings, INTERVALS
from app.api.schemas import Symbol, Interval, DateRange, TrainingRequest, BacktestRequest, StartRequest
from app.services.runtime import Runtime
from app.data.market import validate_candles
from app.database.store import Trade, Signal, Snapshot, ModelRecord, BacktestRecord, RiskRecord, StateRecord


class JSONFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({'timestamp': time.time(), 'level': record.levelname, 'logger': record.name, 'message': record.getMessage(),
                           'exception': self.formatException(record.exc_info) if record.exc_info else None})


handler = logging.StreamHandler()
handler.setFormatter(JSONFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])


def create_app(config=settings):
    @asynccontextmanager
    async def lifespan(app):
        runtime = Runtime(config)
        app.state.runtime = runtime
        await runtime.start_services()
        yield
        await runtime.close()

    app = FastAPI(title='Hybrid AI Trading Research API', version='1.0.0', lifespan=lifespan,
                  description='Spot-only internal paper trading. No live order submission. Research metrics are computed from supplied/cached data.')
    app.add_middleware(CORSMiddleware, allow_origins=config.cors_origins, allow_methods=['GET', 'POST', 'PUT'], allow_headers=['Content-Type', 'Authorization'])
    requests = defaultdict(deque)

    @app.middleware('http')
    async def guard(request: Request, call_next):
        if request.method == 'OPTIONS':
            return await call_next(request)
        client = request.client.host if request.client else 'local'
        now = time.monotonic()
        q = requests[client]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= 180:
            return JSONResponse({'detail': 'API rate limit: 180 requests/minute'}, status_code=429, headers={'Retry-After': '60'})
        q.append(now)
        if len(requests) > 10000:
            for key in list(requests):
                if not requests[key] or requests[key][-1] < now - 60:
                    del requests[key]
        origin = request.headers.get('origin')
        if request.method in ['POST', 'PUT', 'DELETE'] and origin and origin not in config.cors_origins:
            return JSONResponse({'detail': 'Origin not allowed'}, status_code=403)
        if config.api_token and request.url.path not in ['/api/health', '/docs', '/openapi.json', '/redoc', '/docs/oauth2-redirect']:
            token = request.headers.get('authorization', '').removeprefix('Bearer ')
            if not secrets.compare_digest(token, config.api_token):
                return JSONResponse({'detail': 'Valid API token required'}, status_code=401)
        content_length = request.headers.get('content-length', '0')
        if not content_length.isdigit():
            return JSONResponse({'detail': 'Invalid Content-Length'}, status_code=400)
        if int(content_length) > 20_000_000:
            return JSONResponse({'detail': 'Request exceeds 20 MB'}, status_code=413)
        try:
            return await call_next(request)
        except Exception:
            logging.exception('api_request_failed')
            return JSONResponse({'detail': 'Internal operation failed safely; see server log'}, status_code=500)

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse({'detail': str(exc)}, status_code=422)

    def rt():
        return app.state.runtime

    def openapi_schema():
        if not app.openapi_schema:
            schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
            schema.setdefault('components', {}).setdefault('securitySchemes', {})['LocalToken'] = {'type': 'http', 'scheme': 'bearer', 'description': 'Optional API_TOKEN configured in backend/.env'}
            if config.api_token:
                schema['security'] = [{'LocalToken': []}]
            app.openapi_schema = schema
        return app.openapi_schema
    app.openapi = openapi_schema

    @app.get('/api/health')
    def health():
        return {'status': 'ok', 'mode': 'paper', 'live_trading_enabled': False}

    @app.get('/api/bot/status')
    def status():
        return rt().status()

    @app.post('/api/bot/start')
    async def start(request: StartRequest):
        return await rt().start_bot(request.interval)

    @app.post('/api/bot/stop')
    async def stop():
        rt().running = False
        return {**rt().status(), 'message': 'New entries stopped. Protective exits remain active while server runs.'}

    @app.post('/api/bot/emergency')
    async def emergency():
        return await rt().emergency()

    @app.post('/api/bot/reset')
    async def reset():
        if rt().running or rt().paper.positions:
            raise ValueError('Stop bot and close all positions before reset')
        rt().paper.account['emergency'] = False
        rt().paper.account['consecutive_losses'] = 0
        rt().paper.persist()
        return rt().status()

    @app.get('/api/market/history')
    async def history(symbol: Symbol = 'BTCUSDT', interval: Interval = '1m', limit: int = 1000, refresh: bool = False):
        if not 1 <= limit <= 10000:
            raise ValueError('Limit must be 1–10000')
        rows, error = await rt().history(symbol, interval, limit, refresh)
        return {'symbol': symbol, 'interval': interval, 'candles': rows, 'source': ', '.join(sorted({r.get('source', 'unknown') for r in rows})) or 'unavailable', 'error': error,
                'stale': not rows or time.time() - rows[-1]['time'] - INTERVALS[interval] > INTERVALS[interval] * 1.5}

    @app.get('/api/market/book')
    async def book(symbol: Symbol = 'BTCUSDT'):
        try:
            return await rt().market.book(symbol)
        except Exception as exc:
            raise HTTPException(503, f'Public order book unavailable: {exc}') from exc

    @app.post('/api/market/download')
    async def download(request: DateRange):
        if request.start is None or request.end is None:
            raise ValueError('Start and end timestamps are required')
        rows = await rt().market.download_range(request.symbol, request.interval, request.start, request.end)
        return {'stored_candles': len(rows), 'source': 'Binance public historical OHLCV'}

    @app.post('/api/market/import')
    async def import_csv(request: Request, symbol: Symbol = 'BTCUSDT', interval: Interval = '1m'):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 20_000_000:
                raise HTTPException(413, 'CSV exceeds 20 MB')
        try:
            frame = pd.read_csv(io.StringIO(body.decode('utf-8-sig')))
            keys = ['time', 'open', 'high', 'low', 'close', 'volume']
            frame = frame[keys]
            if not pd.api.types.is_numeric_dtype(frame.time):
                frame['time'] = pd.to_datetime(frame.time, utc=True).astype('int64') // 10**9
            if (frame.time > 10**11).any():
                raise ValueError('Use UNIX seconds or ISO timestamps, not milliseconds')
            for k in keys:
                frame[k] = pd.to_numeric(frame[k], errors='raise')
            if (frame.time % 1 != 0).any():
                raise ValueError('Timestamps must use integer seconds')
            frame['time'] = frame.time.astype('int64')
            rows = validate_candles(frame.to_dict('records'), interval)
            if not rows or len(rows) > 100000:
                raise ValueError('Import requires 1–100000 rows')
            rt().store.save_candles(symbol, interval, rows, source='User-imported CSV (unverified)')
            return {'stored_candles': len(rows), 'source': 'user-imported historical CSV; authenticity not independently verified'}
        except (KeyError, UnicodeError, pd.errors.ParserError) as exc:
            raise ValueError('CSV requires time,open,high,low,close,volume columns') from exc

    @app.get('/api/analysis')
    async def analysis(symbol: Symbol = 'BTCUSDT', interval: Interval = '1m'):
        return await rt().analysis(symbol, interval)

    @app.get('/api/signals')
    def signals():
        return rt().store.all(Signal, 200)

    @app.get('/api/paper/balance')
    def balance():
        return rt().paper.summary()

    @app.get('/api/paper/positions')
    def positions():
        return rt().paper.summary()['positions']

    @app.post('/api/paper/positions/{symbol}/close')
    async def close_position(symbol: Symbol):
        if symbol not in rt().paper.positions:
            raise ValueError('No position for symbol')
        book = await rt().market.book(symbol)
        return rt().paper.sell(symbol, book, f'manual:{symbol}:{time.time_ns()}', 'manual')

    @app.get('/api/paper/trades')
    def trades():
        return rt().store.all(Trade, 1000)

    @app.get('/api/paper/equity')
    def equity():
        return list(reversed(rt().store.all(Snapshot, 2000)))

    @app.get('/api/settings/risk')
    def risk():
        return rt().risk.model_dump()

    @app.put('/api/settings/risk')
    def update_risk(request: RiskSettings):
        if rt().running or rt().paper.positions:
            raise ValueError('Stop bot and close positions before changing risk settings')
        if request.initial_capital != rt().paper.account['initial_capital']:
            raise ValueError('Existing paper account capital cannot be reset through risk settings')
        rt().risk = request
        rt().paper.risk = request
        rt().store.put(RiskRecord, 'active', request.model_dump())
        return request

    @app.get('/api/settings/strategy')
    def strategy():
        return rt().strategy.model_dump()

    @app.put('/api/settings/strategy')
    def update_strategy(request: StrategySettings):
        if rt().running:
            raise ValueError('Stop bot before changing strategy')
        rt().strategy = request
        rt().store.put(StateRecord, 'strategy', request.model_dump())
        return request

    @app.post('/api/models/train', status_code=202)
    async def train(request: TrainingRequest):
        return rt().launch_job('training', lambda: rt().train(request))

    @app.get('/api/models')
    def models():
        return rt().store.all(ModelRecord, 100)

    @app.get('/api/models/evaluation')
    def evaluation(symbol: Symbol = 'BTCUSDT', interval: Interval = '1m'):
        bundle = rt().bundles.get((symbol, interval))
        return {'available': bool(bundle), 'metadata': bundle['metadata'] if bundle else None, 'monitoring': rt().monitor_reports.get((symbol, interval))}

    @app.post('/api/backtests/run', status_code=202)
    async def backtest(request: BacktestRequest):
        return rt().launch_job('backtest', lambda: rt().backtest(request))

    @app.post('/api/backtests/compare', status_code=202)
    async def compare(request: BacktestRequest):
        return rt().launch_job('comparison', lambda: rt().backtest(request, compare=True))

    @app.get('/api/backtests')
    def backtests():
        return rt().store.all(BacktestRecord, 10)

    @app.get('/api/jobs/{job_id}')
    def job(job_id: str):
        if job_id not in rt().jobs:
            raise HTTPException(404, 'Job not found (job polling IDs are process-local; completed research persists separately)')
        return rt().jobs[job_id]

    @app.websocket('/ws')
    async def dashboard(ws: WebSocket):
        origin = ws.headers.get('origin')
        if origin and origin not in config.cors_origins:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            # Token is sent as first message, not a URL/query string in access logs.
            if config.api_token:
                auth = await asyncio.wait_for(ws.receive_json(), timeout=5)
                if not secrets.compare_digest(str(auth.get('token', '')), config.api_token):
                    await ws.close(code=1008)
                    return
            rt().clients.add(ws)
            await ws.send_json({'type': 'update', 'status': rt().status(), 'account': rt().paper.summary(), 'analyses': list(rt().analyses.values())})
            while True:
                await ws.receive_text()
        except (WebSocketDisconnect, asyncio.TimeoutError):
            pass
        finally:
            rt().clients.discard(ws)
    return app


app = create_app()
