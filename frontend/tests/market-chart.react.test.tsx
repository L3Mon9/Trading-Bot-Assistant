import {StrictMode, act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import MarketChart from '../src/components/MarketChart'
import fixture from './fixtures/btcusdt-public.json'

// Canvas boundary is mocked; these tests exercise real React effects/cleanup.
// Prices are recorded public BTC candles, never random dashboard data.
const boundary = vi.hoisted(() => ({charts: [] as any[], markers: [] as any[]}))
vi.mock('lightweight-charts', () => ({
  ColorType: {Solid: 'solid'}, LineStyle: {Dashed: 2}, CandlestickSeries: 'candle', HistogramSeries: 'volume', LineSeries: 'ema',
  createChart: vi.fn((_element, options) => {
    const scale = {applyOptions: vi.fn()}
    const time = {setVisibleLogicalRange: vi.fn(), scrollToRealTime: vi.fn(), getVisibleLogicalRange: vi.fn(() => ({from: 200, to: 302}))}
    const chart = {options, series: [] as any[], api: {
      addSeries: vi.fn((kind, opts) => {
        const item = {kind, options: opts, setData: vi.fn(), update: vi.fn(), priceScale: () => scale, createPriceLine: vi.fn(() => ({})), removePriceLine: vi.fn()}
        chart.series.push(item); return item
      }), priceScale: () => scale, timeScale: () => time, resize: vi.fn(), remove: vi.fn(),
    }, scale, time}
    boundary.charts.push(chart); return chart.api
  }),
  createSeriesMarkers: vi.fn((_series, _data, options) => {
    const marker = {options, setMarkers: vi.fn(), detach: vi.fn()}
    boundary.markers.push(marker); return marker
  }),
}))

let root: Root | undefined, host: HTMLDivElement
let width = 900, height = 390
const observers: {callback: () => void; disconnect: ReturnType<typeof vi.fn>; observe: ReturnType<typeof vi.fn>}[] = []
const props = {candles: fixture.candles.slice(0, 300), analysis: null, positions: [], trades: [], symbol: 'BTCUSDT', interval: '1m'}
async function render(element: React.ReactNode) { await act(async () => {root!.render(element)}) }
async function unmount() { await act(async () => {root?.unmount(); root = undefined}) }

beforeEach(() => {
  boundary.charts.length = 0; boundary.markers.length = 0; observers.length = 0
  width = 900; height = 390
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('requestAnimationFrame', vi.fn(callback => {callback(0); return 1}))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  vi.stubGlobal('ResizeObserver', class {
    callback: () => void; disconnect = vi.fn(); observe = vi.fn(); unobserve = vi.fn()
    constructor(callback: () => void) {this.callback = callback; observers.push(this)}
  })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({width, height, x: 0, y: 0, top: 0, left: 0, right: width, bottom: height, toJSON: () => ({})}))
  host = document.createElement('div'); document.body.append(host); root = createRoot(host)
})
afterEach(async () => {await unmount(); host.remove(); vi.restoreAllMocks(); vi.unstubAllGlobals()})

describe('MarketChart React integration', () => {
  it('keeps one chart across re-renders and incrementally updates actual public candles without resetting zoom', async () => {
    await render(<MarketChart {...props}/>)
    const chart = boundary.charts[0], rangeCalls = chart.time.setVisibleLogicalRange.mock.calls.length
    const initialSets = chart.series[0].setData.mock.calls.length
    await render(<MarketChart {...props} candles={fixture.candles.slice(1, 301)} positions={[]}/>)
    expect(boundary.charts).toHaveLength(1)
    expect(chart.api.addSeries).toHaveBeenCalledTimes(6)
    expect(chart.series[0].setData).toHaveBeenCalledTimes(initialSets)
    expect(chart.series[0].update).toHaveBeenCalledTimes(1)
    expect(chart.series[0].update.mock.calls[0][0].close).toBe(fixture.candles[300].close)
    expect(chart.time.setVisibleLogicalRange).toHaveBeenCalledTimes(rangeCalls)
    expect(chart.scale.applyOptions.mock.lastCall[0].autoScale).toBe(true)
    expect(chart.series.filter((s: any) => s.kind === 'ema').every((s: any) => s.options.autoscaleInfoProvider() === null)).toBe(true)
    expect(boundary.markers[0].options.autoScale).toBe(false)
  })

  it('resets autoscale and latest view through the Reset Chart View button', async () => {
    await render(<MarketChart {...props}/>)
    const chart = boundary.charts[0], before = chart.time.scrollToRealTime.mock.calls.length
    const button = [...host.querySelectorAll('button')].find(b => b.textContent === 'Reset Chart View')!
    expect(button.disabled).toBe(false)
    await act(async () => button.click())
    expect(chart.time.scrollToRealTime).toHaveBeenCalledTimes(before + 1)
    expect(chart.scale.applyOptions.mock.lastCall[0].autoScale).toBe(true)
  })

  it('clears old candles immediately when the selected pair or timeframe changes', async () => {
    await render(<MarketChart {...props}/>)
    await render(<MarketChart {...props} symbol="ETHUSDT" candles={[]}/>)
    expect(boundary.charts).toHaveLength(1)
    expect(boundary.charts[0].series[0].setData.mock.lastCall[0]).toEqual([])
    expect((host.querySelector('button') as HTMLButtonElement).disabled).toBe(true)
    await render(<MarketChart {...props} interval="5m" candles={[]}/>)
    expect(boundary.charts[0].series[0].setData.mock.lastCall[0]).toEqual([])
  })

  it('resizes with its container and disconnects observers/markers/chart on unmount', async () => {
    await render(<MarketChart {...props}/>)
    const chart = boundary.charts[0]
    width = 480; height = 410
    await act(async () => observers[0].callback())
    expect(chart.api.resize).toHaveBeenLastCalledWith(480, 410)
    await unmount()
    expect(observers[0].disconnect).toHaveBeenCalledOnce()
    expect(boundary.markers[0].detach).toHaveBeenCalledOnce()
    expect(chart.api.remove).toHaveBeenCalledOnce()
  })

  it('survives StrictMode effect replay without leaking instances on later updates', async () => {
    await render(<StrictMode><MarketChart {...props}/></StrictMode>)
    expect(boundary.charts).toHaveLength(2)
    expect(boundary.charts[0].api.remove).toHaveBeenCalledOnce()
    await render(<StrictMode><MarketChart {...props} candles={fixture.candles.slice(1, 301)}/></StrictMode>)
    expect(boundary.charts).toHaveLength(2)
    await unmount()
    expect(boundary.charts.every(c => c.api.remove.mock.calls.length === 1)).toBe(true)
    expect(observers.every(o => o.disconnect.mock.calls.length === 1)).toBe(true)
  })
})
