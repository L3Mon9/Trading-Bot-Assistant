import pytest
from app.core.config import RiskSettings
from app.database.store import Store, Trade
from app.paper_trading.engine import PaperEngine
from app.risk_management.risk import RiskEngine
from app.strategies.hybrid import decision
from app.machine_learning.features import enrich

FILTERS = {'step': .001, 'min_qty': .001, 'max_qty': 100000, 'min_notional': 10}


def book(price=100, now=100000):
    return {'bid': price, 'ask': price + .01, 'spread': .0001, 'timestamp': now}


def test_paper_persistence_duplicate_fees_and_emergency():
    store = Store('sqlite:///:memory:')
    risk = RiskSettings(cooldown_seconds=0)
    p = PaperEngine(store, risk)
    result = p.buy('BTCUSDT', book(), 1, FILTERS, 'same', 100000)
    assert result['executed']
    assert p.account['cash'] < 1000
    assert not p.buy('BTCUSDT', book(), 1, FILTERS, 'same', 100000)['executed']
    restarted = PaperEngine(store, risk)
    assert 'BTCUSDT' in restarted.positions
    assert restarted.account['cash'] == p.account['cash']
    restarted.emergency()
    assert not restarted.buy('ETHUSDT', book(), 1, FILTERS, 'second', 100000)['executed']
    restarted.protect('BTCUSDT', book(99, 100001), 100001)
    assert not restarted.positions
    assert restarted.account['cash'] == pytest.approx(1000 + restarted.account['realized_pnl'])
    assert len(store.all(Trade)) == 2


def test_risk_budget_and_stale_spread_minimum():
    p = PaperEngine(Store('sqlite:///:memory:'), RiskSettings(cooldown_seconds=0))
    p.mark('BTCUSDT', 100, 100000)
    args = [p.account, {}, 1000, 0, 100, 1, book(), FILTERS, 100000]
    approval = RiskEngine(p.risk).approve(*args)
    assert approval['approved']
    assert approval['quantity'] * (2 + 100 * (.002 + .001 + .0001)) <= 5
    assert round(approval['quantity'], 3) == approval['quantity']
    args[-1] = 100020
    assert not RiskEngine(p.risk).approve(*args)['approved']
    args[-1] = 100000
    args[-3] = dict(book(), spread=.1)
    assert not RiskEngine(p.risk).approve(*args)['approved']


def test_stop_gap_and_take_profit():
    for price, reason in [(80, 'stop'), (120, 'take_profit')]:
        p = PaperEngine(Store('sqlite:///:memory:'), RiskSettings(cooldown_seconds=0, max_daily_loss=.1, max_drawdown=.3))
        p.buy('BTCUSDT', book(), 1, FILTERS, 'entry', 100000)
        result = p.protect('BTCUSDT', book(price, 100001), 100001)
        assert result['trade']['reason'] == reason
        assert result['trade']['price'] == pytest.approx(price * (1 - p.risk.slippage))


def test_hybrid_unavailable_stale_and_spot_only(candles):
    row = enrich(candles).iloc[-1]
    result = decision(row)
    assert result['signal'] == 'WAIT'
    assert result['probabilities'] is None
    assert 'No calibrated model' in result['explanation']
    result = decision(row, [.1, .1, .8], reliable=False)
    assert result['signal'] == 'WAIT'
    assert 'stale' in result['explanation']
    assert -1 <= result['directional_score'] <= 1
