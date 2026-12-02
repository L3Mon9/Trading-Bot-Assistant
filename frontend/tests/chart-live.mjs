/** Public-network smoke check of the controller, not a browser/canvas test. */
import assert from 'node:assert/strict'
import {writeFileSync} from 'node:fs'
import {ChartController} from '../src/components/chartController.ts'

const historyUrl = 'https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=1000'
const streamUrl = 'wss://data-stream.binance.vision/ws/btcusdt@kline_1m'
const response = await fetch(historyUrl, {signal: AbortSignal.timeout(20000)})
assert.ok(response.ok, `Public history unavailable: HTTP ${response.status}`)
const raw = await response.json()
let rows = raw.filter(r => Number(r[6]) < Date.now()).map(r => ({time: r[0] / 1000, open: Number(r[1]), high: Number(r[2]), low: Number(r[3]), close: Number(r[4]), volume: Number(r[5])}))
assert.ok(rows.length > 200)
const calls = {setData: 0, update: 0, reset: 0, autoScale: false}
let last
const price = {applyOptions: options => {calls.autoScale = options.autoScale}}
const time = {setVisibleLogicalRange: () => {calls.reset++}, scrollToRealTime: () => {}, getVisibleLogicalRange: () => ({from: 900, to: 1000})}
const main = {setData: data => {calls.setData++; last = data.at(-1)}, update: data => {calls.update++; last = data}}
const secondary = () => ({setData: () => {}, update: () => {}})
const diagnostics = []
const controller = new ChartController({priceScale: () => price, timeScale: () => time}, main, secondary(), [9, 20, 50, 200].map(n => ({n, series: secondary()})), (message, details) => diagnostics.push({message, details}))
controller.sync(rows, 'BTCUSDT:1m')
const initialSets = calls.setData, initialResets = calls.reset, started = new Date().toISOString()
const observed = []
console.log(`Loaded ${rows.length} actual completed BTC candles; awaiting 2 new completed live candles.`)
await new Promise((resolve, reject) => {
  const ws = new WebSocket(streamUrl)
  const timeout = setTimeout(() => {ws.close(); reject(new Error('Timed out waiting for completed public candles'))}, 180000)
  const fail = error => {clearTimeout(timeout); ws.close(); reject(error)}
  ws.onerror = () => fail(new Error('Public WebSocket connection failed'))
  ws.onmessage = event => {
    try {
      const k = JSON.parse(event.data).k
      if (!k?.x || k.t / 1000 <= rows.at(-1).time) return
      const c = {time: k.t / 1000, open: Number(k.o), high: Number(k.h), low: Number(k.l), close: Number(k.c), volume: Number(k.v)}
      rows = [...rows, c].slice(-1000)
      // Reproduce the server's fixed-size rolling historical refresh.
      controller.sync(rows, 'BTCUSDT:1m')
      assert.equal(last.time, c.time); assert.equal(last.close, c.close)
      assert.equal(calls.autoScale, true)
      assert.equal(calls.setData, initialSets)
      assert.equal(calls.reset, initialResets)
      observed.push(c)
      console.log(`Completed ${new Date(c.time * 1000).toISOString()} close=${c.close}; incremental updates=${calls.update}; autoscale=true`)
      if (observed.length >= 2) {clearTimeout(timeout); ws.onerror = null; ws.onmessage = null; ws.close(); resolve()}
    } catch (error) {fail(error)}
  }
})
const report = {scope: 'Real public data -> controller API-contract smoke test; canvas/visual verification not performed', source: {historyUrl, streamUrl}, started, finished: new Date().toISOString(), initialCandles: raw.length, observed, calls, diagnostics}
writeFileSync(new URL('../../logs/chart-live-verification.json', import.meta.url), JSON.stringify(report, null, 2))
console.log(JSON.stringify(report, null, 2))
