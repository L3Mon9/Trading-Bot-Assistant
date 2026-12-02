import asyncio
import json
from unittest.mock import patch
import pytest
from app.core.config import Settings
from app.data.market import MarketData
from app.database.store import Store


@pytest.mark.asyncio
async def test_websocket_reconnect_and_completed_candles_only():
    stop = asyncio.Event()
    received, calls = [], []
    class Connection:
        async def __aenter__(self):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionError('synthetic disconnect')
            return self
        async def __aexit__(self, *args):
            return False
        async def recv(self):
            closed = bool(received)
            received.append('message')
            return json.dumps({'data': {'k': {'s': 'BTCUSDT', 'x': closed, 't': 60000, 'o': '100', 'h': '101', 'l': '99', 'c': '100', 'v': '50'}}})
    async def callback(symbol, interval, row):
        assert len(received) == 2
        stop.set()
    market = MarketData(Settings(), Store('sqlite:///:memory:'))
    try:
        with patch('app.data.market.websockets.connect', return_value=Connection()):
            await asyncio.wait_for(market.stream(callback, stop), timeout=4)
        assert len(calls) == 2
    finally:
        await market.close()
