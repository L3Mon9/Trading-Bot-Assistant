import math
from decimal import Decimal, ROUND_DOWN
from app.core.config import RiskSettings


class RiskEngine:
    def __init__(self, settings=None):
        self.settings = settings or RiskSettings()

    def approve(self, account, positions, equity, exposure, price, atr, book, filters, now):
        s = self.settings
        reasons = []
        if account.get('emergency'):
            reasons.append('Emergency kill switch latched')
        if equity <= 0 or not math.isfinite(equity):
            reasons.append('Invalid equity')
        if equity <= account['day_start_equity'] * (1 - s.max_daily_loss):
            reasons.append('Maximum daily loss reached')
        if equity <= account['peak_equity'] * (1 - s.max_drawdown):
            reasons.append('Maximum portfolio drawdown reached')
        if account['consecutive_losses'] >= s.max_consecutive_losses:
            reasons.append('Consecutive loss protection; review and restart the session explicitly')
        if len(positions) >= s.max_positions:
            reasons.append('Maximum open positions reached')
        if now - account.get('last_trade_at', 0) < s.cooldown_seconds:
            reasons.append('Trade cooldown active')
        if now - book.get('timestamp', 0) > 10 or book.get('timestamp', 0) > now + 2:
            reasons.append('Order book is stale')
        if book.get('spread', 1) > s.max_spread:
            reasons.append('Spread limit exceeded')
        if not all(math.isfinite(x) and x > 0 for x in [price, atr]):
            reasons.append('Invalid price or ATR')
        if exposure >= equity * s.max_exposure:
            reasons.append('Maximum portfolio exposure reached')
        if reasons:
            return {'approved': False, 'reasons': reasons, 'quantity': 0}
        distance = max(atr * s.atr_multiple, price * .002)
        # Budget includes round-trip fees, spread/slippage; gap risk can still exceed it.
        unit_risk = distance + price * (2 * s.fee + 2 * s.slippage + book['spread'])
        qty = min(equity * s.risk_per_trade / unit_risk, account['cash'] / (price * (1 + s.fee)), (equity * s.max_exposure - exposure) / price, filters['max_qty'], filters.get('max_notional', 1e15) / price)
        step = Decimal(str(filters['step']))
        qty = float((Decimal(str(qty)) / step).to_integral_value(rounding=ROUND_DOWN) * step)
        if qty < filters['min_qty'] or qty * price < max(s.minimum_notional, filters['min_notional']):
            return {'approved': False, 'reasons': ['Quantity below exchange minimum'], 'quantity': 0}
        return {'approved': True, 'reasons': [], 'quantity': qty, 'stop': price - distance, 'target': price + distance * s.reward_risk, 'reward_risk': s.reward_risk}
