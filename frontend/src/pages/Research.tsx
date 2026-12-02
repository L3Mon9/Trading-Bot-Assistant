import {useEffect, useState} from 'react'
import {Download, FlaskConical, Upload, Play} from 'lucide-react'
import {api, importCsv} from '../services/api'
import {Panel, EquityChart, MetricsGrid, Empty, number, percent, title, date} from '../components/Common'
import type {Backtest, Comparison, Job} from '../types'

export default function Research({symbol, interval, notify, refresh}: {symbol: string; interval: string; notify: (s: string, error?: boolean) => void; refresh: () => void}) {
  const [form, setForm] = useState({strategy: 'ema', start: new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 16), end: new Date().toISOString().slice(0, 16), initial_capital: 1000, fee: .001, slippage: .0005, spread: .0002, delay: 1})
  const [job, setJob] = useState<Job | null>(null), [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Backtest | null>(null), [comparison, setComparison] = useState<Comparison | null>(null)
  useEffect(() => {
    setResult(null); setComparison(null)
    let active = true
    api<((Backtest | Comparison) & {symbol: string; interval: string})[]>('/backtests').then(rows => {
      const previous = rows.find(r => r.symbol === symbol && r.interval === interval)
      if (!active || !previous) return
      if ('strategies' in previous) { setComparison(previous); setResult(previous.strategies.hybrid) }
      else setResult(previous)
    }).catch(e => notify(e.message, true))
    return () => { active = false }
  }, [symbol, interval])
  const payload = () => ({...form, symbol, interval, start: Math.floor(Date.parse(form.start + 'Z') / 1000), end: Math.floor(Date.parse(form.end + 'Z') / 1000)})
  async function run(compare = false) {
    setBusy(true); setResult(null); setComparison(null)
    try {
      let current = await api<Job>(`/backtests/${compare ? 'compare' : 'run'}`, 'POST', payload()); setJob(current)
      while (current.status === 'running' || current.status === 'queued') {
        await new Promise(resolve => setTimeout(resolve, 1200))
        current = await api<Job>(`/jobs/${current.id}`); setJob(current)
      }
      if (current.status === 'failed') throw new Error(current.error)
      if (compare) { const data = current.result as Comparison; setComparison(data); setResult(data.strategies.hybrid) }
      else setResult(current.result as Backtest)
      notify('Historical simulation completed')
    } catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  async function download() {
    setBusy(true)
    try { const data = await api<{stored_candles: number}>('/market/download', 'POST', payload()); notify(`Stored ${data.stored_candles.toLocaleString()} historical candles`); refresh() }
    catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  function exportCsv() {
    if (!result) return
    const rows = [['time', 'equity', 'drawdown'], ...result.equity_curve.map(r => [r.time, r.equity, r.drawdown])]
    const summary = [['metric', 'value'], ...Object.entries(result.metrics)]
    const trades = result.trades.length ? [Object.keys(result.trades[0]), ...result.trades.map(t => Object.values(t))] : []
    for (const [name, data] of [['equity', rows], ['metrics', summary], ['trades', trades]] as const) {
      const csv = data.map(row => row.map(v => `"${String(v ?? '').replaceAll('"', '""')}"`).join(',')).join('\r\n')
      const url = URL.createObjectURL(new Blob([csv], {type: 'text/csv'})); const link = document.createElement('a'); link.href = url; link.download = `${symbol}-${interval}-${name}.csv`; link.click(); URL.revokeObjectURL(url)
    }
  }
  return <><div className="page-intro"><div><span className="eyebrow">REPRODUCIBLE EXPERIMENTS</span><h1>Strategy research</h1><p>Test the edge. Account for the friction.</p></div><FlaskConical size={32}/></div>
    <Panel title="Experiment setup" aside={<span className="badge">HISTORICAL SIMULATION</span>}><div className="form-grid">
      <label>Strategy<select value={form.strategy} onChange={e => setForm({...form, strategy: e.target.value})}>{['ema', 'rsi', 'technical', 'hybrid', 'ml', 'buy_hold'].map(s => <option key={s} value={s}>{title(s)}</option>)}</select></label>
      <label>Start · UTC<input type="datetime-local" value={form.start} onChange={e => setForm({...form, start: e.target.value})}/></label>
      <label>End · UTC<input type="datetime-local" value={form.end} onChange={e => setForm({...form, end: e.target.value})}/></label>
      {(['initial_capital', 'fee', 'slippage', 'spread', 'delay'] as const).map(key => <label key={key}>{title(key)}{['fee', 'slippage', 'spread'].includes(key) ? ' · fraction' : ''}<input type="number" step={key === 'delay' ? 1 : .0001} min={key === 'delay' ? 1 : 0} value={form[key]} onChange={e => setForm({...form, [key]: Number(e.target.value)})}/></label>)}
    </div><div className="form-actions"><button onClick={download} disabled={busy}><Download size={16}/>Download date range</button><label className="button"><Upload size={16}/>Import CSV<input type="file" accept=".csv" hidden disabled={busy} onChange={async e => { const file = e.target.files?.[0]; if (!file) return; setBusy(true); try { const r = await importCsv(file, symbol, interval); notify(`Imported ${r.stored_candles} candles · unverified CSV`); refresh() } catch (error) { notify((error as Error).message, true) } finally { setBusy(false); e.target.value = '' } }}/></label><div className="spacer"/><button disabled={busy} onClick={() => run(true)}>Compare + ablate</button><button className="primary" disabled={busy} onClick={() => run()}><Play size={15}/>{busy ? 'Working…' : 'Run backtest'}</button></div><p className="fineprint">Selected market: {symbol} · {interval}. Download/import first. CSV columns: time (UNIX seconds or ISO), open, high, low, close, volume. Costs use fractions: 0.001 = 0.1%. Models need at least 600 usable labeled rows. Hybrid comparisons use only dates after model calibration.</p></Panel>
    {job && <div className={`notice ${job.status === 'failed' ? 'error' : ''}`}>Research job · {job.status}{job.error ? ` · ${job.error}` : ''}</div>}
    {!result ? <Panel title="Evaluation results"><Empty>Run an experiment to see measured results. No simulated performance is shown before evaluation.</Empty></Panel> : <>
      <Panel title="Measured performance" aside={<button onClick={exportCsv}><Download size={15}/>Export CSV</button>}><MetricsGrid metrics={result.metrics}/><p className="fineprint">{result.source} · {date(result.evaluated_from)} – {date(result.evaluated_to)} · {result.dataset_rows} candles. Sharpe/Sortino annualized over 365 days.</p></Panel>
      <div className="two-columns"><Panel title="Equity curve · USDT"><EquityChart data={result.equity_curve}/></Panel><Panel title="Drawdown"><EquityChart data={result.equity_curve} drawdown/></Panel></div>
      <Panel title="Execution assumptions"><p className="body-copy">Signals fill at the next open or a configured later open. Fees, half-spread and slippage apply to both sides. If a candle touches stop and target, the stop executes first. Gap stops use the worse opening price. Every open position is liquidated with costs at the end of the sample.</p></Panel>
    </>}
    {comparison && <>{([['Strategy comparison', comparison.strategies && Object.fromEntries(Object.entries(comparison.strategies).map(([k, v]) => [k, v.metrics]))], ['Component ablations', comparison.ablations], ['Cost and delay stress tests', comparison.stress], ['Contiguous market-regime segments', comparison.regime_segments]] as const).map(([heading, metrics]) => <Panel title={heading} key={heading}><div className="table-wrap"><table><thead><tr><th>Experiment</th><th>Net P&amp;L</th><th>Return</th><th>Drawdown</th><th>Trades</th><th>Profit factor</th></tr></thead><tbody>{Object.entries(metrics).map(([key, m]) => <tr key={key}><td>{title(key)}</td><td>{number(m.net_profit)}</td><td>{percent(m.roi)}</td><td>{percent(m.max_drawdown)}</td><td>{number(m.total_trades, 0)}</td><td>{number(m.profit_factor)}</td></tr>)}</tbody></table>{!Object.keys(metrics).length && <Empty>No eligible regime segments of at least 20 consecutive candles.</Empty>}</div></Panel>)}</>}
  </>
}
