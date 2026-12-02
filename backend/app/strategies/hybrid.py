import math
import numpy as np
from app.core.config import StrategySettings, RiskSettings


def regime(row):
    if row.atr_ratio > .04:
        return 'HIGH_VOLATILITY'
    if row.atr_ratio < .002:
        return 'LOW_VOLATILITY'
    if row.adx < 18:
        return 'SIDEWAYS'
    direction = 'BULLISH' if row.ema_20 > row.ema_50 else 'BEARISH'
    return ('STRONG_' if row.adx >= 25 else 'WEAK_') + direction


def decision(row, probabilities=None, strategy=None, risk=None, holding=False, reliable=True, model_version=None, horizon=5, degraded=False):
    strategy, risk = strategy or StrategySettings(), risk or RiskSettings()
    probs = dict(zip(['DOWN', 'NEUTRAL', 'UP'], map(float, probabilities))) if probabilities is not None else None
    tech = float((np.sign(row.ema_9 - row.ema_20) + np.sign(row.macd_hist) + (row.rsi - 50) / 50) / 3)
    mtf = float(np.tanh(row.mtf_trend * 100)) if np.isfinite(row.mtf_trend) else 0.
    volume = float(np.sign(row.return_1) * min(row.volume_ratio / 2, 1)) if np.isfinite(row.volume_ratio) else 0.
    scores = {'ml': float(probs['UP'] - probs['DOWN']) if probs else 0., 'technical': tech,
              'structure': float(row.structure_score), 'volume': volume, 'multi_timeframe': mtf}
    weights = strategy.model_dump()
    score = sum(scores[k] * weights[k] for k in scores)
    market_regime = regime(row)
    reasons = []
    if not reliable:
        reasons.append('Market data is stale, incomplete, or disconnected')
    if probabilities is None and strategy.ml > 0:
        reasons.append('No calibrated model available for this symbol and timeframe')
    if degraded:
        reasons.append('Forward model performance or feature drift triggered degradation protection')
    if not np.isfinite(row.mtf_trend) and strategy.multi_timeframe > 0:
        reasons.append('Higher-timeframe confirmation unavailable')
    if row.atr_ratio > strategy.max_atr_ratio:
        reasons.append('Volatility exceeds configured limit')
    if row.volume_ratio < strategy.min_volume_ratio:
        reasons.append('Insufficient volume')
    if probs and max(probs['UP'], probs['DOWN']) < strategy.min_probability:
        reasons.append('Calibrated directional probability below entry threshold')
    active = [v for k, v in scores.items() if weights[k] > 0 and abs(v) > .25]
    if active and min(active) < -.5 and max(active) > .5:
        reasons.append('Significant conflict between signal components')
    costs = 2 * (risk.fee + risk.slippage) + risk.max_spread
    opportunity = float(row.atr_ratio * math.sqrt(horizon) * abs(score))
    if opportunity <= costs:
        reasons.append('ATR-based opportunity proxy does not cover conservative round-trip costs')
    if reasons:
        signal = 'WAIT'
    else:
        # Sideways regimes demand stronger directional agreement.
        threshold = strategy.min_score * (1.5 if market_regime in ['SIDEWAYS', 'LOW_VOLATILITY'] else 1)
        signal = 'STRONG BUY' if score >= .65 else 'BUY' if score >= threshold else 'STRONG SELL' if score <= -.65 else 'SELL' if score <= -threshold else 'HOLD'
        if signal in ['SELL', 'STRONG SELL'] and not holding:
            signal = 'WAIT'
            reasons.append('Spot-only mode: no position available to sell')
    explanation = '; '.join(reasons) if reasons else f'{signal}: weighted directional score {score:.3f}; regime {market_regime}; costs passed. Score is not a probability.'
    return {'signal': signal, 'directional_score': float(score), 'probabilities': probs, 'components': scores, 'regime': market_regime,
            'trend': 'BULLISH' if row.ema_20 > row.ema_50 else 'BEARISH', 'trend_strength': float(row.adx),
            'volume_ratio': float(row.volume_ratio) if np.isfinite(row.volume_ratio) else None, 'volatility': float(row.atr_ratio), 'explanation': explanation,
            'risk_status': 'BLOCKED' if reasons else 'PENDING_ACCOUNT_CHECK', 'opportunity_proxy': opportunity,
            'prediction_horizon': horizon, 'model_version': model_version, 'candle_time': int(row.time),
            'support': float(row.support) if np.isfinite(row.support) else None, 'resistance': float(row.resistance) if np.isfinite(row.resistance) else None}
