import { useState, type FormEvent } from 'react'
import { Activity, CircleParking, Eye, EyeOff, KeyRound, LogOut, PlugZap, ShieldAlert, WifiOff } from 'lucide-react'
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { AuthProvider, useAuth } from './auth'
import { DashboardData, useLive, useOverview } from './data'
import { Dashboard, Devices, Gates, Parking, Sessions, Vehicles } from './pages'

const routes = [['/', 'Overview'], ['/parking', 'Parking'], ['/gates', 'Gates'], ['/vehicles', 'Vehicles'],
  ['/sessions', 'Sessions'], ['/devices', 'Devices']]

function Brand() {
  return <Link className="brand" to="/"><CircleParking size={24} strokeWidth={1.75} aria-hidden="true" />Smart Parking</Link>
}

function Login() {
  const { credential, signIn, message } = useAuth()
  const location = useLocation()
  const [token, setToken] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, fail] = useState<string | null>(null)
  const returnTo = location.state?.returnTo
  if (credential) return <Navigate to={typeof returnTo === 'string' && returnTo.startsWith('/') && !returnTo.startsWith('//') ? returnTo : '/'} replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = token.trim()
    if (value.length < 32 || value.length > 1024) { fail('Enter a valid access token.'); return }
    setBusy(true)
    fail(null)
    try { await signIn(value); setToken('') }
    catch (cause) { fail(cause instanceof Error ? cause.message : 'Sign-in failed. Try again.') }
    finally { setBusy(false) }
  }

  return <>
    <header className="site-header"><div className="shell header-row"><Brand /></div></header>
    <main id="main" className="shell login-layout">
      <div className="login-intro">
        <h1>Parking control room</h1>
        <p>Sign in to view parking spaces, gate commands, and vehicle activity.</p>
        <div className="login-diagram" aria-label="Four configured parking spaces">
          {['P1', 'P2', 'P3', 'P4'].map(id => <span key={id}>{id}</span>)}
        </div>
      </div>
      <section className="panel login-panel">
        <KeyRound size={24} strokeWidth={1.6} aria-hidden="true" />
        <h2>Sign in</h2>
        <p>Use the access token assigned to your role.</p>
        <form onSubmit={submit} noValidate>
          <label htmlFor="access-token">Access token <span className="small-description">(required)</span></label>
          <div className="token-field">
            <input id="access-token" type={show ? 'text' : 'password'} required aria-required="true"
              aria-invalid={Boolean(error)} aria-describedby="login-help" value={token}
              autoComplete="off" spellCheck={false} autoCapitalize="none" maxLength={1024}
              onChange={event => { setToken(event.target.value); fail(null) }} />
            <button type="button" className="token-toggle" aria-label={show ? 'Hide access token' : 'Show access token'}
              onClick={() => setShow(value => !value)}>{show ? <EyeOff size={18} /> : <Eye size={18} />}</button>
          </div>
          <p id="login-help" className={error || message ? 'form-message form-message--error' : 'form-message'}
            aria-live="polite">{error ?? message ?? 'Refresh or close the page to clear your session.'}</p>
          <button className="button button--primary" type="submit" disabled={busy} aria-busy={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </section>
    </main>
  </>
}

function TopBar() {
  const { credential, signOut } = useAuth()
  const { mode } = useLive()
  const overview = useOverview()
  const stale = Boolean(overview.error && overview.data)
  const offline = Boolean(overview.error && !overview.data)
  const title = stale ? 'Data stale' : offline ? 'Updates unavailable'
    : mode === 'live' ? 'Live updates' : mode === 'polling' ? 'Polling' : 'Connecting'
  const LiveIcon = stale || offline ? WifiOff : mode === 'live' ? Activity : PlugZap
  const role = credential?.identity.role ?? ''
  return <header className="site-header">
    <a href="#main" className="skip-link">Skip to content</a>
    <div className="shell header-row">
      <Brand />
      <nav aria-label="Main navigation">{routes.map(([to, name]) =>
        <NavLink key={to} to={to} end={to === '/'}>{name}</NavLink>)}</nav>
      <div className="account">
        <span className={`live-label ${stale || offline ? 'live-label--stale' : ''}`} role="status">
          <LiveIcon size={15} aria-hidden="true" />{title}
        </span>
        <span className="account-role" title={credential?.identity.name}>{role}</span>
        <button type="button" className="icon-button" aria-label="Sign out" title="Sign out" onClick={() => signOut()}>
          <LogOut size={18} aria-hidden="true" />
        </button>
      </div>
    </div>
  </header>
}

function Protected() {
  const { credential } = useAuth()
  const location = useLocation()
  if (!credential) return <Navigate to="/login" state={{ returnTo: location.pathname + location.search }} replace />
  return <DashboardData><Workspace /></DashboardData>
}

function Workspace() {
  const { data, error } = useOverview()
  return <>
    <TopBar />
    <main id="main" className="shell workspace">
      {data && error && <p className="inline-alert" role="status"><ShieldAlert size={17} aria-hidden="true" />
        Update failed. The dashboard is showing the last received data.</p>}
      <Outlet />
      {data && <footer className="workspace-footer"><span>Smart Parking</span><span>{data.environment} environment</span></footer>}
    </main>
  </>
}

export function App() {
  return <AuthProvider><Routes>
    <Route path="/login" element={<Login />} />
    <Route element={<Protected />}>
      <Route index element={<Dashboard />} />
      <Route path="/parking" element={<Parking />} />
      <Route path="/gates" element={<Gates />} />
      <Route path="/vehicles" element={<Vehicles />} />
      <Route path="/sessions" element={<Sessions />} />
      <Route path="/sessions/exceptions" element={<Sessions review />} />
      <Route path="/devices" element={<Devices />} />
    </Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes></AuthProvider>
}
