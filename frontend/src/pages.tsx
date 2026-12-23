import { Link, Navigate, useSearchParams } from 'react-router'
import type { ReactNode } from 'react'
import { useAuth } from './auth'
import { useOverview, useResource } from './data'
import {
  ActivityList, DeviceRows, Empty, Fields, GateRows, LoadState, PageHeader, PanelHead, ParkingMap,
  Refresh, Stats, Status, label, time,
} from './operations'
import type { Activity, Overview, Session, SessionStatus, Vehicle } from './types'

function OverviewPage({ title, description, children }: {
  title: string; description: string; children: (data: Overview, stale: boolean) => ReactNode
}) {
  const overview = useOverview()
  return <>
    <PageHeader title={title} description={description}><Refresh /></PageHeader>
    {overview.data ? children(overview.data, Boolean(overview.error)) : <LoadState {...overview} />}
  </>
}

export function Dashboard() {
  return <OverviewPage title="Parking overview" description="Spaces, gate commands, and controller status in one view.">
    {(data, stale) => <>
      <Stats overview={data} />
      <div className="dashboard-grid">
        <ParkingMap spaces={data.spaces} />
        <section className="panel">
          <PanelHead title="Gate monitoring"><Link className="text-link" to="/gates">View gates</Link></PanelHead>
          <GateRows stale={stale} gates={data.gates} allowed={data.gate_details_allowed} compact />
          <p className="panel-note">{data.gates.some(g => g.controller_state != null) ? 'USB controller reports.' : 'Commanded positions.'} Physical positions are unverified.</p>
        </section>
        <section className="panel">
          <PanelHead title="Recent activity"><span className="small-description">Backend records</span></PanelHead>
          <ActivityList events={activityPreview(data.activity)} />
        </section>
        <section className="panel">
          <PanelHead title="Device status"><Link className="text-link" to="/devices">View devices</Link></PanelHead>
          <DeviceRows devices={data.devices} compact stale={stale} />
        </section>
      </div>
    </>}
  </OverviewPage>
}

function activityPreview(events: Activity[]) {
  // Periodic sensor readings can replace several timestamps every second.
  // Keep camera and session events in the preview alongside the latest observations.
  const isReading = (event: Activity) => event.kind.startsWith('Sensor reported')
  const records = events.filter(event => !isReading(event)).slice(0, 4)
  const readings = events.filter(isReading).slice(0, 5 - records.length)
  return [...records, ...readings].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
}

export function Parking() {
  const [params] = useSearchParams()
  const requested = params.get('space')
  return <OverviewPage title="Parking spaces" description="Check logical availability, sensor evidence, and space assignments.">
    {data => {
      const selected = data.spaces.find(space => space.id === requested) ?? data.spaces[0]
      return <div className="dashboard-grid">
        <ParkingMap spaces={data.spaces} selected={selected?.id} />
        <section className="panel space-details">
          <PanelHead title={selected ? `Space ${selected.id}` : 'Space details'}>
            {selected && <Status value={selected.logical_status} />}
          </PanelHead>
          {selected ? <>
            <Fields rows={[
              ['Sensor state', label(selected.sensor_status)],
              ['Availability reason', label(selected.reason)],
              ['Last sensor update', time(selected.last_seen_at)],
              ['Distance', selected.distance_cm == null ? 'Not reported' : `${selected.distance_cm} cm`],
            ]} />
            <div className="space-session">
              <h3>Assigned session</h3>
              {selected.session ? <>
                <div className="gate-line"><strong className="measured">{selected.session.plate_number}</strong>
                  <Status value={selected.session.status} /></div>
                <Fields rows={[['Reserved at', time(selected.session.authorized_at)], ['Entry confirmed', time(selected.session.entry_at)]]} />
                <Link className="text-link" to={`/sessions?space=${selected.id}&q=${encodeURIComponent(selected.session.plate_number)}`}>View session records</Link>
              </> : <p className="small-description">No open session is assigned to this space.</p>}
            </div>
          </> : <Empty title="No space to inspect">Seed the isolated backend database first.</Empty>}
        </section>
      </div>
    }}
  </OverviewPage>
}

