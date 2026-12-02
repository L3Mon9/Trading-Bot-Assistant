import numpy as np


def structure(frame, width=3):
    """A pivot at t-width is released only at t, after width right-hand bars."""
    d = frame.copy()
    size = width * 2 + 1
    pivot_h = d.high.shift(width).where(d.high.shift(width) == d.high.rolling(size).max())
    pivot_l = d.low.shift(width).where(d.low.shift(width) == d.low.rolling(size).min())
    previous_h, previous_l = pivot_h.ffill().shift(), pivot_l.ffill().shift()
    d['higher_high'] = (pivot_h > previous_h).astype(int)
    d['lower_high'] = (pivot_h < previous_h).astype(int)
    d['higher_low'] = (pivot_l > previous_l).astype(int)
    d['lower_low'] = (pivot_l < previous_l).astype(int)
    d['resistance'], d['support'] = pivot_h.ffill(), pivot_l.ffill()
    upper, lower = d.resistance.shift(), d.support.shift()
    bullish = (d.close > upper) & (d.close.shift() <= upper)
    bearish = (d.close < lower) & (d.close.shift() >= lower)
    d['bos'] = bullish.astype(int) - bearish.astype(int)
    trend = d.bos.replace(0, np.nan).ffill().fillna(0)
    d['choch'] = d.bos.where((d.bos != 0) & (d.bos != trend.shift()), 0)
    d['false_breakout'] = ((d.high > upper) & (d.close < upper)).astype(int) - ((d.low < lower) & (d.close > lower)).astype(int)
    rolling_range = (d.high.rolling(20).max() - d.low.rolling(20).min()) / d.close
    d['consolidation'] = (rolling_range < .02).astype(int)
    # Observable high-volume pivot areas; these are inferred zones, not hidden orders.
    d['liquidity_high'] = pivot_h.where(d.volume > d.volume.rolling(20).mean()).ffill()
    d['liquidity_low'] = pivot_l.where(d.volume > d.volume.rolling(20).mean()).ffill()
    d['structure_score'] = ((d.close - (d.support + d.resistance) / 2) / ((d.resistance - d.support) / 2).replace(0, np.nan)).clip(-1, 1).fillna(0)
    return d
