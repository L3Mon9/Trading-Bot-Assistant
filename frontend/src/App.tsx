import {useCallback, useEffect, useRef, useState} from 'react'
import {Activity, ArrowDownRight, ArrowUpRight, BrainCircuit, ChartCandlestick, ChevronRight, CircleHelp, FlaskConical, History, LayoutDashboard, OctagonX, Play, Radio, RefreshCw, Settings2, ShieldCheck, Square, Wallet, Zap} from 'lucide-react'
import {api} from './services/api'
import {useFeed} from './hooks/useFeed'
import {Panel, Empty, TradeTable, EquityChart, number, percent, title, date} from './components/Common'
import MarketChart from './components/MarketChart'
import Research from './pages/Research'
import Models from './pages/Models'
import Settings from './pages/Settings'
import type {Account, Analysis, Candle, Equity, Status, Trade} from './types'

const SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT']
const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d']
const nav = [{id: 'overview', label: 'Overview', icon: LayoutDashboard}, {id: 'research', label: 'Strategy research', icon: FlaskConical}, {id: 'models', label: 'Machine learning', icon: BrainCircuit}, {id: 'history', label: 'Trading history', icon: History}, {id: 'settings', label: 'Risk & settings', icon: ShieldCheck}]

export default function App() {
  const [page, setPage] = useState('overview'), [symbol, setSymbol] = useState('BTCUSDT'), [interval, setIntervalValue] = useState('1m')
  const [status, setStatus] = useState<Status | null>(null), [account, setAccount] = useState<Account | null>(null), [analysisHistory, setAnalysis] = useState<Analysis | null>(null)
  const [historyCandles, setCandles] = useState<Candle[]>([]), [trades, setTrades] = useState<Trade[]>([]), [equity, setEquity] = useState<Equity[]>([])
  const [historyKey, setHistoryKey] = useState('')
  const [prices, setPrices] = useState<Record<string, Analysis>>({}), [source, setSource] = useState('unavailable'), [stale, setStale] = useState(true)
  const [notice, setNotice] = useState<{text: string; error?: boolean} | null>(null), [connectionError, setConnectionError] = useState(''), [busy, setBusy] = useState(false), [revision, setRevision] = useState(0)
  const selectionRef = useRef(''), requestRef = useRef<AbortController | null>(null), requestSequence = useRef(0)
  selectionRef.current = `${symbol}:${interval}:${revision}`
  // A market change must never relabel the previous selection's pending data.
  const candles = historyKey === `${symbol}:${interval}` ? historyCandles : []
  const analysis = analysisHistory?.symbol === symbol && analysisHistory.interval === interval ? analysisHistory : null
  const notify = useCallback((text: string, error = false) => setNotice({text, error}), [])
  const socketConnected = useFeed(data => {
    setStatus(data.status); setAccount(data.account)
    setPrices(prev => ({...prev, ...Object.fromEntries(data.analyses.filter(a => a.interval === interval).map(a => [a.symbol, a]))}))
    const current = data.analyses.find(a => a.symbol === symbol && a.interval === interval)
    if (current) setAnalysis(current)
  }, revision)

  const refresh = useCallback(async () => {
    const key = `${symbol}:${interval}:${revision}`
    const sequence = ++requestSequence.current
    requestRef.current?.abort()
    const controller = new AbortController()
    requestRef.current = controller
    const current = () => !controller.signal.aborted && requestSequence.current === sequence && selectionRef.current === key
    const load = <T,>(path: string, apply: (data: T) => void) => api<T>(path, 'GET', undefined, controller.signal).then(data => { if (current()) apply(data) })
    const selection = `symbol=${symbol}&interval=${interval}`
    let marketFailure = ''
    const results = await Promise.allSettled([
      load<Status>('/bot/status', setStatus), load<Account>('/paper/balance', setAccount),
      load<Trade[]>('/paper/trades', setTrades), load<Equity[]>('/paper/equity', setEquity),
      load<{candles: Candle[]; source: string; stale: boolean; error?: string}>(`/market/history?${selection}`, r => {setCandles(r.candles); setHistoryKey(`${symbol}:${interval}`); setSource(r.source); setStale(r.stale); marketFailure = r.error || ''}),
      load<Analysis>(`/analysis?${selection}`, a => { setAnalysis(a); setPrices(prev => ({...prev, [symbol]: a})) }),
    ])
    if (!current()) return
    const failure = results.find(r => r.status === 'rejected')
    if (failure?.status === 'rejected') setConnectionError(`Backend connection: ${failure.reason.message}. Start the Python API or check your connection token.`)
    else setConnectionError(marketFailure)
  }, [symbol, interval, revision])
  useEffect(() => {
    setCandles([]); setAnalysis(null); setPrices({}); setHistoryKey('')
    void refresh()
    const timer = setInterval(() => void refresh(), 15000)
    return () => { clearInterval(timer); requestSequence.current++; requestRef.current?.abort() }
  }, [refresh])
  useEffect(() => { if (!notice || notice.error) return; const timer = setTimeout(() => setNotice(null), 6000); return () => clearTimeout(timer) }, [notice])

  async function control(action: string) {
    setBusy(true)
    try { await api(`/bot/${action}`, 'POST', action === 'start' ? {interval} : undefined); notify(action === 'emergency' ? 'Emergency stop latched. Open positions exit as fresh quotes become available.' : action === 'stop' ? 'Automatic entries stopped; protective exits remain active.' : `Bot ${action} completed`); await refresh() }
    catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  const positive = (value?: number) => (value || 0) >= 0 ? 'positive' : 'negative'
  const dailyPct = account ? account.daily_pnl / Math.max(account.equity - account.daily_pnl, 1) : null
  const asset = symbol.replace('USDT', '')
  return <div className="app-shell">
    <aside className="sidebar"><a className="brand" href="#" onClick={e => {e.preventDefault(); setPage('overview')}}><span className="brand-icon"><Activity size={25}/></span><span>VECTOR<small>TRADING RESEARCH</small></span></a><div className="workspace-label">WORKSPACE <span>01</span></div><nav>{nav.map(item => <button key={item.id} className={page === item.id ? 'active' : ''} onClick={() => setPage(item.id)}><item.icon size={19}/>{item.label}{page === item.id && <span className="nav-active"/>}</button>)}</nav><div className="sidebar-bottom"><div className="safety-card"><ShieldCheck size={20}/><strong>Research, responsibly.</strong><p>Virtual funds. Real market data. Every decision explained.</p><span className="badge green">NO LIVE ORDERS</span></div><a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer"><CircleHelp size={17}/>API documentation<ChevronRight size={14}/></a><div className="profile"><span>VR</span><div>Local workspace<small>Personal research environment</small></div></div></div></aside>
    <div className="main-shell"><header className="topbar"><div className="breadcrumb">Workspace<ChevronRight size={14}/><b>{nav.find(n => n.id === page)?.label}</b></div><div className="top-status"><span className={`connection ${socketConnected ? 'on' : ''}`}/><span>{socketConnected ? 'Dashboard connected' : 'Dashboard reconnecting'}</span><span className="badge green">PAPER TRADING</span></div></header>
      <main><div className="market-toolbar"><div className="market-selection"><ChartCandlestick size={18}/><select aria-label="Trading pair" value={symbol} onChange={e => setSymbol(e.target.value)}>{SYMBOLS.map(s => <option key={s} value={s}>{s.replace('USDT', ' / USDT')}</option>)}</select><span className="toolbar-divider"/><select aria-label="Timeframe" value={interval} onChange={e => setIntervalValue(e.target.value)}>{INTERVALS.map(i => <option key={i}>{i}</option>)}</select></div><div className="toolbar-right"><span className="muted">Execution: {status?.interval || '—'}</span><button className="icon-button" onClick={() => void refresh()} aria-label="Refresh data"><RefreshCw size={16}/></button></div></div>
      {connectionError && <div className="notice error"><Radio size={17}/>{connectionError}</div>}
      {status?.last_error && <div className="notice warning"><Radio size={17}/>{status.last_error}</div>}
      {notice && <div className={`notice ${notice.error ? 'error' : 'success'}`} role="status">{notice.text}<button className="text-button" onClick={() => setNotice(null)}>Dismiss</button></div>}
      {page === 'overview' && <>
        <div className="page-intro"><div><span className="eyebrow">YOUR MARKET, IN FOCUS</span><h1>Trading overview<span className="title-dot"/></h1><p>A clear view of your portfolio and the intelligence behind it.</p></div><div className="bot-controls"><span className={`badge ${status?.running ? 'green' : ''}`}>{status?.emergency ? 'KILL SWITCH LATCHED' : status?.running ? 'BOT RUNNING' : 'BOT STOPPED'}</span><button onClick={() => control(status?.running ? 'stop' : 'start')} className={status?.running ? '' : 'primary'} disabled={busy || !status || status.emergency}>{status?.running ? <Square size={14}/> : <Play size={14}/>} {status?.running ? 'Stop bot' : 'Start bot'}</button><button className="danger" onClick={() => control('emergency')} disabled={busy || !status} title="Block new entries and exit positions using fresh public quotes"><OctagonX size={16}/>Emergency stop</button>{status?.emergency && <button disabled={busy} onClick={() => control('reset')}>Reset latch</button>}</div></div>
        <div className="stats-row">{[
          {label: 'Total equity', value: number(account?.equity), unit: 'USDT', foot: 'Includes marked open positions', icon: Wallet},
          {label: 'Available balance', value: number(account?.cash), unit: 'USDT', foot: 'Virtual funds · persistent account', icon: Activity},
          {label: 'Daily P&L', value: `${(account?.daily_pnl || 0) > 0 ? '+' : ''}${number(account?.daily_pnl)}`, unit: 'USDT', foot: `${percent(dailyPct)} · since UTC day boundary`, icon: (account?.daily_pnl || 0) >= 0 ? ArrowUpRight : ArrowDownRight, color: positive(account?.daily_pnl)},
          {label: 'Maximum drawdown', value: percent(account?.max_drawdown), unit: '', foot: `${account?.trades ?? '—'} closed trades · ${percent(account?.win_rate)} win rate`, icon: ShieldCheck},
        ].map(s => <div className="stat-card" key={s.label}><div><span>{s.label}</span><s.icon size={17}/></div><strong className={s.color}>{s.value}<small>{s.unit}</small></strong><p>{s.foot}</p></div>)}</div>
        <div className="market-strip">{SYMBOLS.map((s, i) => { const a = prices[s]; return <button className={s === symbol ? 'selected' : ''} onClick={() => setSymbol(s)} key={s}><span className={`coin coin-${i}`}>{s.slice(0, 1)}</span><div><strong>{s.replace('USDT', '')}<small> / USDT</small></strong><span>{number(a?.price, s === 'XRPUSDT' ? 4 : 2)}</span></div><span className="market-label">{a?.data_reliable ? 'PUBLIC DATA' : a?.price ? 'CACHED' : 'AWAITING FEED'}</span></button> })}</div>
        <div className="analysis-layout"><Panel title={`${asset} / USDT`} aside={<div className="chart-meta"><span className={`badge ${!stale ? 'green' : 'amber'}`}>{stale ? 'CACHED / UNAVAILABLE' : 'COMPLETED CANDLES'}</span><span>{interval}</span></div>} className="market-panel"><div className="chart-summary"><strong>{number(candles.at(-1)?.close, symbol === 'XRPUSDT' ? 4 : 2)}<small>USDT</small></strong><span>{candles.length.toLocaleString()} completed candles</span></div><div className="chart-legend">{[['#e7b563', 'EMA 9'], ['#758ff6', 'EMA 20'], ['#bc8feb', 'EMA 50'], ['#708c9f', 'EMA 200']].map(([color, label]) => <span key={label}><i style={{background: color}}/>{label}</span>)}</div><MarketChart candles={candles} analysis={analysis} positions={account?.positions || []} trades={trades} symbol={symbol} interval={interval}/><div className="chart-footer"><span>{source}</span><span>Last close: {date(candles.at(-1)?.time)}</span></div></Panel>
          <Panel title="AI market analysis" aside={<BrainCircuit size={18} className="accent"/>} className="ai-panel"><div className="signal-block"><div><span className="eyebrow">CURRENT DECISION</span><span className="badge">{analysis?.risk_status || 'UNAVAILABLE'}</span></div><strong className={analysis?.signal.includes('BUY') ? 'positive' : analysis?.signal.includes('SELL') ? 'negative' : 'neutral'}>{analysis?.signal || 'WAIT'}</strong><p>{analysis?.regime ? title(analysis.regime) : 'Waiting for a valid analysis'}</p></div>
          <div className="probabilities"><div className="row-label"><strong>Calibrated probabilities</strong><span>MODEL OUTPUT</span></div>{['UP', 'NEUTRAL', 'DOWN'].map((key, i) => <div key={key}><label>{['Bullish', 'Neutral', 'Bearish'][i]}<span>{percent(analysis?.probabilities?.[key])}</span></label><div className="prob-track"><i className={['bull', 'flat', 'bear'][i]} style={{width: `${(analysis?.probabilities?.[key] || 0) * 100}%`}}/></div></div>)}{!analysis?.probabilities && <p className="fineprint">Train a model for this market to enable predictions.</p>}</div>
          <div className="analysis-facts">{[['Hybrid score', analysis?.directional_score == null ? '—' : number(analysis.directional_score, 3)], ['Trend strength · ADX', number(analysis?.trend_strength, 1)], ['Volume confirmation', analysis?.volume_ratio == null ? '—' : `${number(analysis.volume_ratio)}× average`], ['Volatility · ATR', percent(analysis?.volatility)], ['Prediction horizon', analysis?.prediction_horizon ? `${analysis.prediction_horizon} candles` : '—']].map(([k, v]) => <div key={k}><span>{k}</span><b>{v}</b></div>)}</div><div className="signal-explanation"><Zap size={16}/><p>{analysis?.explanation || 'Signals require validated market data and a calibrated model. No position is opened while requirements are unmet.'}</p></div><div className="model-foot"><span>Model: {analysis?.model_version || 'unavailable'}</span><span>Updated: {date(analysis?.updated_at)}</span></div></Panel>
        </div>
        <div className="lower-layout"><Panel title="Open positions" aside={<span className="badge">{account?.positions.length || 0} / 2 DEFAULT LIMIT</span>}>{!account?.positions.length ? <Empty><ShieldCheck size={25}/><strong>No open positions</strong><span>The bot waits when market, model or risk conditions are unmet.</span></Empty> : <div className="table-wrap"><table><thead><tr><th>Market</th><th>Entry / Mark</th><th>Quantity</th><th>Stop / Target</th><th>Unrealized P&amp;L</th><th/></tr></thead><tbody>{account.positions.map(p => <tr key={p.symbol}><td>{p.symbol}</td><td>{number(p.entry_price)} / {number(p.mark)}</td><td>{number(p.quantity, 6)}</td><td>{number(p.stop)} / {number(p.target)}</td><td className={positive(p.unrealized_pnl)}>{number(p.unrealized_pnl)}</td><td><button onClick={async () => { try { const r = await api<{executed: boolean; reason?: string}>(`/paper/positions/${p.symbol}/close`, 'POST'); notify(r.executed ? 'Paper position closed' : r.reason || 'Exit unavailable', !r.executed); await refresh() } catch (e) { notify((e as Error).message, true) } }}>Close</button></td></tr>)}</tbody></table></div>}</Panel><Panel title="Portfolio performance" aside={<span className="muted">PAPER · USDT</span>}><div className="performance-head"><strong className={positive(account?.net_profit)}>{number(account?.net_profit)} <small>net P&amp;L</small></strong><span>Initial capital {number(account?.initial_capital)}</span></div><EquityChart data={equity}/></Panel></div>
        <Panel title="Recent executions" aside={<button className="text-button" onClick={() => setPage('history')}>View history<ChevronRight size={15}/></button>}><TradeTable trades={trades.slice(0, 6)}/></Panel>
      </>}
      {page === 'research' && <Research symbol={symbol} interval={interval} notify={notify} refresh={() => void refresh()}/>}
      {page === 'models' && <Models symbol={symbol} interval={interval} notify={notify}/>}
      {page === 'settings' && <Settings notify={notify} tokenChanged={() => setRevision(r => r + 1)}/>}
      {page === 'history' && <><div className="page-intro"><div><span className="eyebrow">THE EXECUTION RECORD</span><h1>Trading history</h1><p>Persistent paper executions, with simulated fees and realized results.</p></div><History size={30}/></div><Panel title="Simulated executions" aside={<span className="badge">{trades.length} RECORDS LOADED</span>}><TradeTable trades={trades}/></Panel><Panel title="Portfolio equity history"><EquityChart data={equity}/></Panel></>}
      <footer className="page-footer"><span><ShieldCheck size={14}/>Research environment · virtual funds only</span><span>Experimental strategies · no guaranteed returns</span></footer>
      </main>
    </div>
  </div>
}
