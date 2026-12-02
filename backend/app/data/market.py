import asyncio
import json
import logging
import time
import httpx
import numpy as np
import websockets
from app.core.config import SYMBOLS, INTERVALS

log = logging.getLogger(__name__)


def validate_candles(rows, interval, now=None):
    now = now or time.time()
    step = INTERVALS[interval]
    ordered = sorted(rows, key=lambda r: r['time'])
    seen = set()
    for row in ordered:
        values = [row[k] for k in ['open', 'high', 'low', 'close', 'volume']]
        if not np.isfinite(values).all() or min(values[:4]) <= 0 or values[4] < 0:
            raise ValueError('Invalid OHLCV values')
        if row['low'] > min(row['open'], row['close']) or row['high'] < max(row['open'], row['close']) or row['high'] < row['low']:
            raise ValueError('Invalid candle range')
        if row['time'] % step:
            raise ValueError('Misaligned candle timestamp')
        if row['time'] + step > now:
            raise ValueError('Incomplete candle')
        if row['time'] in seen:
            raise ValueError('Duplicate candle timestamp')
        seen.add(row['time'])
    if any(b['time'] - a['time'] != step for a, b in zip(ordered, ordered[1:])):
        raise ValueError('Missing candles: contiguous data required')
    return ordered


class MarketData:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.client = httpx.AsyncClient(base_url=config.binance_rest_url, timeout=20)
        self.lock = asyncio.Lock()
        self.next_request = 0.
        self.last_error = None
        self.connected = False
        self.last_event = 0.
        self.books = {}
        self.filters = {}

    async def request(self, path, params):
        if self.config.offline:
            raise RuntimeError('Offline mode: public exchange access disabled; import historical CSV')
        async with self.lock:
            await asyncio.sleep(max(0, self.next_request - time.monotonic()))
            for attempt in range(4):
                response = await self.client.get(path, params=params)
                self.next_request = time.monotonic() + .3
                if response.status_code in [418, 429]:
                    # A ban/rate-limit response suspends requests for the server's Retry-After.
                    self.next_request = time.monotonic() + max(60, float(response.headers.get('Retry-After', 60)))
                    raise RuntimeError('Exchange rate limited; requests suspended until Retry-After')
                if response.status_code >= 500 and attempt < 3:
                    await asyncio.sleep(2 ** attempt)
                    continue
                response.raise_for_status()
                return response.json()

    async def history(self, symbol, interval, limit=1000, start=None, end=None):
        if symbol not in SYMBOLS or interval not in INTERVALS:
            raise ValueError('Unsupported symbol or interval')
        params = {'symbol': symbol, 'interval': interval, 'limit': min(limit, 1000)}
        if start is not None:
            params['startTime'] = int(start * 1000)
        if end is not None:
            params['endTime'] = int(end * 1000)
        data = await self.request('/api/v3/klines', params)
        rows = [{'time': int(r[0] // 1000), **{k: float(r[i]) for k, i in [('open', 1), ('high', 2), ('low', 3), ('close', 4), ('volume', 5)]}} for r in data if r[6] < time.time() * 1000]
        rows = validate_candles(rows, interval)
        self.store.save_candles(symbol, interval, rows)
        return rows

    async def download_range(self, symbol, interval, start, end):
        cursor = start
        while cursor < end:
            rows = await self.history(symbol, interval, 1000, cursor, end)
            if not rows:
                break
            cursor = rows[-1]['time'] + INTERVALS[interval]
        return self.store.candles(symbol, interval, 100000, start, end)

    async def exchange_filters(self, symbol):
        if symbol not in self.filters:
            info = await self.request('/api/v3/exchangeInfo', {'symbol': symbol})
            item = info['symbols'][0]
            if item['status'] != 'TRADING' or not item.get('isSpotTradingAllowed', False):
                raise ValueError('Symbol unavailable for spot trading')
            f = {r['filterType']: r for r in item['filters']}
            lot = f.get('MARKET_LOT_SIZE', f['LOT_SIZE'])
            if float(lot['stepSize']) == 0:
                lot = f['LOT_SIZE']
            self.filters[symbol] = {'step': float(lot['stepSize']), 'min_qty': float(lot['minQty']), 'max_qty': float(lot['maxQty']), 'min_notional': float(f.get('NOTIONAL', f.get('MIN_NOTIONAL', {})).get('minNotional', 10)), 'max_notional': float(f.get('NOTIONAL', {}).get('maxNotional', 1e15))}
        return self.filters[symbol]

    async def book(self, symbol):
        data = await self.request('/api/v3/depth', {'symbol': symbol, 'limit': 20})
        bids, asks = data['bids'], data['asks']
        bid, ask = float(bids[0][0]), float(asks[0][0])
        buy = sum(float(p) * float(q) for p, q in bids)
        sell = sum(float(p) * float(q) for p, q in asks)
        if bid <= 0 or ask < bid:
            raise ValueError('Invalid order book')
        result = {'bid': bid, 'ask': ask, 'spread': (ask - bid) / ((ask + bid) / 2), 'imbalance': (buy - sell) / (buy + sell), 'timestamp': time.time()}
        self.books[symbol] = result
        return result

    async def stream(self, callback, stop, interval='1m'):
        streams = '/'.join(f'{s.lower()}@kline_{interval}' for s in SYMBOLS)
        delay = 1
        while not stop.is_set():
            try:
                async with websockets.connect(f'{self.config.binance_ws_url}?streams={streams}', ping_interval=20, ping_timeout=20, close_timeout=5) as ws:
                    self.connected = True
                    self.last_error = None
                    delay = 1
                    while not stop.is_set():
                        message = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
                        self.last_event = time.time()
                        k = message.get('data', message).get('k')
                        if k and k['x']:
                            row = {'time': k['t'] // 1000, **{field: float(k[key]) for field, key in [('open', 'o'), ('high', 'h'), ('low', 'l'), ('close', 'c'), ('volume', 'v')]}}
                            validate_candles([row], interval)
                            await callback(k['s'], interval, row)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                log.warning('market_stream_reconnect %s', exc)
            finally:
                self.connected = False
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 60)

    async def close(self):
        await self.client.aclose()
