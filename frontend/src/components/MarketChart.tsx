import {useCallback, useEffect, useRef, useState} from 'react'
import {createChart, CandlestickSeries, HistogramSeries, LineSeries, createSeriesMarkers, ColorType, LineStyle, type IChartApi, type ISeriesApi, type IPriceLine, type ISeriesMarkersPluginApi, type Time, type UTCTimestamp} from 'lightweight-charts'
import type {Analysis, Candle, Position, Trade} from '../types'
import {ChartController, CANDLE_SCALE, EMA_SCALE, MARKER_OPTIONS} from './chartController'

interface Props {candles: Candle[]; analysis: Analysis | null; positions: Position[]; trades: Trade[]; symbol: string; interval: string}
const STEPS: Record<string, number> = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400, '1d': 86400}

export default function MarketChart({candles, analysis, positions, trades, symbol, interval}: Props) {
  const container = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const candleSeries = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const controller = useRef<ChartController | null>(null)
  const priceLines = useRef<IPriceLine[]>([])
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null)
  const selection = useRef({symbol, interval})
  selection.current = {symbol, interval}
  const [hasData, setHasData] = useState(false)
  const [chartError, setChartError] = useState('')
  const warn = useCallback((message: string, details?: unknown) => {
    console.warn(`[MarketChart ${selection.current.symbol}/${selection.current.interval}] ${message}`, details ?? '')
  }, [])

  // One chart instance per mounted component, including normal React re-renders.
  useEffect(() => {
    const element = container.current
    if (!element) return
    let observer: ResizeObserver | undefined
    let frame = 0, disposed = false
    const resize = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        if (disposed) return
        const {width, height} = element.getBoundingClientRect()
        if (width > 0 && height > 0) {
          try { chartRef.current?.resize(Math.floor(width), Math.floor(height)) }
          catch (error) { warn('Chart resize failed', error) }
        }
      })
    }
    try {
      const bounds = element.getBoundingClientRect()
      const chart = createChart(element, {
        autoSize: false, width: Math.max(1, Math.floor(bounds.width)), height: Math.max(1, Math.floor(bounds.height || 390)),
        layout: {background: {type: ColorType.Solid, color: '#101820'}, textColor: '#7c8c9e', fontFamily: 'Inter, Segoe UI, sans-serif', attributionLogo: true},
        grid: {vertLines: {color: '#19232d'}, horzLines: {color: '#19232d'}},
        rightPriceScale: {...CANDLE_SCALE, borderColor: '#24313d'},
        timeScale: {borderColor: '#24313d', timeVisible: true, rightOffset: 3, shiftVisibleRangeOnNewBar: true},
        // Time zoom/scroll remains interactive. Vertical scale is managed automatically.
        handleScale: {axisPressedMouseMove: {price: false, time: true}},
        handleScroll: {vertTouchDrag: false},
        crosshair: {vertLine: {color: '#596a7c'}, horzLine: {color: '#596a7c'}},
      })
      chartRef.current = chart
      const series = chart.addSeries(CandlestickSeries, {priceScaleId: 'right', upColor: '#31d5ac', downColor: '#ef7180', borderVisible: false, wickUpColor: '#31d5ac', wickDownColor: '#ef7180'})
      candleSeries.current = series
      const volume = chart.addSeries(HistogramSeries, {priceFormat: {type: 'volume'}, priceScaleId: 'volume', priceLineVisible: false, lastValueVisible: false})
      volume.priceScale().applyOptions({scaleMargins: {top: .85, bottom: 0}})
      const emas = [{n: 9, color: '#e7b563'}, {n: 20, color: '#758ff6'}, {n: 50, color: '#bc8feb'}, {n: 200, color: '#708c9f'}].map(({n, color}) => ({
        n, series: chart.addSeries(LineSeries, {...EMA_SCALE, color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false}),
      }))
      markers.current = createSeriesMarkers(series, [], MARKER_OPTIONS)
      controller.current = new ChartController(chart, series, volume, emas, warn)
      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(resize)
        observer.observe(element)
      } else window.addEventListener('resize', resize)
      resize()
      setChartError('')
    } catch (error) {
      warn('Chart initialization failed', error)
      setChartError('Chart initialization failed. Check browser diagnostics and reload.')
    }
    return () => {
      disposed = true
      observer?.disconnect()
      window.removeEventListener('resize', resize)
      cancelAnimationFrame(frame)
      markers.current?.detach()
      chartRef.current?.remove()
      chartRef.current = null; candleSeries.current = null; controller.current = null
      priceLines.current = []; markers.current = null
    }
  }, [warn])

  useEffect(() => {
    controller.current?.sync(candles, `${symbol}:${interval}`)
    setHasData(Boolean(controller.current?.bars.length))
  }, [candles, symbol, interval])

  useEffect(() => {
    const series = candleSeries.current
    if (!series) return
    try {
      priceLines.current.forEach(line => series.removePriceLine(line)); priceLines.current = []
      const current = analysis?.symbol === symbol && analysis.interval === interval ? analysis : null
      const levels = [{price: current?.support, color: '#42bca1', title: 'Support'}, {price: current?.resistance, color: '#e0a760', title: 'Resistance'}]
      positions.filter(p => p.symbol === symbol).forEach(p => levels.push({price: p.stop, color: '#ef7180', title: 'Stop'}, {price: p.target, color: '#31d5ac', title: 'Target'}))
      // Custom price lines are annotations: Lightweight Charts does not include
      // them in the candle series' autoscale price range.
      for (const level of levels) {
        if (typeof level.price === 'number' && Number.isFinite(level.price) && level.price > 0) {
          priceLines.current.push(series.createPriceLine({price: level.price, color: level.color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: level.title}))
        }
      }
    } catch (error) { warn('Chart level update failed', error) }
  }, [analysis, positions, symbol, interval, warn])

  useEffect(() => {
    try {
      const step = STEPS[interval]
      const times = new Set(controller.current?.bars.map(c => c.time))
      const values = trades.filter(t => t.symbol === symbol && Number.isFinite(t.timestamp) && step).map(t => ({
        time: (Math.floor(t.timestamp / step) * step) as UTCTimestamp,
        position: t.side === 'BUY' ? 'belowBar' as const : 'aboveBar' as const,
        color: t.side === 'BUY' ? '#31d5ac' : '#ef7180', shape: t.side === 'BUY' ? 'arrowUp' as const : 'arrowDown' as const,
        text: `${t.side} · PAPER`,
      })).filter(m => times.has(m.time)).sort((a, b) => a.time - b.time)
      markers.current?.setMarkers(values)
    } catch (error) { warn('Chart marker update failed', error) }
  }, [candles, trades, symbol, interval, warn])

  const reset = () => {
    try { controller.current?.resetView() }
    catch (error) { warn('Reset chart view failed', error) }
  }
  return <div className="chart-wrap">
    <div className="chart-view-controls"><button type="button" onClick={reset} disabled={!hasData} title="Restore automatic price scaling and show the latest 100 candles">Reset Chart View</button></div>
    <div ref={container} className="market-chart-canvas" aria-label={`${symbol} ${interval} candlestick chart`}/>
    {(!hasData || chartError) && <div className="chart-empty"><span className="empty-cross">＋</span><h3>{chartError ? 'Chart unavailable' : 'Waiting for market data'}</h3><p>{chartError || 'Validated public candles will appear when the feed is available.'}</p></div>}
  </div>
}
