"""Causal close-of-bar indicators. No backfill, centered windows or negative shifts."""
import numpy as np
import pandas as pd


def wilder(series, period=14):
    return series.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def rsi(close, period=14):
    delta = close.diff()
    up, down = wilder(delta.clip(lower=0), period), wilder(-delta.clip(upper=0), period)
    result = 100 - 100 / (1 + up / down.replace(0, np.nan))
    return result.mask((down == 0) & (up > 0), 100).mask((down == 0) & (up == 0), 50)


def indicators(frame):
    d = frame.copy()
    c, h, l, v = d.close, d.high, d.low, d.volume
    for period in [9, 20, 50, 200]:
        d[f'ema_{period}'] = c.ewm(span=period, adjust=False, min_periods=period).mean()
    d['sma'] = c.rolling(20).mean()
    d['rsi'] = rsi(c)
    d['macd'] = c.ewm(span=12, adjust=False, min_periods=12).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean()
    d['macd_signal'] = d.macd.ewm(span=9, adjust=False, min_periods=9).mean()
    d['macd_hist'] = d.macd - d.macd_signal
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    d['atr'] = wilder(tr)
    up, down = h.diff(), -l.diff()
    plus = wilder(up.where((up > down) & (up > 0), 0)) / d.atr.replace(0, np.nan) * 100
    minus = wilder(down.where((down > up) & (down > 0), 0)) / d.atr.replace(0, np.nan) * 100
    d['adx'] = wilder((plus - minus).abs() / (plus + minus).replace(0, np.nan) * 100).fillna(0)
    deviation = c.rolling(20).std(ddof=0)
    d['bb_upper'], d['bb_lower'] = d.sma + 2 * deviation, d.sma - 2 * deviation
    # UTC-session VWAP; no volume from subsequent sessions or bars.
    day = pd.to_datetime(d.time, unit='s', utc=True).dt.floor('D')
    d['vwap'] = (((h + l + c) / 3 * v).groupby(day).cumsum() / v.groupby(day).cumsum().replace(0, np.nan))
    d['obv'] = (np.sign(c.diff()).fillna(0) * v).cumsum()
    lo, hi = d.rsi.rolling(14).min(), d.rsi.rolling(14).max()
    d['stoch_rsi'] = ((d.rsi - lo) / (hi - lo).replace(0, np.nan)).fillna(.5)
    d['volume_ma'] = v.rolling(20).mean()
    d['volume_ratio'] = v / d.volume_ma.replace(0, np.nan)
    d['atr_ratio'] = d.atr / c
    d['momentum'] = c.pct_change(5)
    return d
