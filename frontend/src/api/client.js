// Minimal HTTP helper for the ProofPay backend.
//
// VITE_API_BASE_URL is empty by default: requests go to /api on the current
// origin, which the Vite dev server proxies to FastAPI. Set it only if the
// frontend must call the backend on a different origin (CORS must allow it).
// PayPal keys exist only in the backend. The only credential this module sends
// is the demo session token of the participant this browser tab acts as.

const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const DEFAULT_TIMEOUT_MS = 10000

// Each browser tab acts as one participant; WorkspacePage sets the token.
let authToken = null
export function setAuthToken(token) {
  authToken = token || null
}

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

// Fired after every successful change, so read-only views (the workflow stepper, the overview)
// can reload what the backend now reports. It carries no data.
export const MUTATION_EVENT = 'proofpay:mutated'
function announceMutation() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(MUTATION_EVENT))
}

export async function apiRequest(method, path, { body, signal, headers: extraHeaders, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout
  const headers = { Accept: 'application/json', ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}), ...extraHeaders }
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
  if (method !== 'GET') announceMutation()
  if (response.status === 204) return null

  try {
    return await response.json()
  } catch (err) {
    throw new ApiError('The backend returned a response that is not valid JSON.', { status: response.status, cause: err })
  }
}

// Fetch a file (e.g. an audit export) with the tab's session and return it as a Blob.
export async function apiDownload(path, { timeoutMs = 60000 } = {}) {
  const headers = authToken ? { Authorization: `Bearer ${authToken}` } : {}
  let response
  try {
    response = await fetch(`${BASE_URL}${path}`, { headers, signal: AbortSignal.timeout(timeoutMs) })
  } catch (err) {
    throw new ApiError('The backend could not be reached.', { cause: err })
  }
  if (!response.ok) throw await readError(response)
  const disposition = response.headers.get('Content-Disposition') || ''
  const match = disposition.match(/filename="([^"]+)"/)
  return {
    blob: await response.blob(),
    filename: match ? match[1] : 'proofpay-export',
    sha256: response.headers.get('X-Content-SHA256'),
  }
}

export function apiGet(path, options) {
  return apiRequest('GET', path, options)
}
