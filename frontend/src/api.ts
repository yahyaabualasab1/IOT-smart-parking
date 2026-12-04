const base = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? ''

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) { super(message) }
}

export async function get<T>(path: string, token: string, signal?: AbortSignal): Promise<T> {
  let response: Response
  try {
    response = await fetch(base + path, {
      headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
      credentials: 'omit', cache: 'no-store', signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(0, 'The parking backend could not be reached.')
  }
  if (!response.ok) {
    const messages: Record<number, string> = {
      401: 'The access token is invalid or has been revoked.',
      403: 'Your role does not have access to this information.',
      404: 'This information is unavailable on the configured backend.',
    }
    throw new ApiError(response.status, messages[response.status] ?? 'The backend could not complete this request.')
  }
  try { return await response.json() as T }
  catch { throw new ApiError(502, 'The configured backend returned an invalid response.') }
}

export function dashboardSocketUrl(): string {
  const url = new URL(base + '/api/v1/dashboard/live', window.location.origin)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString()
}
