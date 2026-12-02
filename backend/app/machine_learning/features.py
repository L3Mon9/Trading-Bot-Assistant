import numpy as np
import pandas as pd
from app.indicators.technical import indicators
from app.market_structure.structure import structure

FEATURES = ['return_1', 'return_3', 'return_10', 'ema_gap', 'long_trend', 'rsi_scaled', 'macd_scaled', 'atr_ratio', 'adx_scaled', 'bb_position', 'vwap_gap', 'obv_change', 'stoch_rsi', 'volume_ratio', 'momentum', 'structure_score', 'bos', 'choch', 'false_breakout', 'consolidation', 'mtf_trend']


def enrich(frame, step=60):
    d = structure(indicators(frame.reset_index(drop=True)))
    for period in [1, 3, 10]:
        d[f'return_{period}'] = d.close.pct_change(period)
    d['ema_gap'] = (d.ema_9 - d.ema_20) / d.close
    d['long_trend'] = (d.ema_50 - d.ema_200) / d.close
    d['rsi_scaled'], d['macd_scaled'], d['adx_scaled'] = d.rsi / 100, d.macd_hist / d.close, d.adx / 100
    d['bb_position'] = (d.close - d.bb_lower) / (d.bb_upper - d.bb_lower).replace(0, np.nan)
    d['vwap_gap'] = d.close / d.vwap - 1
    d['obv_change'] = d.obv.diff(5) / d.volume.rolling(5).sum().replace(0, np.nan)
    # Four-bar higher timeframe. Release only groups containing all four completed bars.
    groups = (d.time // (step * 4) + 1) * (step * 4)
    higher = d.groupby(groups).agg(close=('close', 'last'), count=('close', 'size'))
    higher = higher[higher['count'] == 4].copy()
    higher['mtf_trend'] = (higher.close.ewm(span=9, adjust=False, min_periods=9).mean() / higher.close.ewm(span=20, adjust=False, min_periods=20).mean() - 1)
    higher.index.name = 'available_at'
    if len(higher):
        merged = pd.merge_asof(pd.DataFrame({'available_at': d.time + step}), higher[['mtf_trend']].reset_index(), on='available_at', direction='backward')
        d['mtf_trend'] = merged.mtf_trend.to_numpy()
    else:
        d['mtf_trend'] = np.nan
    return d.replace([np.inf, -np.inf], np.nan)


def dataset(frame, horizon=5, threshold=.004, step=60):
    d = enrich(frame, step)
    future = d.close.shift(-horizon) / d.close - 1
    d['target'] = np.select([future < -threshold, future > threshold], [0, 2], default=1)
    # Unobservable labels must be excluded, not silently assigned NEUTRAL.
    d.loc[future.isna(), 'target'] = np.nan
    return d.dropna(subset=FEATURES + ['target']).reset_index(drop=True)


def purged_partitions(n, horizon):
    a, b, c = int(n * .55), int(n * .70), int(n * .85)
    return {'train': (0, a - horizon), 'tune': (a, b - horizon), 'calibrate': (b, c - horizon), 'test': (c, n)}
