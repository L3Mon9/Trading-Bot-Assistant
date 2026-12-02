import copy
import threading
import time
from datetime import datetime, timezone
from app.database.store import StateRecord, Position, Trade, Snapshot
from app.risk_management.risk import RiskEngine


class PaperEngine:
    def __init__(self, store, risk):
        self.store, self.risk = store, risk
        self.lock = threading.RLock()
        self.account = store.get(StateRecord, 'paper_account', {
            'cash': risk.initial_capital, 'initial_capital': risk.initial_capital, 'peak_equity': risk.initial_capital,
            'day_start_equity': risk.initial_capital, 'day': '', 'consecutive_losses': 0, 'last_trade_at': 0,
            'realized_pnl': 0, 'emergency': False, 'max_observed_drawdown': 0})
        self.positions = {p['symbol']: p for p in store.all(Position) if p.get('status') == 'open'}
        self.marks = {s: p['entry_price'] for s, p in self.positions.items()}
        self.persist()

    def persist(self, extra=None):
        self.store.put_many([(StateRecord, 'paper_account', self.account)] + (extra or []))

    def equity(self):
        return self.account['cash'] + sum(p['quantity'] * self.marks.get(s, p['entry_price']) for s, p in self.positions.items())

    def mark(self, symbol, price, now=None):
        with self.lock:
            self.marks[symbol] = price
            now = now or time.time()
            day = datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m-%d')
            equity = self.equity()
            if day != self.account['day']:
                self.account['day'], self.account['day_start_equity'] = day, equity
            self.account['peak_equity'] = max(equity, self.account['peak_equity'])
            self.account['max_observed_drawdown'] = max(self.account.get('max_observed_drawdown', 0), 1 - equity / self.account['peak_equity'])
            self.persist()

    def buy(self, symbol, book, atr, filters, order_id, now=None):
        with self.lock:
            now = now or time.time()
            if self.store.get(Trade, order_id):
                return {'executed': False, 'reason': 'Duplicate order prevented'}
            if symbol in self.positions:
                return {'executed': False, 'reason': 'Position already open'}
            self.mark(symbol, book['bid'], now)
            price = book['ask'] * (1 + self.risk.slippage)
            equity = self.equity()
            exposure = equity - self.account['cash']
            approval = RiskEngine(self.risk).approve(self.account, self.positions, equity, exposure, price, atr, book, filters, now)
            if not approval['approved']:
                return {'executed': False, 'reason': '; '.join(approval['reasons'])}
            quantity = approval['quantity']
            fee = price * quantity * self.risk.fee
            cost = price * quantity + fee
            position = {'symbol': symbol, 'quantity': quantity, 'entry_price': price, 'cost': cost, 'entry_fee': fee,
                        'stop': approval['stop'], 'target': approval['target'], 'high_water': price, 'atr': atr,
                        'entry_time': now, 'order_id': order_id, 'status': 'open'}
            old = copy.deepcopy(self.account)
            self.account['cash'] -= cost
            self.account['last_trade_at'] = now
            self.positions[symbol] = position
            trade = {'order_id': order_id, 'symbol': symbol, 'side': 'BUY', 'price': price, 'quantity': quantity,
                     'fee': fee, 'slippage_cost': (price - book['ask']) * quantity, 'timestamp': now, 'mode': 'paper', 'pnl': None}
            try:
                self.persist([(Position, symbol, position), (Trade, order_id, trade)])
            except Exception:
                self.account = old
                del self.positions[symbol]
                raise
            return {'executed': True, 'trade': trade}

    def sell(self, symbol, book, order_id, reason='signal', now=None):
        with self.lock:
            now = now or time.time()
            if self.store.get(Trade, order_id):
                return {'executed': False, 'reason': 'Duplicate order prevented'}
            if symbol not in self.positions:
                return {'executed': False, 'reason': 'No spot position to sell'}
            if now - book['timestamp'] > 10 or book['bid'] <= 0:
                return {'executed': False, 'reason': 'Fresh executable quote unavailable; exit pending'}
            p = self.positions[symbol]
            price = book['bid'] * (1 - self.risk.slippage)
            gross = p['quantity'] * price
            fee = gross * self.risk.fee
            pnl = gross - fee - p['cost']
            old = copy.deepcopy(self.account)
            self.account['cash'] += gross - fee
            self.account['realized_pnl'] += pnl
            self.account['consecutive_losses'] = self.account['consecutive_losses'] + 1 if pnl < 0 else 0
            self.account['last_trade_at'] = now
            trade = {'order_id': order_id, 'symbol': symbol, 'side': 'SELL', 'price': price, 'quantity': p['quantity'], 'fee': fee,
                     'slippage_cost': (book['bid'] - price) * p['quantity'], 'timestamp': now, 'mode': 'paper', 'pnl': pnl, 'reason': reason}
            try:
                self.persist([(Position, symbol, {**p, 'status': 'closed'}), (Trade, order_id, trade)])
            except Exception:
                self.account = old
                raise
            del self.positions[symbol]
            return {'executed': True, 'trade': trade}

    def protect(self, symbol, book, now=None):
        with self.lock:
            now = now or time.time()
            if now - book['timestamp'] > 10:
                return None
            self.mark(symbol, book['bid'], now)
            p = self.positions.get(symbol)
            if not p:
                return None
            equity = self.equity()
            reason = ('emergency' if self.account['emergency'] else 'drawdown_limit' if equity <= self.account['peak_equity'] * (1 - self.risk.max_drawdown)
                      else 'daily_loss_limit' if equity <= self.account['day_start_equity'] * (1 - self.risk.max_daily_loss)
                      else 'stop' if book['bid'] <= p['stop'] else 'take_profit' if book['bid'] >= p['target'] else None)
            if reason:
                # A gap fills at the current executable quote; stop prices are not guaranteed.
                return self.sell(symbol, book, f"exit:{p['order_id']}:{reason}", reason, now)
            p['high_water'] = max(p['high_water'], book['bid'])
            p['stop'] = max(p['stop'], p['high_water'] - p['atr'] * self.risk.trailing_atr)
            self.persist([(Position, symbol, p)])
            return None

    def emergency(self):
        with self.lock:
            self.account['emergency'] = True
            self.persist()

    def summary(self):
        with self.lock:
            equity = self.equity()
            trades = self.store.all(Trade, 100000)
            closed = [t for t in trades if t['side'] == 'SELL']
            return {'mode': 'paper', 'cash': self.account['cash'], 'equity': equity, 'initial_capital': self.account['initial_capital'],
                    'daily_pnl': equity - self.account['day_start_equity'], 'net_profit': equity - self.account['initial_capital'],
                    'realized_pnl': self.account['realized_pnl'], 'unrealized_pnl': equity - self.account['cash'] - sum(p['cost'] for p in self.positions.values()),
                    'drawdown': 1 - equity / self.account['peak_equity'], 'max_drawdown': max(self.account.get('max_observed_drawdown', 0), 1 - equity / self.account['peak_equity']), 'win_rate': sum(t['pnl'] > 0 for t in closed) / len(closed) if closed else None,
                    'emergency': self.account['emergency'], 'positions': [{**p, 'mark': self.marks[s], 'unrealized_pnl': self.marks[s] * p['quantity'] - p['cost']} for s, p in self.positions.items()],
                    'valuation': 'Last observed public bid; entry price used until first quote after restart', 'trades': len(closed)}
