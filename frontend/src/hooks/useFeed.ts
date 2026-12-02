import {useEffect, useRef, useState} from 'react'
import {token} from '../services/api'
import type {Account, Analysis, Status} from '../types'

export interface Feed {status: Status; account: Account; analyses: Analysis[]}
export function useFeed(onData: (data: Feed) => void, revision: number) {
  const [connected, setConnected] = useState(false)
  const callback = useRef(onData)
  callback.current = onData
  useEffect(() => {
    let stopped = false, socket: WebSocket | undefined, timer: ReturnType<typeof setTimeout>, attempts = 0
    const connect = () => {
      if (stopped) return
      const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`)
      socket = ws
      ws.onopen = () => { if (stopped) { ws.close(); return }; attempts = 0; setConnected(true); if (token()) ws.send(JSON.stringify({token: token()})) }
      ws.onmessage = event => { if (stopped) return; try { const data = JSON.parse(event.data); if (data.type === 'update') callback.current(data) } catch (error) { console.warn('[Dashboard feed] Invalid update', error) } }
      ws.onerror = () => ws.close()
      ws.onclose = () => { if (!stopped) { setConnected(false); timer = setTimeout(connect, Math.min(30000, 1000 * 2 ** attempts++)) } }
    }
    connect()
    const heartbeat = setInterval(() => { if (socket?.readyState === WebSocket.OPEN) socket.send('ping') }, 20000)
    return () => {
      stopped = true; clearTimeout(timer); clearInterval(heartbeat)
      if (socket) { socket.onopen = null; socket.onmessage = null; socket.onerror = null; socket.onclose = null; socket.close() }
    }
  }, [revision])
  return connected
}
