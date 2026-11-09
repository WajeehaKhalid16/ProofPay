// Minimal HTTP helper for the ProofPay backend.
//
// VITE_API_BASE_URL is empty by default: requests go to /api on the current
// origin, which the Vite dev server proxies to FastAPI. Set it only if the
// frontend must call the backend on a different origin (CORS must allow it).
// This module never handles credentials; PayPal keys exist only in the backend.

const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const DEFAULT_TIMEOUT_MS = 5000

export class ApiError extends Error {
  constructor(message, { status = null, cause } = {}) {
    super(message, { cause })
    this.name = 'ApiError'
    this.status = status
  }
}

export async function apiGet(path, { signal, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout

  let response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: combined,
    })
  } catch (err) {
    if (signal?.aborted) throw err
    const reason = timeout.aborted ? 'The backend did not respond in time.' : 'The backend could not be reached.'
    throw new ApiError(reason, { cause: err })
  }

  if (!response.ok) {
    throw new ApiError(`The backend returned HTTP ${response.status}.`, { status: response.status })
  }

  try {
    return await response.json()
  } catch (err) {
    throw new ApiError('The backend returned a response that is not valid JSON.', { status: response.status, cause: err })
  }
}