export function Gates() {
  return <OverviewPage title="Gate monitoring" description="Logical commands and acknowledgements for the entrance and exit.">
    {(data, stale) => <GateRows stale={stale} gates={data.gates} allowed={data.gate_details_allowed}
      device={data.devices.find(device => device.id === 'gate-01')} />}
  </OverviewPage>
}

export function Devices() {
  const { error } = useOverview()
  return <OverviewPage title="Device monitoring" description="Connection evidence and latest observations from the backend.">
    {(data, stale) => <section className="panel">
      <PanelHead title="System connections">
        <span className="environment-tag">{data.device_mode === 'unknown' ? 'Device mode unverified'
          : data.device_mode === 'simulated' ? 'Simulated devices' : 'Configured as physical'}</span>
      </PanelHead>
      <DeviceRows devices={data.devices} stale={stale}
        backendOffline={error?.status === 0 || error?.status === 502 || error?.status === 503} />
    </section>}
  </OverviewPage>
}

const sessionStates: SessionStatus[] = ['PENDING_ENTRY', 'ACTIVE', 'PENDING_EXIT', 'COMPLETED', 'CANCELLED', 'EXCEPTION']
const normalizeQuery = (value: string) => value.trim().toUpperCase().replace(/[\s-]/g, '')

function duration(seconds: number | null) {
  if (seconds === null) return '—'
  const hours = Math.floor(seconds / 3600), minutes = Math.floor(seconds / 60) % 60
  return [hours ? `${hours}h` : '', minutes ? `${minutes}m` : '', `${seconds % 60}s`].filter(Boolean).join(' ')
}

function useFilters() {
  const [params, setParams] = useSearchParams()
  function set(name: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    setParams(next, { replace: true })
  }
  return { params, set, reset: () => setParams(new URLSearchParams(), { replace: true }) }
}

function SearchField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <label className="filter-field"><span>Search plate</span>
    <input type="search" placeholder="AB1234" value={value} onChange={event => onChange(event.target.value)} /></label>
}

export function Sessions({ review = false }: { review?: boolean }) {
  const isAdmin = useAuth().credential?.identity.role === 'admin'
  if (review && !isAdmin) return <Navigate to="/sessions" replace />
  return <SessionRecords key={String(review)} review={review} isAdmin={isAdmin} />
}

function SessionRecords({ review, isAdmin }: { review: boolean; isAdmin: boolean }) {
  const tiered = useOverview().data?.tiered_ils
  const sessions = useResource<Session[]>(review ? '/api/v1/admin/exceptions' : '/api/v1/sessions')
  const vehicles = useResource<Vehicle[]>('/api/v1/vehicles')
  const { params, set, reset } = useFilters()
  const q = params.get('q') ?? '', status = params.get('status') ?? '', space = params.get('space') ?? ''
  const plates = new Map(vehicles.data?.map(vehicle => [vehicle.id, vehicle.plate_number]))
  const rows = (sessions.data ?? []).filter(row =>
    (!q || normalizeQuery(plates.get(row.vehicle_id) ?? '').includes(normalizeQuery(q))) &&
    (!status || row.status === status) && (!space || row.space_id === space)).slice().reverse()
  const error = sessions.error ?? vehicles.error
  const refresh = () => { sessions.refresh(); vehicles.refresh() }
  const headings = ['Plate', 'Space', 'Status', 'Entry', 'Exit', 'Duration', 'Fee', ...(review ? ['Exception reported'] : [])]
  return <>
    <PageHeader title={review ? 'Session exceptions' : 'Parking sessions'}
      description={review ? 'Administrator view of sessions that need reconciliation.' : tiered
        ? 'Each started hour counts in full. 1 hr ₪5 · 2 hrs ₪7 · 3 hrs ₪12 · +₪5 per additional hour.'
        : 'Current and past visits, with duration and fees recorded by the backend.'}>
      {review ? <Link className="button" to="/sessions">All sessions</Link>
        : isAdmin && <Link className="button" to="/sessions/exceptions">Review exceptions</Link>}
      <Refresh />
    </PageHeader>
    {sessions.data && vehicles.data ? <section className="panel records">
      <div className="filter-bar">
        <SearchField value={q} onChange={value => set('q', value)} />
        {!review && <label className="filter-field"><span>Session status</span>
          <select value={status} onChange={event => set('status', event.target.value)}>
            <option value="">All statuses</option>
            {sessionStates.map(state => <option key={state} value={state}>{label(state)}</option>)}
          </select></label>}
        <label className="filter-field"><span>Parking space</span>
          <select value={space} onChange={event => set('space', event.target.value)}>
            <option value="">All spaces</option>
            {[...new Set(sessions.data.map(row => row.space_id))].sort().map(id => <option key={id}>{id}</option>)}
          </select></label>
        <p className="result-count">{rows.length} {rows.length === 1 ? 'session' : 'sessions'}</p>
      </div>
      {error && <p className="inline-alert" role="status">{error.message} Showing the last received records.</p>}
      {rows.length ? <table className="records-table">
        <thead><tr>{headings.map(title => <th scope="col" key={title}>{title}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}>
          <td data-label="Plate"><strong className="measured">{plates.get(row.vehicle_id) ?? 'Unavailable'}</strong></td>
          <td data-label="Space"><Link className="text-link" to={`/parking?space=${row.space_id}`}>{row.space_id}</Link></td>
          <td data-label="Status"><Status value={row.status} /></td>
          <td data-label="Entry">{time(row.entry_at)}</td>
          <td data-label="Exit">{time(row.exit_at)}</td>
          <td data-label="Duration" className="measured">{duration(row.parking_duration)}</td>
          <td data-label="Fee" className="measured">{row.fee == null ? '—' : tiered ? `₪${row.fee.replace(/\.00$/, '')}` : row.fee}</td>
          {review && <td data-label="Exception reported">{time(row.exception_at)}</td>}
        </tr>)}</tbody>
      </table> : <Empty title={sessions.data.length ? 'No sessions match these filters' : review ? 'No exceptions recorded' : 'No parking sessions yet'}>
        {sessions.data.length ? <button className="button" onClick={reset}>Clear filters</button>
          : review ? <Link className="text-link" to="/sessions">View all sessions</Link> : 'Sessions appear after a space is reserved.'}
      </Empty>}
    </section> : <LoadState error={error} busy={sessions.busy || vehicles.busy} refresh={refresh} />}
  </>
}

