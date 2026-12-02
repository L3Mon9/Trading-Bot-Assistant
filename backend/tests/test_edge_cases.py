import numpy as np
import pytest
from fastapi.testclient import TestClient
from app.core.config import Settings, RiskSettings
from app.main import create_app
from app.risk_management.risk import RiskEngine
from app.indicators.technical import indicators
from app.data.market import MarketData
from app.database.store import Store


def test_flat_indicators_have_expected_values(candles):
    frame = candles.copy()
    frame[['open', 'close']] = 100.
    frame['high'], frame['low'], frame['volume'] = 101., 99., 10.
    row = indicators(frame).iloc[-1]
    for name in ['ema_9', 'ema_20', 'ema_50', 'ema_200', 'sma', 'bb_upper', 'bb_lower', 'vwap']:
        assert row[name] == pytest.approx(100)
    assert row.rsi == 50
    assert row.macd == row.macd_hist == row.obv == 0
    assert row.atr == pytest.approx(2)
    assert row.stoch_rsi == .5
    assert row.volume_ma == 10


@pytest.mark.parametrize('change,positions,exposure', [({'emergency': True}, {}, 0), ({'day_start_equity': 1100}, {}, 0), ({'peak_equity': 1200}, {}, 0), ({'consecutive_losses': 3}, {}, 0), ({'last_trade_at': 99999}, {}, 0), ({}, {'BTC': {}, 'ETH': {}}, 0), ({}, {}, 500)])
def test_each_account_limit_overrides_entry(change, positions, exposure):
    account = {'cash': 1000, 'day_start_equity': 1000, 'peak_equity': 1000, 'consecutive_losses': 0, 'last_trade_at': 0, **change}
    book = {'spread': .0001, 'timestamp': 100000}
    filters = {'step': .001, 'min_qty': .001, 'max_qty': 1000, 'min_notional': 10}
    result = RiskEngine().approve(account, positions, 1000, exposure, 100, 1, book, filters, 100000)
    assert not result['approved']
    assert result['quantity'] == 0


def test_zero_volume_returns_wait_without_invalid_json(candles):
    frame = candles.copy()
    frame['volume'] = 0
    with TestClient(create_app(Settings(database_url='sqlite:///:memory:', offline=True))) as client:
        assert client.post('/api/market/import', content=frame.to_csv(index=False)).status_code == 200
        response = client.get('/api/analysis')
        assert response.status_code == 200, response.text
        assert response.json()['signal'] == 'WAIT'
        assert response.json()['volume_ratio'] is None


@pytest.mark.asyncio
async def test_rate_limit_suspends_exchange_requests():
    import httpx
    market = MarketData(Settings(), Store('sqlite:///:memory:'))
    calls = []
    async def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={'Retry-After': '120'})
    await market.client.aclose()
    market.client = httpx.AsyncClient(base_url='https://example.invalid', transport=httpx.MockTransport(respond))
    try:
        import time
        with pytest.raises(RuntimeError, match='rate limited'):
            await market.request('/api/v3/klines', {})
        assert market.next_request - time.monotonic() > 119
        assert len(calls) == 1
    finally:
        await market.close()
