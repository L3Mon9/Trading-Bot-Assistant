import type {ReactNode} from 'react'
import {LineChart, Line, AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid} from 'recharts'
import type {Equity, Metrics, Trade} from '../types'

export const number = (value: number | null | undefined, digits = 2) => value == null || !Number.isFinite(value) ? '—' : value.toLocaleString(undefined, {minimumFractionDigits: digits, maximumFractionDigits: digits})
export const percent = (value: number | null | undefined) => value == null ? '—' : `${number(value * 100)}%`
export const date = (value?: number | null) => value ? new Date(value * 1000).toLocaleString() : '—'
export const title = (value: string) => value.replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase())
export function Panel({title: heading, aside, children, className = ''}: {title: string; aside?: ReactNode; children: ReactNode; className?: string}) {
  return <section className={`panel ${className}`}><header className="panel-head"><h2>{heading}</h2>{aside}</header>{children}</section>
}
export function Empty({children}: {children: ReactNode}) { return <div className="empty">{children}</div> }
export function EquityChart({data, drawdown = false}: {data: Equity[]; drawdown?: boolean}) {
  if (!data.length) return <Empty>No evaluated equity history yet.</Empty>
  const rows = data.map(d => ({...d, label: new Date(d.time * 1000).toLocaleString(), drawdown: d.drawdown * -100}))
  return <div className="equity-chart"><ResponsiveContainer width="100%" height="100%">{drawdown ? <AreaChart data={rows}><CartesianGrid stroke="#202c37" vertical={false}/><XAxis dataKey="label" hide/><YAxis stroke="#7c8c9e" width={50} tickFormatter={v => `${v}%`} fontSize={12}/><Tooltip contentStyle={{background: '#16212b', border: '1px solid #2b3d4d'}}/><Area dataKey="drawdown" stroke="#ef7180" fill="#ef718022" isAnimationActive={false}/></AreaChart> : <LineChart data={rows}><CartesianGrid stroke="#202c37" vertical={false}/><XAxis dataKey="label" hide/><YAxis domain={['auto', 'auto']} stroke="#7c8c9e" width={66} tickFormatter={v => number(v, 0)} fontSize={12}/><Tooltip contentStyle={{background: '#16212b', border: '1px solid #2b3d4d'}}/><Line dataKey="equity" stroke="#31d5ac" dot={false} strokeWidth={2} isAnimationActive={false}/></LineChart>}</ResponsiveContainer></div>
}
export function MetricsGrid({metrics}: {metrics: Metrics}) {
  const ratios = ['win_rate', 'roi', 'max_drawdown']
  return <div className="metrics-grid">{Object.entries(metrics).map(([k, v]) => <div key={k}><span>{title(k)}</span><strong>{ratios.includes(k) ? percent(v) : number(v, ['total_trades', 'winning_trades', 'losing_trades', 'longest_losing_streak'].includes(k) ? 0 : 2)}</strong></div>)}</div>
}
export function TradeTable({trades}: {trades: Trade[]}) {
  if (!trades.length) return <Empty>No simulated executions yet. Trades will appear after the bot finds an eligible signal.</Empty>
  return <div className="table-wrap"><table><thead><tr><th>Time</th><th>Market</th><th>Side</th><th>Price</th><th>Quantity</th><th>Fee</th><th>Realized P&amp;L</th></tr></thead><tbody>{trades.slice(0, 100).map(t => <tr key={t.order_id}><td>{date(t.timestamp)}</td><td>{t.symbol}</td><td><span className={`badge ${t.side === 'BUY' ? 'green' : 'red'}`}>{t.side}</span></td><td>{number(t.price)}</td><td>{number(t.quantity, 6)}</td><td>{number(t.fee, 4)}</td><td className={(t.pnl || 0) < 0 ? 'negative' : 'positive'}>{t.pnl == null ? '—' : number(t.pnl)}</td></tr>)}</tbody></table></div>
}
