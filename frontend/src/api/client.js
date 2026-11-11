// Minimal HTTP helper for the ProofPay backend.
//
// VITE_API_BASE_URL is empty by default: requests go to /api on the current
// origin, which the Vite dev server proxies to FastAPI. Set it only if the
// frontend must call the backend on a different origin (CORS must allow it).
// This module never handles credentials; PayPal keys exist only in the backend.

const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const DEFAULT_TIMEOUT_MS = 10000

export class ApiError extends Error {
  // code and fields come from the backend's {"error": {code, message, fields}} body.
  constructor(message, { status = null, code = null, fields = [], cause } = {}) {
    super(message, { cause })
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
  }
}

async function readError(response) {
  try {
    const body = await response.json()
    if (body?.error?.message) {
      return new ApiError(body.error.message, {
        status: response.status,
        code: body.error.code ?? null,
        fields: Array.isArray(body.error.fields) ? body.error.fields : [],
      })
    }
  } catch {
    // fall through to a generic message
  }
  const hint = response.status >= 500 ? ' The backend may not be running.' : ''
  return new ApiError(`The backend returned HTTP ${response.status}.${hint}`, { status: response.status })
}

export async function apiRequest(method, path, { body, signal, headers: extraHeaders, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout
  const headers = { Accept: 'application/json', ...extraHeaders }
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: combined,
    })
  } catch (err) {
    if (signal?.aborted) throw err
    const reason = timeout.aborted ? 'The backend did not respond in time.' : 'The backend could not be reached.'
    throw new ApiError(reason, { cause: err })
  }

  if (!response.ok) throw await readError(response)

  try {
    return await response.json()
  } catch (err) {
    throw new ApiError('The backend returned a response that is not valid JSON.', { status: response.status, cause: err })
  }
}

export function apiGet(path, options) {
  return apiRequest('GET', path, options)
}
