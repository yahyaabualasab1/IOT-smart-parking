import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './app'
import type { Overview, Role, Session } from './types'

const token = 'synthetic-test-token-used-only-by-the-unit-suite'
const at = '2026-11-28T08:40:00Z'
const visit: Session = {
  id: 'example-session', vehicle_id: 1, space_id: 'P2', status: 'COMPLETED',
  authorized_at: at, entry_at: at, exit_at: '2026-11-28T09:41:05Z',
  parking_duration: 3665, fee: '12.50',
}

function snapshot(): Overview {
  return {
    spaces: [
      { id: 'P1', sensor_status: 'EMPTY', available: true, logical_status: 'AVAILABLE', reserved: false, reason: 'AVAILABLE' },
      { id: 'P2', sensor_status: 'EMPTY', available: false, logical_status: 'RESERVED', reserved: true, reason: 'RESERVED' },
      { id: 'P3', sensor_status: 'OCCUPIED', available: false, logical_status: 'OCCUPIED', reserved: false, reason: 'SENSOR_OCCUPIED' },
      { id: 'P4', sensor_status: 'UNKNOWN', available: false, logical_status: 'BLOCKED', reserved: false, reason: 'SENSOR_STALE' },
    ].map(space => ({
      ...space, operational_status: 'ACTIVE', last_seen_at: at, session: space.id === 'P2'
        ? { ...visit, status: 'PENDING_ENTRY', plate_number: 'AB1234', entry_at: null, exit_at: null } : null,
    })) as Overview['spaces'],
    gates: [{ id: 'entrance', logical_state: 'CLOSED', pending: null, acknowledgement: null, updated_at: null }],
    devices: [
      { id: 'backend', state: 'online', last_seen_at: null, evidence: 'service' },
      { id: 'gate-01', state: 'offline', last_seen_at: at, evidence: 'heartbeat' },
      { id: 'cam-exit-01', state: 'unknown', last_seen_at: at, evidence: 'capture' },
    ],
    activity: [{ id: 'capture:1', kind: 'Image received', subject: 'Entrance camera', detail: null, at }],
    active_sessions: 1, gate_details_allowed: true, environment: 'development', device_mode: 'simulated',
  }
}

class MockSocket {
  static instances: MockSocket[] = []
  readyState = 0
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  send = vi.fn()
  constructor() { MockSocket.instances.push(this) }
  close() { this.drop(1000) }
  drop(code: number) { this.readyState = 3; this.onclose?.({ code }) }
  receive(type: string) {
    if (this.readyState === 0) { this.readyState = 1; this.onopen?.() }
    this.onmessage?.({ data: JSON.stringify({ type }) })
  }
}

let data: Overview
let role: Role
let overviewStatus: number
const fetchMock = vi.fn(async (url: string) => {
  if (url.endsWith('/auth/me')) return Response.json({ name: 'test-user', role })
  if (url.endsWith('/overview')) return Response.json(data, { status: overviewStatus })
  if (url.endsWith('/vehicles')) return Response.json([{ id: 1, plate_number: 'AB1234', created_at: at }])
  if (url.endsWith('/sessions')) return Response.json([visit])
  if (url.endsWith('/exceptions')) return Response.json([])
  return Response.json({}, { status: 404 })
})

