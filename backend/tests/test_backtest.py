import pandas as pd
import pytest
from app.backtesting.engine import simulate, Costs, buy_and_hold
from app.core.config import RiskSettings


def simple_frame():
    return pd.DataFrame([dict(time=i * 60, open=100., high=101., low=99., close=100., atr=1.) for i in range(8)])


def test_execution_next_open_and_fees():
    frame = simple_frame()
    frame.loc[1:, ['open', 'close', 'high', 'low']] = [110, 110, 111, 109]
    signals = ['BUY', 'SELL'] + ['HOLD'] * 6
    result = simulate(frame, signals, costs=Costs(fee=.001, slippage=0, spread=0), warmup=0)
    trade = result['trades'][0]
    assert trade['entry_time'] == 60
    assert trade['entry_price'] == 110
    assert trade['pnl'] == pytest.approx(-trade['fees'])
    assert result['equity_curve'][-1]['equity'] == pytest.approx(1000 + sum(t['pnl'] for t in result['trades']))


def test_stop_first_and_gap():
    f = simple_frame()
    f.loc[1, ['high', 'low']] = [110, 90]
    r = simulate(f, ['BUY'] + ['HOLD'] * 7, costs=Costs(0, 0, 0), warmup=0)
    assert r['trades'][0]['reason'] == 'stop'
    assert r['trades'][0]['exit_price'] == 98
    f = simple_frame()
    f.loc[2, ['open', 'high', 'low', 'close']] = [90, 91, 89, 90]
    r = simulate(f, ['BUY'] + ['HOLD'] * 7, costs=Costs(0, 0, 0), warmup=0)
    assert r['trades'][0]['exit_price'] == 90


def test_cannot_fill_on_signal_bar():
    with pytest.raises(ValueError):
        simulate(simple_frame(), ['BUY'] * 8, costs=Costs(delay=0), warmup=0)
    r = buy_and_hold(simple_frame(), RiskSettings(), Costs(), '1m', 0)
    assert r['metrics']['net_profit'] < 0
