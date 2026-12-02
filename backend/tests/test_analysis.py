import numpy as np
import pandas as pd
from app.indicators.technical import indicators, rsi
from app.market_structure.structure import structure


def test_rsi_and_ema(candles):
    assert rsi(pd.Series(np.arange(40, dtype=float))).iloc[-1] == 100
    assert rsi(pd.Series(np.ones(40))).iloc[-1] == 50
    d = indicators(candles)
    expected = candles.close.ewm(span=9, adjust=False, min_periods=9).mean()
    pd.testing.assert_series_equal(d.ema_9, expected, check_names=False)
    assert d.atr.iloc[-1] > 0
    assert d.bb_lower.iloc[-1] <= d.sma.iloc[-1] <= d.bb_upper.iloc[-1]


def test_indicator_and_structure_prefix_invariance(candles):
    full = structure(indicators(candles))
    prefix = structure(indicators(candles.iloc[:700]))
    pd.testing.assert_frame_equal(full.iloc[:700], prefix)


def test_swings_only_released_after_confirmation():
    d = pd.DataFrame({'high': [1, 2, 5, 2, 1, 2, 6], 'low': [0, 1, 3, 1, 0, 1, 4], 'close': [1, 2, 4, 2, 1, 2, 5], 'volume': [10] * 7})
    result = structure(d, 2)
    assert result.resistance.iloc[:4].isna().all()
    assert result.resistance.iloc[4] == 5
