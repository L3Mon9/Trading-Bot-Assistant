import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {normalizeCandles, reconcileCandles, emaData, rebaseRange} from '../src/components/chartData.ts'
import {ChartController, CANDLE_SCALE, EMA_SCALE, MARKER_OPTIONS} from '../src/components/chartController.ts'

// Explicitly synthetic unit inputs. Never served by the dashboard or API.
const candle = (time, close = 100) => ({time, open: close, high: close + 2, low: close - 2, close, volume: 10})
const base = Array.from({length: 300}, (_, i) => candle(1700000040 + i * 60, 100 + i / 10))
const noop = () => {}

function harness() {
  const calls = {price: [], ranges: [], scroll: 0, warnings: []}
  const series = () => ({sets: [], updates: [], setData(data) {this.sets.push(data)}, update(data) {this.updates.push(data)}})
  const candles = series(), volume = series(), emas = [9, 20, 50, 200].map(n => ({n, series: series()}))
  const time = {range: {from: 150.5, to: 220.5}, getVisibleLogicalRange() {return this.range}, setVisibleLogicalRange(range) {this.range = range; calls.ranges.push(range)}, scrollToRealTime() {calls.scroll++}}
  const chart = {priceScale: () => ({applyOptions: options => calls.price.push(options)}), timeScale: () => time}
  const controller = new ChartController(chart, candles, volume, emas, (...args) => calls.warnings.push(args))
  return {calls, candles, volume, emas, time, controller}
}

test('normalizes numeric strings and milliseconds, sorts, deduplicates and rejects bad OHLCV', () => {
  const warnings = []
  const input = [candle(1700000100), {...candle(1700000040000), close: '100', open: '100', high: '102', low: '98', volume: '10'}, candle(1700000100, 101), {...candle(1700000160), low: 200}, {...candle(1700000220), close: NaN}, {...candle(1700000280), volume: -1}, {...candle(1700000340), open: ''}, {...candle(1700000400), close: Infinity}, {...candle(1700000401.5)}, null]
  const actual = normalizeCandles(input, (...args) => warnings.push(args))
  assert.deepEqual(actual.map(c => c.time), [1700000040, 1700000100])
  assert.equal(actual[1].close, 101)
  assert.equal(typeof actual[0].close, 'number')
  assert.equal(warnings.length, 3)
})

test('setData initially, update for same-time revision/new bars; no viewport resets on normal refresh', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  assert.deepEqual(h.candles.sets.at(-1), base.map(({volume, ...c}) => c))
  const setCount = h.candles.sets.length, rangeCount = h.calls.ranges.length, scrollCount = h.calls.scroll
  h.time.range = {from: 100.25, to: 180.75} // User pans/zooms into history.
  const revision = {...base.at(-1), close: base.at(-1).close + 1}
  const next = candle(base.at(-1).time + 60, 130)
  h.controller.sync([...base.slice(1, -1), revision, next], 'BTCUSDT:1m')
  assert.equal(h.candles.sets.length, setCount)
  assert.deepEqual(h.candles.updates.map(c => c.time), [revision.time, next.time])
  assert.equal(h.controller.bars.length, 301)
  assert.deepEqual(h.time.range, {from: 100.25, to: 180.75})
  assert.equal(h.calls.ranges.length, rangeCount)
  assert.equal(h.calls.scroll, scrollCount)
  assert.equal(h.calls.price.at(-1).autoScale, true)
  assert.equal(h.emas[0].series.updates.length, 2)
})

test('identical/stale snapshots cannot replace newer data or reset horizontal view', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  const sets = h.candles.sets.length, ranges = h.calls.ranges.length
  h.controller.sync(base, 'BTCUSDT:1m'); h.controller.sync(base.slice(0, -1), 'BTCUSDT:1m')
  assert.equal(h.candles.sets.length, sets)
  assert.equal(h.candles.updates.length, 0)
  assert.equal(h.calls.ranges.length, ranges)
  assert.equal(h.controller.bars.at(-1).time, base.at(-1).time)
  assert.ok(h.calls.warnings.some(([message]) => message.includes('stale')))
})

test('historical correction/backfill preserves time anchor and fractional zoom', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  h.time.range = {from: 20.25, to: 80.75}
  const earlier = candle(base[0].time - 60)
  h.controller.sync([earlier, ...base], 'BTCUSDT:1m')
  assert.deepEqual(h.time.range, {from: 21.25, to: 81.75})
  const correction = base.map((c, i) => i === 10 ? {...c, volume: 20} : c)
  h.controller.sync(correction, 'BTCUSDT:1m')
  assert.deepEqual(h.time.range, {from: 21.25, to: 81.75})
  assert.equal(h.calls.scroll, 1)
})

