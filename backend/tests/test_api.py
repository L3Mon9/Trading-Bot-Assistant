import time
from fastapi.testclient import TestClient
from app.core.config import Settings
from app.main import create_app


def config(**kwargs):
    return Settings(database_url='sqlite:///:memory:', offline=True, **kwargs)


def test_offline_api_import_backtest_websocket_and_emergency(candles):
    with TestClient(create_app(config())) as client:
        assert client.get('/api/health').json()['live_trading_enabled'] is False
        assert client.post('/api/bot/start', json={}).status_code == 422
        assert client.get('/api/analysis').json()['signal'] == 'WAIT'
        response = client.post('/api/market/import', content=candles.to_csv(index=False), headers={'Content-Type': 'text/csv'})
        assert response.status_code == 200, response.text
        history = client.get('/api/market/history').json()
        assert len(history['candles']) == 1000
        assert 'unverified' in history['source']
        assert history['stale']
        analysis = client.get('/api/analysis').json()
        assert analysis['probabilities'] is None
        assert not analysis['data_reliable']
        job = client.post('/api/backtests/run', json={'strategy': 'ema'}).json()
        for _ in range(200):
            result = client.get('/api/jobs/' + job['id']).json()
            if result['status'] in ['completed', 'failed']:
                break
            time.sleep(.02)
        assert result['status'] == 'completed', result
        assert result['result']['metrics']['total_trades'] >= 0
        assert client.get('/api/backtests').json()
        with client.websocket_connect('/ws') as ws:
            event = ws.receive_json()
            assert event['account']['mode'] == 'paper'
        assert client.post('/api/bot/emergency').json()['status']['emergency']
        assert not client.post('/api/bot/reset').json()['emergency']
        assert client.post('/api/backtests/run', json={'delay': 0}).status_code == 422
        assert client.get('/api/market/history?symbol=NOTREAL').status_code == 422


def test_auth_origin_and_risk_validation():
    with TestClient(create_app(config(api_token='unit-test-only'))) as client:
        assert client.get('/docs').status_code == 200
        assert 'LocalToken' in client.get('/openapi.json').json()['components']['securitySchemes']
        assert client.get('/api/paper/balance').status_code == 401
        assert client.get('/api/paper/balance', headers={'Authorization': 'Bearer unit-test-only'}).status_code == 200
        assert client.post('/api/bot/emergency', headers={'Origin': 'https://untrusted.invalid'}).status_code == 403
        headers = {'Authorization': 'Bearer unit-test-only'}
        assert client.put('/api/settings/strategy', json={'ml': 1}, headers=headers).status_code == 422
        assert client.put('/api/settings/risk', json={'risk_per_trade': .9}, headers=headers).status_code == 422
