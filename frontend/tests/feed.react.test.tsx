import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {afterEach, beforeEach, expect, it, vi} from 'vitest'
import {useFeed} from '../src/hooks/useFeed'

class FakeSocket {
  static OPEN = 1
  static sockets: FakeSocket[] = []
  readyState = 1
  onopen: (() => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  onmessage: ((event: {data: string}) => void) | null = null
  send = vi.fn()
  close = vi.fn(() => {this.readyState = 3})
  constructor(_url: string) {FakeSocket.sockets.push(this)}
}
let root: Root | undefined, host: HTMLDivElement
function FeedHarness({revision = 0, callback}: {revision?: number; callback: () => void}) { useFeed(callback, revision); return null }
async function unmount() {await act(async () => {root?.unmount(); root = undefined})}
beforeEach(() => {
  vi.useFakeTimers(); vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); vi.stubGlobal('WebSocket', FakeSocket)
  FakeSocket.sockets = []; sessionStorage.clear()
  host = document.createElement('div'); document.body.append(host); root = createRoot(host)
})
afterEach(async () => {await unmount(); host.remove(); vi.useRealTimers(); vi.unstubAllGlobals()})

it('detaches WebSocket handlers and cancels heartbeat/reconnect work after unmount', async () => {
  const callback = vi.fn()
  await act(async () => root!.render(<FeedHarness callback={callback}/>))
  const socket = FakeSocket.sockets[0], lateMessage = socket.onmessage!
  await act(async () => socket.onopen!())
  await act(async () => vi.advanceTimersByTime(20000))
  expect(socket.send).toHaveBeenCalledWith('ping')
  await act(async () => socket.onclose!()) // Schedules reconnect.
  await unmount()
  lateMessage({data: JSON.stringify({type: 'update', analyses: []})})
  vi.advanceTimersByTime(60000)
  expect(callback).not.toHaveBeenCalled()
  expect(socket.close).toHaveBeenCalledOnce()
  expect(socket.onmessage).toBeNull()
  expect(socket.onclose).toBeNull()
  expect(FakeSocket.sockets).toHaveLength(1)
})

it('replaces and disposes the old subscription when the connection revision changes', async () => {
  const callback = vi.fn()
  await act(async () => root!.render(<FeedHarness callback={callback}/>))
  const first = FakeSocket.sockets[0]
  await act(async () => root!.render(<FeedHarness revision={1} callback={callback}/>))
  expect(first.close).toHaveBeenCalledOnce()
  expect(first.onmessage).toBeNull()
  expect(FakeSocket.sockets).toHaveLength(2)
  await unmount()
  expect(FakeSocket.sockets[1].close).toHaveBeenCalledOnce()
})
