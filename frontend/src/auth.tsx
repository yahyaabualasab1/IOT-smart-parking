import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { ApiError, get } from './api'
import type { Identity } from './types'

type Credential = { token: string; identity: Identity }
type Auth = {
  credential: Credential | null
  message: string | null
  signIn: (token: string) => Promise<void>
  signOut: (message?: string) => void
}
const AuthContext = createContext<Auth | null>(null)
const readRoles = new Set(['admin', 'operator', 'viewer'])

export function AuthProvider({ children }: { children: ReactNode }) {
  const [credential, setCredential] = useState<Credential | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const signOut = useCallback((notice?: string) => {
    setCredential(null)
    setMessage(notice ?? null)
  }, [])
  const signIn = useCallback(async (token: string) => {
    const identity = await get<Identity>('/api/v1/auth/me', token)
    if (!readRoles.has(identity.role)) throw new ApiError(403, 'Use an administrator, operator, or viewer access token.')
    setMessage(null)
    setCredential({ token, identity })
  }, [])
  return <AuthContext.Provider value={{ credential, message, signIn, signOut }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('AuthProvider is required')
  return context
}
