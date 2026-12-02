import type {Candle} from '../types/index.ts'

export type ChartDiagnostic = (message: string, details?: unknown) => void
const fields = ['open', 'high', 'low', 'close', 'volume'] as const

function numeric(value: unknown): number {
  return typeof value === 'number' || (typeof value === 'string' && value.trim() !== '') ? Number(value) : NaN
}

/** Runtime validation: TypeScript types alone do not validate exchange/JSON values. */
export function normalizeCandles(input: readonly unknown[], warn: ChartDiagnostic): Candle[] {
  const unique = new Map<number, Candle>()
  let invalid = 0, duplicates = 0, milliseconds = 0
  for (const item of input) {
    if (!item || typeof item !== 'object') { invalid++; continue }
    const raw = item as Record<string, unknown>
    let time = numeric(raw.time)
    // API uses UTC UNIX seconds. Accept exact millisecond timestamps defensively.
    if (time >= 1e12) { time /= 1000; milliseconds++ }
    const [open, high, low, close, volume] = fields.map(key => numeric(raw[key]))
    if (!Number.isSafeInteger(time) || time <= 0 || time >= 1e11 ||
        ![open, high, low, close, volume].every(Number.isFinite) ||
        Math.min(open, high, low, close) <= 0 || volume < 0 ||
        high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
      invalid++; continue
    }
    if (unique.has(time)) duplicates++
    unique.set(time, {time, open, high, low, close, volume})
  }
  if (invalid) warn('Rejected invalid OHLCV rows', {count: invalid, received: input.length})
  if (duplicates) warn('Deduplicated candle timestamps (last valid row wins)', {count: duplicates})
  if (milliseconds) warn('Converted millisecond candle timestamps to UTC seconds', {count: milliseconds})
  return [...unique.values()].sort((a, b) => a.time - b.time)
}

export function sameCandle(a: Candle, b: Candle): boolean {
  return a.time === b.time && fields.every(key => a[key] === b[key])
}

export interface CandlePlan {
  kind: 'initial' | 'incremental' | 'replace' | 'noop' | 'stale'
  data: Candle[]
  updates: Candle[]
}

/** Retain earlier displayed bars when the server's 1,000-bar rolling window advances. */
export function reconcileCandles(previous: Candle[], incoming: Candle[], maxBars = 20000): CandlePlan {
  if (!incoming.length) return {kind: 'noop', data: previous, updates: []}
  if (!previous.length) return {kind: 'initial', data: incoming.slice(-maxBars), updates: []}
  const last = previous[previous.length - 1]
  if (incoming[incoming.length - 1].time < last.time) return {kind: 'stale', data: previous, updates: []}
  const existing = new Map(previous.map(c => [c.time, c]))
  let replace = false
  const updates: Candle[] = []
  for (const candle of incoming) {
    const old = existing.get(candle.time)
    if (old && sameCandle(old, candle)) continue
    if (candle.time < last.time) replace = true // Prepend/backfill or historical correction.
    else updates.push(candle)
    existing.set(candle.time, candle)
  }
  if (!replace && !updates.length) return {kind: 'noop', data: previous, updates: []}
  let data = [...existing.values()].sort((a, b) => a.time - b.time)
  if (data.length > maxBars) { data = data.slice(-maxBars); replace = true }
  return {kind: replace ? 'replace' : 'incremental', data, updates}
}

export function emaData(candles: Candle[], period: number): {time: number; value: number}[] {
  if (!candles.length) return []
  let value = candles[0].close
  return candles.map((candle, index) => {
    if (index) value += (candle.close - value) * 2 / (period + 1)
    return {time: candle.time, value}
  }).slice(period - 1)
}

/** Keep logical zoom/scroll anchored to the same timestamp after a backfill/prune. */
export function rebaseRange(range: {from: number; to: number}, previous: Candle[], next: Candle[]) {
  const index = Math.max(0, Math.min(previous.length - 1, Math.floor(range.from)))
  const anchor = previous[index]
  const nextIndex = anchor ? next.findIndex(c => c.time === anchor.time) : -1
  const shift = nextIndex >= 0 ? nextIndex - index : next.length - previous.length
  return {from: range.from + shift, to: range.to + shift}
}
