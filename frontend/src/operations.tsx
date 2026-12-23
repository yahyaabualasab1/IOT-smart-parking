import {
  Activity as ActivityIcon, ArrowDown, ArrowDownToLine, ArrowUpFromLine, Ban, Bookmark, CarFront, CircleAlert,
  CircleCheck, CircleMinus, Clock3, Grid2X2, Radio, RefreshCw, ScanLine, Server, Video, Wifi,
} from 'lucide-react'
import { Link } from 'react-router'
import type { ReactNode } from 'react'
import { useLive, useOverview } from './data'
import type { Activity, Device, Gate, Overview, Space } from './types'

export const labels: Record<string, string> = {
  AVAILABLE: 'Available', OCCUPIED: 'Occupied', RESERVED: 'Reserved', BLOCKED: 'Blocked',
  EMPTY: 'Empty', UNKNOWN: 'Unknown', ACTIVE: 'Active', CLOSED: 'Closed', OPEN: 'Open',
  PENDING_ENTRY: 'Pending entry', PENDING_EXIT: 'Pending exit', COMPLETED: 'Completed',
  EXCEPTION: 'Exception', CANCELLED: 'Cancelled', ACKNOWLEDGED: 'Acknowledged', REJECTED: 'Rejected',
  SENSOR_OFFLINE: 'Sensor offline', SENSOR_STALE: 'Sensor reading stale', SENSOR_UNKNOWN: 'Sensor state unknown',
  SENSOR_OCCUPIED: 'Sensor reports occupied', OPERATIONALLY_UNAVAILABLE: 'Space out of operation',
  AWAITING_EMPTY_CONFIRMATION: 'Waiting for a fresh empty reading',
  online: 'Online', offline: 'Offline', unknown: 'Unknown', stale: 'Stale',
}
export const label = (value: string) => labels[value] ?? value.replaceAll('_', ' ').toLowerCase()

