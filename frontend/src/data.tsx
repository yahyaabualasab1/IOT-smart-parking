import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, dashboardSocketUrl, get } from './api'
import { useAuth } from './auth'
import type { Overview } from './types'

type Mode = 'connecting' | 'live' | 'polling'
type Live = { mode: Mode; revision: number; refresh: () => void }
type Resource<T> = { data?: T; error?: ApiError; busy: boolean; updatedAt?: number; refresh: () => void }
const LiveContext = createContext<Live | null>(null)
const OverviewContext = createContext<Resource<Overview> | null>(null)

function useLiveTransport(token: string, signOut: (notice?: string) => void): Live {
  const [mode, setMode] = useState<Mode>('connecting')
  const [revision, advance] = useState(0)
  const refresh = useCallback(() => advance(value => value + 1), [])

  useEffect(() => {
    let stopped = false
    let socket: WebSocket | undefined
    let retry: ReturnType<typeof setTimeout> | undefined
    let deadline: ReturnType<typeof setTimeout> | undefined
    let delay = 1000
    const connect = () => {
      if (stopped) return
      const reconnect = () => {
        if (stopped) return
        setMode('polling')
        retry = setTimeout(connect, delay)
        delay = Math.min(delay * 2, 15000)
      }
      try { socket = new WebSocket(dashboardSocketUrl()) }
      catch { reconnect(); return }
      const current = socket
      deadline = setTimeout(() => current.close(), 7000)
      current.onopen = () => {
        if (!stopped) current.send(JSON.stringify({ token }))
      }
      current.onmessage = event => {
        if (stopped) return
        try {
          const payload = JSON.parse(String(event.data))
          if (payload.type === 'ready') {
            clearTimeout(deadline)
            delay = 1000
            setMode('live')
            refresh()
          } else if (payload.type === 'refresh') refresh()
        } catch { /* Ignore invalid server notifications. */ }
      }
      current.onerror = () => { if (current.readyState < 2) current.close() }
      current.onclose = event => {
        clearTimeout(deadline)
        if (stopped) return
        if (event.code === 4401 || event.code === 4403) signOut('Dashboard access ended. Sign in again.')
        else reconnect()
      }
    }
    connect()
    window.addEventListener('focus', refresh)
    return () => {
      stopped = true
      clearTimeout(retry)
      clearTimeout(deadline)
      socket?.close()
      window.removeEventListener('focus', refresh)
    }
  }, [token, refresh, signOut])

  useEffect(() => {
    const ticker = setInterval(refresh, mode === 'live' ? 15000 : 5000)
    return () => clearInterval(ticker)
  }, [mode, refresh])
  return { mode, revision, refresh }
}

function OverviewProvider({ children }: { children: ReactNode }) {
  const overview = useResource<Overview>('/api/v1/dashboard/overview')
  return <OverviewContext.Provider value={overview}>{children}</OverviewContext.Provider>
}

export function DashboardData({ children }: { children: ReactNode }) {
  const { credential, signOut } = useAuth()
  const live = useLiveTransport(credential?.token ?? '', signOut)
  return <LiveContext.Provider value={live}><OverviewProvider>{children}</OverviewProvider></LiveContext.Provider>
}

export function useLive() { return useContext(LiveContext)! }
export function useOverview() { return useContext(OverviewContext)! }

export function useResource<T>(path: string | null): Resource<T> {
  const { credential, signOut } = useAuth()
  const { revision } = useLive()
  const token = credential?.token
  const inFlight = useRef<AbortController | null>(null)
  const [state, setState] = useState<Omit<Resource<T>, 'refresh'>>({ busy: path !== null })
  const refresh = useCallback(() => {
    if (!path || !token || inFlight.current) return
    const controller = new AbortController()
    inFlight.current = controller
    setState(previous => ({ ...previous, busy: true }))
    void get<T>(path, token, controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ data, busy: false, updatedAt: Date.now() })
    }).catch((error: ApiError) => {
      if (controller.signal.aborted) return
      if (error.status === 401) signOut('Your session ended. Sign in with a valid access token.')
      else setState(previous => ({ ...previous, busy: false, error }))
    }).finally(() => {
      if (inFlight.current === controller) inFlight.current = null
    })
  }, [path, token, signOut])

  useEffect(() => () => {
    inFlight.current?.abort()
    inFlight.current = null
  }, [refresh])
  useEffect(refresh, [refresh, revision])
  return { ...state, refresh }
}