export function Vehicles() {
  const vehicles = useResource<Vehicle[]>('/api/v1/vehicles')
  const sessions = useResource<Session[]>('/api/v1/sessions')
  const { params, set, reset } = useFilters()
  const q = params.get('q') ?? ''
  const matching = (vehicles.data ?? []).filter(vehicle => normalizeQuery(vehicle.plate_number).includes(normalizeQuery(q)))
  const latest = new Map(sessions.data?.map(row => [row.vehicle_id, row]))
  const error = vehicles.error ?? sessions.error
  return <>
    <PageHeader title="Vehicles" description="Look up registered plates and their most recent parking session."><Refresh /></PageHeader>
    {vehicles.data && sessions.data ? <section className="panel records">
      <div className="filter-bar"><SearchField value={q} onChange={value => set('q', value)} />
        <p className="result-count">{matching.length} {matching.length === 1 ? 'vehicle' : 'vehicles'}</p></div>
      {error && <p className="inline-alert" role="status">{error.message} Showing the last received records.</p>}
      {matching.length ? <table className="records-table">
        <thead><tr>{['License plate', 'Registered', 'Last space', 'Latest session', 'Records'].map(title =>
          <th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{matching.map(vehicle => {
          const session = latest.get(vehicle.id)
          return <tr key={vehicle.id}>
            <td data-label="License plate"><strong className="measured">{vehicle.plate_number}</strong></td>
            <td data-label="Registered">{time(vehicle.created_at)}</td>
            <td data-label="Last space">{session?.space_id ?? '—'}</td>
            <td data-label="Latest session">{session ? <Status value={session.status} /> : 'None'}</td>
            <td data-label="Records"><Link className="text-link" to={`/sessions?q=${encodeURIComponent(vehicle.plate_number)}`}>View sessions</Link></td>
          </tr>
        })}</tbody>
      </table> : <Empty title={vehicles.data.length ? 'No plate matches your search' : 'No vehicles registered'}>
        {vehicles.data.length ? <button className="button" onClick={reset}>Clear search</button> : 'Vehicles appear when the backend creates a reservation.'}
      </Empty>}
    </section> : <LoadState error={error} busy={vehicles.busy || sessions.busy}
      refresh={() => { vehicles.refresh(); sessions.refresh() }} />}
  </>
}
