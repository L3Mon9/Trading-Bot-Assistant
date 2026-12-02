import type {IChartApi, ISeriesApi, UTCTimestamp} from 'lightweight-charts'
import type {Candle} from '../types/index.ts'
import {emaData, normalizeCandles, rebaseRange, reconcileCandles, type ChartDiagnostic} from './chartData.ts'

export const CANDLE_SCALE = {autoScale: true, scaleMargins: {top: .10, bottom: .20}}
// Shares the candle transform, but far-away moving averages never expand its bounds.
export const EMA_SCALE = {priceScaleId: 'right', autoscaleInfoProvider: () => null}
export const MARKER_OPTIONS = {autoScale: false}
const asTime = (time: number) => time as UTCTimestamp

export class ChartController {
  private data: Candle[] = []
  private selection = ''
  private needsLoad = true

  private chart: IChartApi
  private candles: ISeriesApi<'Candlestick'>
  private volume: ISeriesApi<'Histogram'>
  private emas: {n: number; series: ISeriesApi<'Line'>}[]
  private warn: ChartDiagnostic

  constructor(chart: IChartApi, candles: ISeriesApi<'Candlestick'>, volume: ISeriesApi<'Histogram'>, emas: {n: number; series: ISeriesApi<'Line'>}[], warn: ChartDiagnostic) {
    this.chart = chart; this.candles = candles; this.volume = volume; this.emas = emas; this.warn = warn
  }

  get bars(): readonly Candle[] { return this.data }

  resetView(): void {
    this.chart.priceScale('right').applyOptions(CANDLE_SCALE)
    if (!this.data.length) return
    this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, this.data.length - 100), to: this.data.length - 1 + 3})
    this.chart.timeScale().scrollToRealTime()
  }

  sync(input: readonly unknown[], selection: string): void {
    try {
      if (this.selection !== selection) {
        this.selection = selection
        this.data = []
        this.needsLoad = true
        this.candles.setData([]); this.volume.setData([])
        this.emas.forEach(({series}) => series.setData([]))
        this.chart.priceScale('right').applyOptions(CANDLE_SCALE)
      }
      const normalized = normalizeCandles(input, this.warn)
      const plan = reconcileCandles(this.data, normalized)
      const previous = this.data
      if (plan.kind === 'stale') this.warn('Ignored stale historical response', {selection, receivedLast: normalized.at(-1)?.time, displayedLast: previous.at(-1)?.time})
      // A price-axis drag may turn autoscale off in Lightweight Charts. Recover it
      // on every data refresh without changing the horizontal zoom/scroll.
      this.chart.priceScale('right').applyOptions(CANDLE_SCALE)
      if (!plan.data.length || plan.kind === 'stale') return
      if (plan.kind === 'noop' && !this.needsLoad) return
      const replace = this.needsLoad || plan.kind === 'initial' || plan.kind === 'replace'
      const range = plan.kind === 'replace' && !this.needsLoad ? this.chart.timeScale().getVisibleLogicalRange() : null
      if (replace) {
        this.candles.setData(plan.data.map(c => ({time: asTime(c.time), open: c.open, high: c.high, low: c.low, close: c.close})))
        this.volume.setData(plan.data.map(c => ({time: asTime(c.time), value: c.volume, color: c.close >= c.open ? '#31d5ac30' : '#ef718030'})))
      } else {
        for (const c of plan.updates) {
          this.candles.update({time: asTime(c.time), open: c.open, high: c.high, low: c.low, close: c.close})
          this.volume.update({time: asTime(c.time), value: c.volume, color: c.close >= c.open ? '#31d5ac30' : '#ef718030'})
        }
      }
      for (const {n, series} of this.emas) {
        const values = emaData(plan.data, n).map(p => ({time: asTime(p.time), value: p.value}))
        if (replace) series.setData(values)
        else for (const value of values) if (value.time >= plan.updates[0].time) series.update(value)
      }
      this.data = plan.data
      if (this.needsLoad) this.resetView()
      else if (range) this.chart.timeScale().setVisibleLogicalRange(rebaseRange(range, previous, this.data))
      this.needsLoad = false
    } catch (error) {
      // Rebuild from the retained validated history on the next refresh if an
      // imperative update partially failed. Never substitute generated prices.
      this.needsLoad = true
      this.warn('Chart data update failed', {selection, error})
    }
  }
}