test('pair/timeframe switches clear old bars and restore latest view; reset restores autoscale and latest view', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  h.controller.sync([], 'ETHUSDT:5m')
  assert.equal(h.controller.bars.length, 0)
  assert.deepEqual(h.candles.sets.at(-1), [])
  h.controller.sync(base.slice(-50), 'ETHUSDT:5m')
  assert.equal(h.controller.bars.length, 50)
  const scroll = h.calls.scroll
  h.controller.resetView()
  assert.equal(h.calls.scroll, scroll + 1)
  assert.equal(h.calls.price.at(-1).autoScale, true)
  assert.deepEqual(h.calls.ranges.at(-1), {from: 0, to: 52})
})

test('EMA and markers cannot expand candle autoscale; EMA seed survives rolling history windows', () => {
  assert.equal(CANDLE_SCALE.autoScale, true)
  assert.equal(EMA_SCALE.priceScaleId, 'right')
  assert.equal(EMA_SCALE.autoscaleInfoProvider(), null)
  assert.equal(MARKER_OPTIONS.autoScale, false)
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  const next = candle(base.at(-1).time + 60, 140)
  h.controller.sync([...base.slice(1), next], 'BTCUSDT:1m')
  assert.equal(h.emas[3].series.updates.at(-1).value, emaData([...base, next], 200).at(-1).value)
})

test('bounds retained history and rebases view when pruning; never uses update for an old correction', () => {
  const plan = reconcileCandles(base, [...base.slice(1), candle(base.at(-1).time + 60)], 300)
  assert.equal(plan.kind, 'replace')
  assert.equal(plan.data.length, 300)
  assert.deepEqual(rebaseRange({from: 20.5, to: 70.5}, base, plan.data), {from: 19.5, to: 69.5})
})

test('logs update errors and rebuilds validated data on a subsequent refresh', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  const original = h.candles.update
  h.candles.update = () => {throw new Error('synthetic chart failure')}
  const next = [...base, candle(base.at(-1).time + 60)]
  h.controller.sync(next, 'BTCUSDT:1m')
  assert.ok(h.calls.warnings.some(([message]) => message.includes('update failed')))
  h.candles.update = original
  h.controller.sync(next, 'BTCUSDT:1m')
  assert.equal(h.controller.bars.length, 301)
  assert.equal(h.candles.sets.at(-1).length, 301)
})

test('invalid-only refresh keeps last valid market candles visible instead of inserting fallback prices', () => {
  const h = harness(); h.controller.sync(base, 'BTCUSDT:1m')
  const sets = h.candles.sets.length
  h.controller.sync([{time: 1700000040, close: NaN}], 'BTCUSDT:1m')
  assert.equal(h.candles.sets.length, sets)
  assert.equal(h.controller.bars.at(-1).close, base.at(-1).close)
})

test('replays 200 consecutive public BTC candles through a rolling 1,000-candle window without viewport resets', () => {
  const fixture = JSON.parse(readFileSync(new URL('./fixtures/btcusdt-public.json', import.meta.url), 'utf8'))
  assert.match(fixture.source, /not synthetic/)
  assert.ok(fixture.candles.length >= 1200)
  const rows = fixture.candles
  const h = harness(); h.controller.sync(rows.slice(0, 1000), 'BTCUSDT:1m')
  h.time.range = {from: 870.5, to: 970.5}
  const ranges = h.calls.ranges.length, scroll = h.calls.scroll, sets = h.candles.sets.length
  for (let end = 1001; end <= 1200; end++) {
    h.controller.sync(rows.slice(end - 1000, end), 'BTCUSDT:1m')
    assert.equal(h.calls.price.at(-1).autoScale, true)
    assert.equal(h.candles.updates.at(-1).close, rows[end - 1].close)
    assert.equal(h.candles.updates.at(-1).time, rows[end - 1].time)
  }
  assert.equal(h.candles.updates.length, 200)
  assert.equal(h.candles.sets.length, sets)
  assert.equal(h.calls.ranges.length, ranges)
  assert.equal(h.calls.scroll, scroll)
  assert.deepEqual(h.time.range, {from: 870.5, to: 970.5})
  assert.equal(h.controller.bars.length, 1200)
})
