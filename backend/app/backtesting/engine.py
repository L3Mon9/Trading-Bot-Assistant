"""Spot-only next-open simulation. Worst-case stop first if both barriers touch."""
from dataclasses import dataclass
import math
import numpy as np
import pandas as pd
from app.core.config import RiskSettings, INTERVALS


@dataclass
class Costs:
    fee: float = .001
    slippage: float = .0005
    spread: float = .0002
    delay: int = 1


def metrics(trades, curve, initial, interval='1m'):
    pnl = np.array([t['pnl'] for t in trades], dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    equity = np.array([initial] + [p['equity'] for p in curve], dtype=float)
    returns = np.diff(equity) / equity[:-1]
    drawdown = equity / np.maximum.accumulate(equity) - 1
    annual = 365 * 86400 / INTERVALS[interval]
    sd = float(returns.std()) if len(returns) > 1 else 0
    downside = float(np.sqrt(np.mean(np.minimum(returns, 0) ** 2))) if len(returns) else 0
    mean = float(returns.mean()) if len(returns) else 0
    streak = longest = 0
    for value in pnl:
        streak = streak + 1 if value < 0 else 0
        longest = max(streak, longest)
    gp, gl = float(wins.sum()), float(-losses.sum())
    return {'total_trades': len(trades), 'winning_trades': len(wins), 'losing_trades': len(losses), 'win_rate': len(wins) / len(pnl) if len(pnl) else None,
            'gross_profit': gp, 'gross_loss': gl, 'net_profit': float(equity[-1] - initial), 'roi': float(equity[-1] / initial - 1),
            'profit_factor': gp / gl if gl else None, 'max_drawdown': float(-drawdown.min()),
            'sharpe': mean / sd * math.sqrt(annual) if sd else None, 'sortino': mean / downside * math.sqrt(annual) if downside else None,
            'average_win': float(wins.mean()) if len(wins) else None, 'average_loss': float(losses.mean()) if len(losses) else None,
            'expectancy': float(pnl.mean()) if len(pnl) else None, 'total_fees': sum(t['fees'] for t in trades),
            'total_slippage': sum(t['slippage_cost'] for t in trades), 'longest_losing_streak': longest}


def simulate(frame, signals, risk=None, costs=None, interval='1m', warmup=220):
    risk, costs = risk or RiskSettings(), costs or Costs()
    if costs.delay < 1 or min(costs.fee, costs.slippage, costs.spread) < 0:
        raise ValueError('Execution delay must be at least one candle; costs cannot be negative')
    if len(frame) <= warmup + costs.delay or len(signals) != len(frame):
        raise ValueError('Insufficient candles or signal length mismatch')
    cash, peak, position = risk.initial_capital, risk.initial_capital, None
    trades, curve, pending = [], [], {}
    last_exit, losses, day, day_start = -1e20, 0, None, cash
    halted = False

    def close(base, row, reason):
        nonlocal cash, position, losses, last_exit
        fill = base * (1 - costs.slippage - costs.spread / 2)
        value = position['quantity'] * fill
        exit_fee = value * costs.fee
        pnl = value - exit_fee - position['cost']
        cash += value - exit_fee
        trades.append({**position, 'exit_time': int(row.time), 'exit_price': fill, 'pnl': pnl, 'reason': reason,
                       'fees': position['entry_fee'] + exit_fee,
                       'slippage_cost': position['entry_slippage'] + position['quantity'] * base * costs.slippage})
        losses = losses + 1 if pnl < 0 else 0
        last_exit = row.time
        position = None

    for i in range(warmup, len(frame)):
        row = frame.iloc[i]
        today = int(row.time) // 86400
        equity_open = cash + (position['quantity'] * row.open if position else 0)
        if today != day:
            day, day_start = today, equity_open
        peak = max(peak, equity_open)
        daily_block = equity_open <= day_start * (1 - risk.max_daily_loss)
        if equity_open <= peak * (1 - risk.max_drawdown) or losses >= risk.max_consecutive_losses:
            halted = True
        signal = pending.pop(i, 'HOLD')
        if position and signal in ('SELL', 'STRONG SELL'):
            close(row.open, row, 'signal')
        if signal in ('BUY', 'STRONG BUY') and not position and not halted and not daily_block and row.time - last_exit >= risk.cooldown_seconds:
            # Stop distance is derived from information known at signal time.
            signal_row = frame.iloc[i - costs.delay]
            distance = max(float(signal_row.get('atr', signal_row.close * .01)) * risk.atr_multiple, row.open * .002)
            fill = row.open * (1 + costs.slippage + costs.spread / 2)
            loss_per_unit = distance + fill * (2 * costs.fee + 2 * costs.slippage + costs.spread)
            qty = min(equity_open * risk.risk_per_trade / loss_per_unit, cash / (fill * (1 + costs.fee)), equity_open * risk.max_exposure / fill)
            if qty * fill >= risk.minimum_notional and costs.spread <= risk.max_spread:
                fee = qty * fill * costs.fee
                cost = qty * fill + fee
                position = {'entry_time': int(row.time), 'entry_price': fill, 'quantity': qty, 'stop': fill - distance,
                            'target': fill + distance * risk.reward_risk, 'cost': cost, 'entry_fee': fee,
                            'entry_slippage': qty * row.open * costs.slippage}
                cash -= cost
        if position:
            if row.low <= position['stop']:
                close(min(row.open, position['stop']), row, 'stop')
            elif row.high >= position['target']:
                close(position['target'], row, 'take_profit')
        equity = cash + (position['quantity'] * row.close if position else 0)
        peak = max(peak, equity)
        curve.append({'time': int(row.time), 'equity': equity, 'drawdown': 1 - equity / peak})
        if position:
            # Trailing stop updates after this bar; cannot retroactively stop on its low.
            position['stop'] = max(position['stop'], row.close - float(row.get('atr', row.close * .01)) * risk.trailing_atr)
        due = i + costs.delay
        if due < len(frame):
            pending[due] = signals[i]
    if position:
        close(frame.iloc[-1].close, frame.iloc[-1], 'end_of_sample')
        curve[-1]['equity'] = cash
        curve[-1]['drawdown'] = 1 - cash / max(peak, cash)
    return {'metrics': metrics(trades, curve, risk.initial_capital, interval), 'equity_curve': curve, 'trades': trades,
            'assumptions': {'execution': 'next open, or configured later open', 'ambiguous_bar': 'stop first', 'stop_gaps': 'worse of open and stop, plus costs', 'annualization': '365 days, zero risk-free rate', 'costs': vars(costs), 'mode': 'historical simulation'}}


def baseline_signals(frame, name, probabilities=None):
    if name == 'buy_hold':
        return ['BUY'] * len(frame)
    if name == 'ema':
        return np.where(frame.ema_9 > frame.ema_20, 'BUY', 'SELL').tolist()
    if name == 'rsi':
        return np.select([frame.rsi < 30, frame.rsi > 70], ['BUY', 'SELL'], default='HOLD').tolist()
    if name == 'technical':
        score = (np.sign(frame.ema_20 - frame.ema_50) + np.sign(frame.macd_hist) + (frame.rsi - 50) / 50) / 3
        return np.select([score > .3, score < -.3], ['BUY', 'SELL'], default='HOLD').tolist()
    if name == 'ml':
        if probabilities is None:
            raise ValueError('ML baseline requires out-of-sample model probabilities')
        return ['BUY' if p[2] > .5 else 'SELL' if p[0] > .5 else 'HOLD' for p in probabilities]
    raise ValueError('Unknown strategy')


def buy_and_hold(frame, risk, costs, interval, warmup=220):
    """Fully invested passive benchmark, no active risk exits, same evaluation window."""
    if len(frame) <= warmup + costs.delay:
        raise ValueError('Insufficient candles')
    first, last = frame.iloc[warmup + costs.delay], frame.iloc[-1]
    entry = first.open * (1 + costs.slippage + costs.spread / 2)
    qty = risk.initial_capital / (entry * (1 + costs.fee))
    exit_price = last.close * (1 - costs.slippage - costs.spread / 2)
    final = qty * exit_price * (1 - costs.fee)
    trade = {'entry_time': int(first.time), 'exit_time': int(last.time), 'entry_price': entry, 'exit_price': exit_price, 'quantity': qty,
             'pnl': final - risk.initial_capital, 'fees': qty * (entry + exit_price) * costs.fee,
             'slippage_cost': qty * (first.open + last.close) * costs.slippage, 'reason': 'end_of_sample'}
    peak = risk.initial_capital
    curve = [{'time': int(row.time), 'equity': risk.initial_capital, 'drawdown': 0} for row in frame.iloc[warmup:warmup + costs.delay].itertuples()]
    for row in frame.iloc[warmup + costs.delay:].itertuples():
        equity = qty * row.close
        peak = max(peak, equity)
        curve.append({'time': int(row.time), 'equity': equity, 'drawdown': 1 - equity / peak})
    curve[-1].update(equity=final, drawdown=1 - final / max(peak, final))
    return {'metrics': metrics([trade], curve, risk.initial_capital, interval), 'equity_curve': curve, 'trades': [trade], 'assumptions': {'mode': 'passive fully invested historical benchmark', 'costs': vars(costs)}}