const clock = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
const date = new Intl.DateTimeFormat('en-GB', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
export const time = (value: string | number | null | undefined, short = false) =>
  value ? (short ? clock : date).format(new Date(value)) : '—'

const stateClass: Record<string, string> = {
  AVAILABLE: 'ok', OCCUPIED: 'bad', RESERVED: 'warn', BLOCKED: 'neutral', online: 'ok', offline: 'bad',
  stale: 'warn', unknown: 'neutral', OPEN: 'warn', CLOSED: 'info', ACTIVE: 'ok', COMPLETED: 'info',
  PENDING_ENTRY: 'warn', PENDING_EXIT: 'warn', EXCEPTION: 'bad', CANCELLED: 'neutral',
}
export function Status({ value }: { value: string }) {
  return <span className={`status status--${stateClass[value] ?? 'neutral'}`}>{label(value)}</span>
}

export function PageHeader({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return <header className="page-heading">
    <div><h1>{title}</h1><p>{description}</p></div>
    {children && <div className="heading-actions">{children}</div>}
  </header>
}

export function Refresh() {
  const { refresh } = useLive()
  const { busy, updatedAt } = useOverview()
  return <>
    {updatedAt && <span className="update-label">Updated <time>{time(updatedAt, true)}</time></span>}
    <button className="button" onClick={refresh} disabled={busy} aria-busy={busy}>
      <RefreshCw size={16} aria-hidden="true" /> Refresh
    </button>
  </>
}

export function PanelHead({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="panel-head"><h2>{title}</h2>{children}</div>
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><p>{title}</p>{children && <div>{children}</div>}</div>
}

export function LoadState({ error, busy, refresh }: { error?: Error; busy: boolean; refresh: () => void }) {
  if (error) return <section className="panel empty" role="alert">
    <CircleAlert size={22} aria-hidden="true" />
    <p>{error.message}</p><button className="button" onClick={refresh} disabled={busy}>{busy ? 'Retrying…' : 'Try again'}</button>
  </section>
  return <div className="loading-layout" role="status" aria-label="Loading parking data">
    <div className="skeleton skeleton--summary" /><div className="skeleton skeleton--body" />
  </div>
}

const bayIcon = { AVAILABLE: CircleCheck, OCCUPIED: CarFront, RESERVED: Bookmark, BLOCKED: CircleMinus }
export function ParkingMap({ spaces, selected }: { spaces: Space[]; selected?: string }) {
  return <section className="panel map-panel">
    <PanelHead title="Parking map"><span className="small-description">{spaces.length} marked spaces</span></PanelHead>
    {spaces.length === 0 ? <Empty title="No spaces reported">Check that the backend database has been seeded.</Empty> :
      <div className="parking-plan" aria-label="Parking space diagram">
        <div className="plan-edge" aria-hidden="true">
          <span><ArrowDownToLine size={14} /> Entrance</span><span>Exit <ArrowUpFromLine size={14} /></span>
        </div>
        <div className="bays">
          {spaces.map(space => {
            const Icon = bayIcon[space.logical_status] ?? Ban
            return <Link className={`bay bay--${stateClass[space.logical_status]}`} key={space.id}
              to={`/parking?space=${encodeURIComponent(space.id)}`} aria-current={space.id === selected ? 'true' : undefined}
              aria-label={`${space.id}, ${label(space.logical_status)}. Sensor ${label(space.sensor_status)}`}>
              <span className="bay-number">{space.id}</span>
              <Icon className="bay-icon" size={26} strokeWidth={1.55} aria-hidden="true" />
              <span className="bay-state">{label(space.logical_status)}</span>
              <span className="bay-sensor">Sensor {label(space.sensor_status).toLowerCase()}</span>
            </Link>
          })}
        </div>
        <div className="drive-lane" aria-hidden="true"><span /><ArrowDown size={17} /><span /></div>
      </div>}
    <div className="map-legend">
      {Object.entries(bayIcon).map(([state, Icon]) =>
        <span key={state} className={`legend--${stateClass[state]}`}><Icon size={15} aria-hidden="true" />{label(state)}</span>)}
    </div>
  </section>
}

export function Stats({ overview }: { overview: Overview }) {
  const count = (status: Space['logical_status']) => overview.spaces.filter(space => space.logical_status === status).length
  const metrics = [
    { name: 'Total spaces', value: overview.spaces.length, Icon: Grid2X2, state: 'info' },
    { name: 'Available', value: count('AVAILABLE'), Icon: CircleCheck, state: 'ok' },
    { name: 'Occupied', value: count('OCCUPIED'), Icon: CarFront, state: 'bad' },
    { name: 'Reserved', value: count('RESERVED'), Icon: Bookmark, state: 'warn' },
    { name: 'Blocked', value: count('BLOCKED'), Icon: CircleMinus, state: 'neutral' },
    { name: 'Active sessions', value: overview.active_sessions, Icon: Clock3, state: 'info' },
  ]
  return <dl className="stats panel" aria-label="Parking totals">
    {metrics.map(({ name, value, Icon, state }) => <div key={name} className={`stat legend--${state}`}>
      <dt><Icon size={16} aria-hidden="true" />{name}</dt><dd>{value}</dd>
    </div>)}
  </dl>
}

export function Fields({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="fields">{rows.map(([title, value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}</dl>
}

export function gateTitle(id: string) { return id === 'entrance' ? 'Entrance' : 'Exit' }

export function GateRows({ gates, allowed, device, compact, stale }: { stale?: boolean; gates: Gate[]; allowed: boolean; device?: Device; compact?: boolean }) {
  if (!gates.length) return <Empty title="No gates returned">Check the backend migration.</Empty>
  return <div className={compact ? 'gate-list' : 'gate-grid'}>
    {gates.map(gate => {
      const Icon = gate.id === 'entrance' ? ArrowDownToLine : ArrowUpFromLine
      const monitored = gate.controller_state != null
      const position = monitored && stale ? 'UNKNOWN' : gate.controller_state ?? gate.logical_state
      const commands: [string, ReactNode][] = [
        ['Pending command', gate.pending ? `${label(gate.pending.action)} until ${time(gate.pending.expires_at, true)}` : 'None'],
        ['Last acknowledgement', gate.acknowledgement ? `${label(gate.acknowledgement.action)} at ${time(gate.acknowledgement.at, true)}` : 'None recorded'],
      ]
      const rows = allowed ? commands : []
      if (!compact && monitored) rows.push(['Backend command state', label(gate.logical_state)])
      if (!compact && allowed) rows.push(['Last recorded command event', time(gate.updated_at)])
      if (!compact) rows.push(['Controller connection', <Status value={stale ? 'stale' : device?.state ?? 'unknown'} />],
                             [monitored ? 'Last USB response' : 'Last heartbeat', time(device?.last_seen_at, monitored)])
      return <section className={compact ? 'gate-record' : 'gate-record panel'} key={gate.id}>
        <div className="gate-line"><h3><Icon size={18} aria-hidden="true" />{gateTitle(gate.id)} gate</h3><Status value={position} /></div>
        {!compact && <p className="small-description">{monitored ? 'USB controller report' : 'Commanded position'}. Physical position is unverified.</p>}
        {rows.length > 0 && <Fields rows={rows} />}
        {!allowed && <p className="small-description">Command details require an operator or administrator.</p>}
      </section>
    })}
  </div>
}

export const deviceNames: Record<string, string> = {
  'backend': 'Backend', broker: 'MQTT broker', 'park-01': 'ESP32-PARK', 'gate-01': 'ESP32-GATE',
  'cam-entrance-01': 'Entrance ESP32-CAM', 'cam-exit-01': 'Exit ESP32-CAM',
}

const deviceIcons = { service: Server, broker: Wifi, heartbeat: Radio, capture: Video }
export function DeviceRows({ devices, compact = false, stale = false, backendOffline = false }:
  { devices: Device[]; compact?: boolean; stale?: boolean; backendOffline?: boolean }) {
  if (!devices.length) return <Empty title="No device evidence yet">Check the backend and the local broker.</Empty>
  return <ul className="device-list">
    {devices.map(device => {
      const Icon = deviceIcons[device.evidence]
      const state = device.id === 'backend' && backendOffline ? 'offline'
        : stale && device.state === 'online' ? 'stale' : device.state
      return <li key={device.id}>
        <Icon size={18} aria-hidden="true" />
        <div><strong>{deviceNames[device.id] ?? device.id}</strong>
          {!compact && <small>{device.probe === 'http' ? 'Last camera response ' + time(device.last_seen_at, true)
            : device.probe === 'usb' ? 'Last USB response ' + time(device.last_seen_at, true)
            : device.evidence === 'capture'
            ? `Last capture ${time(device.last_seen_at)}. Connection untracked.`
            : device.evidence === 'heartbeat' ? `Last heartbeat ${time(device.last_seen_at)}`
            : device.evidence === 'broker' ? 'Backend MQTT connection' : 'Dashboard API'}</small>}
        </div><Status value={state} />
      </li>
    })}
  </ul>
}

export function ActivityList({ events }: { events: Activity[] }) {
  if (!events.length) return <Empty title="No activity recorded">Events appear here after a capture, sensor update, or parking session.</Empty>
  return <ul className="activity-list">
    {events.map(event => {
      const Icon = event.kind === 'Image received' ? ScanLine : event.kind.startsWith('Sensor') ? Radio : ActivityIcon
      return <li key={event.id}>
        <Icon size={17} aria-hidden="true" />
        <div><strong>{event.kind}</strong><small>{event.subject}{event.detail ? ` / ${event.detail}` : ''}</small></div>
        <time dateTime={event.at}>{time(event.at, true)}</time>
      </li>
    })}
  </ul>
}