function open(path: string) { return render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>) }
function signIn() {
  fireEvent.change(screen.getByLabelText(/Access token/, { selector: 'input' }), { target: { value: token } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

beforeEach(() => {
  data = snapshot()
  role = 'admin'
  overviewStatus = 200
  MockSocket.instances = []
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('WebSocket', MockSocket)
})

describe('Smart Parking dashboard', () => {
  it('protects routes, authenticates with the backend, and logs out', async () => {
    open('/parking?space=P2')
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeVisible()
    expect(fetchMock).not.toHaveBeenCalled()
    signIn()
    expect(await screen.findByRole('heading', { name: 'Parking spaces' })).toBeVisible()
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/me', expect.objectContaining({
      headers: expect.objectContaining({ Authorization: `Bearer ${token}` }),
    }))
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
  })

  it('renders a physically empty reserved bay and its session separately', async () => {
    open('/parking?space=P2')
    signIn()
    expect(await screen.findByRole('link', { name: 'P2, Reserved. Sensor Empty' })).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('link', { name: 'P3, Occupied. Sensor Occupied' })).toBeVisible()
    expect(screen.getByText('AB1234')).toBeVisible()
    expect(screen.getByText('Not reported')).toBeVisible()
  })

  it('shows API failures and lets the operator retry', async () => {
    overviewStatus = 503
    open('/')
    signIn()
    expect(await screen.findByRole('alert')).toHaveTextContent('The backend could not complete this request.')
    overviewStatus = 200
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'Parking map' })).toBeVisible()
  })

  it('shows the USB report separately from historical commands', async () => {
    data.gates[0].controller_state = 'OPEN'
    Object.assign(data.devices[1], { probe: 'usb', state: 'online' })
    open('/gates')
    signIn()
    expect(await screen.findByText('Open')).toBeVisible()
    expect(screen.getByText('Last USB response')).toBeVisible()
    expect(screen.getByText('Backend command state')).toBeVisible()
  })

  it('shows offline devices and does not infer camera connectivity from a capture', async () => {
    open('/devices')
    signIn()
    const gate = (await screen.findByText('ESP32-GATE')).closest('li')!
    expect(within(gate).getByText('Offline')).toBeVisible()
    const camera = screen.getByText('Exit ESP32-CAM').closest('li')!
    expect(within(camera).getByText('Unknown')).toBeVisible()
    expect(within(camera).getByText(/Last capture.*Connection untracked/)).toBeVisible()
    expect(screen.getByText('Simulated devices')).toBeVisible()
  })

  it('authenticates the socket, reloads REST data on updates, and falls back after disconnect', async () => {
    open('/')
    signIn()
    await screen.findByRole('link', { name: 'P1, Available. Sensor Empty' })
    const socket = MockSocket.instances.at(-1)!
    await act(async () => socket.receive('ready'))
    expect(socket.send).toHaveBeenCalledWith(JSON.stringify({ token }))
    expect(await screen.findByText('Live updates')).toBeVisible()
    data.spaces[0] = { ...data.spaces[0], sensor_status: 'OCCUPIED', logical_status: 'OCCUPIED', available: false }
    await act(async () => socket.receive('refresh'))
    expect(await screen.findByRole('link', { name: 'P1, Occupied. Sensor Occupied' })).toBeVisible()
    await act(async () => socket.drop(1006))
    expect(screen.getByText('Polling')).toBeVisible()
  })

  it('does not expose exception review to viewers or request its API', async () => {
    role = 'viewer'
    data.gate_details_allowed = false
    open('/sessions/exceptions')
    signIn()
    expect(await screen.findByRole('heading', { name: 'Parking sessions' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Review exceptions' })).not.toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith('/exceptions'))).toBe(false)
  })

  it('shows the shekel tariff and the recorded amount without recalculating history', async () => {
    data.tiered_ils = true
    open('/sessions')
    signIn()
    expect(await screen.findByText(/2 hrs ₪7/)).toBeVisible()
    expect(await screen.findByText('₪12.50')).toBeVisible()
  })

  it('shows server-provided fee and duration and filters plate records', async () => {
    open('/sessions')
    signIn()
    const table = await screen.findByRole('table')
    expect(within(table).getByText('AB1234')).toBeVisible()
    expect(within(table).getByText('1h 1m 5s')).toBeVisible()
    expect(within(table).getByText('12.50')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Review exceptions' })).toBeVisible()
    fireEvent.change(screen.getByLabelText('Search plate'), { target: { value: 'no match' } })
    expect(screen.getByText('No sessions match these filters')).toBeVisible()
  })

  it('clears the in-memory session if REST rejects the credential', async () => {
    overviewStatus = 401
    open('/')
    signIn()
    expect(await screen.findByText('Your session ended. Sign in with a valid access token.')).toBeVisible()
    expect(screen.queryByRole('navigation', { name: 'Main navigation' })).not.toBeInTheDocument()
  })
})
