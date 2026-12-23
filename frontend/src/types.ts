export type Role = 'admin' | 'operator' | 'viewer'
export type Identity = { name: string; role: Role }
export type SessionStatus = 'PENDING_ENTRY' | 'ACTIVE' | 'PENDING_EXIT' | 'COMPLETED' | 'CANCELLED' | 'EXCEPTION'

export interface Session {
  id: string
  vehicle_id: number
  space_id: string
  status: SessionStatus
  authorized_at: string
  entry_at: string | null
  exit_at: string | null
  parking_duration: number | null
  fee: string | null
  exception_at?: string | null
}

export interface Vehicle { id: number; plate_number: string; created_at: string }
export interface Space {
  id: string
  sensor_status: 'EMPTY' | 'OCCUPIED' | 'UNKNOWN'
  operational_status: string
  reserved: boolean
  available: boolean
  logical_status: 'AVAILABLE' | 'OCCUPIED' | 'RESERVED' | 'BLOCKED'
  reason: string
  last_seen_at: string | null
  session: (Session & { plate_number: string }) | null
  distance_cm?: number | null
}

type GateEvent = { action: string; status: string; at: string; expires_at: string | null }
export interface Gate {
  id: 'entrance' | 'exit'
  logical_state: string
  controller_state?: string | null
  pending: GateEvent | null
  acknowledgement: GateEvent | null
  updated_at: string | null
}

export type DeviceState = 'online' | 'offline' | 'unknown' | 'stale'
export interface Device {
  id: string
  state: DeviceState
  last_seen_at: string | null
  probe?: 'usb' | 'http' | null
  evidence: 'service' | 'broker' | 'heartbeat' | 'capture'
}

export interface Activity { id: string; kind: string; subject: string; detail: string | null; at: string }
export interface Overview {
  spaces: Space[]
  gates: Gate[]
  devices: Device[]
  activity: Activity[]
  active_sessions: number
  gate_details_allowed: boolean
  tiered_ils?: boolean
  environment: string
  device_mode: 'unknown' | 'simulated' | 'physical'
}
